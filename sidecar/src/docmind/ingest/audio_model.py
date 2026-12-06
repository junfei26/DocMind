"""whisper.cpp ggml 模型定位 / 下载 / 校验（工作单 P1-5 §4.1-4/5）。

模型目录候选（优先级从高到低）：
1. ``DOCMIND_MODELS_DIR/whisper``（开发 / 冒烟把缓存指向仓库 .cache，见 AGENTS.md §11-C）；
2. ``<data>/models/whisper``（生产默认，§11-C）。

模型档位：默认 ``base``；``DOCMIND_WHISPER_MODEL`` 可覆盖为 tiny/base/small
（workorder §4.1-4，档位进设置页登记为 backlog S-11）。下载失败 → ``E_MODEL_NOT_READY``
（retryable，hint 指向重试或离线导入，AGENTS.md §5.2）。
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import urllib.request
from pathlib import Path
from typing import Any

from ..errors import E_CONFLICT, E_MODEL_NOT_READY, DocMindError

WHISPER_REPO = "ggerganov/whisper.cpp"
ALLOWED_MODELS = ("tiny", "base", "small")
DEFAULT_MODEL = "base"
DOWNLOAD_CHUNK = 1024 * 1024


class AudioModelManager:
    """whisper.cpp 模型的懒加载管理器；进程内单例（§7.6）。"""

    def __init__(self, data_dir: Path, logger: logging.Logger) -> None:
        self._log = logger
        self._lock = threading.Lock()
        self._model: Any | None = None
        self._state = "not_loaded"  # not_loaded | loading | ready | unavailable
        self._loaded_name = ""
        # S-11：模型下载状态（后台线程 + 字节进度），下载与加载分开
        self._download_lock = threading.Lock()
        self._dl_name = ""
        self._dl_state = ""  # "" | downloading | error
        self._dl_done = 0
        self._dl_total = 0
        self._dl_error = ""
        self._dl_thread: threading.Thread | None = None

    @property
    def state(self) -> str:
        return self._state

    def _model_dirs(self, data_dir: Path) -> list[Path]:
        candidates: list[Path] = []
        override = os.environ.get("DOCMIND_MODELS_DIR")
        if override:
            candidates.append(Path(override) / "whisper")
        candidates.append(Path(data_dir) / "models" / "whisper")
        return candidates

    def model_name(self) -> str:
        override = os.environ.get("DOCMIND_WHISPER_MODEL", "").strip().lower()
        if override in ALLOWED_MODELS:
            return override
        if override:
            self._log.warning(
                "DOCMIND_WHISPER_MODEL 无效，回退默认档位",
                extra={"extra_fields": {"value": override, "allowed": list(ALLOWED_MODELS)}},
            )
        return DEFAULT_MODEL

    def model_path(self, data_dir: Path, name: str) -> Path | None:
        """返回已存在的 ggml 模型文件路径；都不存在返回 None。"""
        for directory in self._model_dirs(data_dir):
            candidate = directory / f"ggml-{name}.bin"
            if candidate.exists() and candidate.stat().st_size > 0:
                return candidate
        return None

    def download(self, data_dir: Path, name: str | None = None) -> Path:
        """下载 ggml 模型到缓存目录（幂等：已存在则跳过），返回本地路径。"""
        name = name or self.model_name()
        if name not in ALLOWED_MODELS:
            raise DocMindError(
                E_MODEL_NOT_READY,
                f"未知的 whisper 档位：{name}",
                hint=f"可选档位：{'/'.join(ALLOWED_MODELS)}",
            )
        target_dir = self._model_dirs(data_dir)[0]
        target_dir.mkdir(parents=True, exist_ok=True)
        flat = target_dir / f"ggml-{name}.bin"
        if flat.exists() and flat.stat().st_size > 0:
            return flat
        try:
            # 延迟导入：huggingface_hub 较重，只在真正下载/校验时加载
            from huggingface_hub import hf_hub_download

            cached = Path(
                hf_hub_download(
                    repo_id=WHISPER_REPO,
                    filename=f"ggml-{name}.bin",
                    cache_dir=str(target_dir),
                )
            )
            # hf_hub_download 返回的是嵌套缓存路径（models--.../snapshots/...），
            # 而 model_path() 只认平铺文件。落成平铺路径，保证后续启动直接命中、
            # 离线时不再走 HF 的 HEAD 重试（实测嵌套布局每次启动多等约 22s）。
            # 先 resolve：允许符号链接的 Windows 上 HF 会给相对 symlink，直接硬链接
            # symlink 对象再改名会让相对目标失效（CI 实测 flat 不存在）。
            # 优先硬链接（同一份数据，不额外占磁盘）；跨卷等情况回退为复制。
            source = cached.resolve()
            if source != flat.resolve():
                tmp = flat.with_name(flat.name + ".part")
                try:
                    os.link(source, tmp)
                except OSError:
                    shutil.copyfile(source, tmp)
                tmp.replace(flat)
            if not flat.exists() or flat.stat().st_size == 0:
                # 兜底：不同平台的链接/缓存语义差异下，最终保证平铺文件真实存在
                flat.unlink(missing_ok=True)
                shutil.copyfile(source, flat)
            return flat
        except DocMindError:
            raise
        except Exception as exc:
            raise DocMindError(
                E_MODEL_NOT_READY,
                "whisper 模型下载失败",
                hint="请重试，或离线导入模型到 models/whisper 目录",
            ) from exc

    def download_status(self, data_dir: Path, name: str | None = None) -> dict[str, Any]:
        """返回指定档位的模型状态（S-11）：not_downloaded/downloading/downloaded/ready/error。"""
        name = (name or self.model_name()).strip().lower()
        if name not in ALLOWED_MODELS:
            name = self.model_name()
        with self._download_lock:
            active = self._dl_state == "downloading" and self._dl_name == name
            done = self._dl_done if active else 0
            total = self._dl_total if active else 0
            failed = self._dl_state == "error" and self._dl_name == name
            error = self._dl_error if failed else ""
        path = self.model_path(data_dir, name)
        if active:
            state = "downloading"
        elif path is not None:
            state = (
                "ready" if self._state == "ready" and self._loaded_name == name else "downloaded"
            )
            done = total = path.stat().st_size
        elif failed:
            state = "error"
        else:
            state = "not_downloaded"
        return {
            "name": name,
            "state": state,
            "done": int(done),
            "total": int(total),
            "error": error,
        }

    def start_download(self, data_dir: Path, name: str | None = None) -> dict[str, Any]:
        """启动后台下载（幂等：已存在/正在下载直接返回状态；并发不同档位 → E_CONFLICT）。"""
        name = (name or self.model_name()).strip().lower()
        if name not in ALLOWED_MODELS:
            raise DocMindError(
                E_MODEL_NOT_READY,
                f"未知的 whisper 档位：{name}",
                hint=f"可选档位：{'/'.join(ALLOWED_MODELS)}",
            )
        if self.model_path(data_dir, name) is not None:
            return self.download_status(data_dir, name)
        with self._download_lock:
            if self._dl_state == "downloading":
                if self._dl_name != name:
                    raise DocMindError(
                        E_CONFLICT,
                        "已有音频模型下载任务",
                        hint=f"正在下载 {self._dl_name}，请等待完成",
                    )
                # 同一档位：不重复起线程，锁外统一返回状态
            else:
                self._dl_name = name
                self._dl_state = "downloading"
                self._dl_done = 0
                self._dl_total = 0
                self._dl_error = ""
                self._dl_thread = threading.Thread(
                    target=self._download_worker,
                    args=(data_dir, name),
                    name=f"whisper-download-{name}",
                    daemon=True,
                )
                self._dl_thread.start()
                self._log.info("开始下载 whisper 模型", extra={"extra_fields": {"model": name}})
        return self.download_status(data_dir, name)

    def _set_progress(self, done: int, total: int) -> None:
        with self._download_lock:
            self._dl_done = done
            self._dl_total = total

    def _download_worker(self, data_dir: Path, name: str) -> None:
        try:
            self._download_stream(data_dir, name)
            with self._download_lock:
                self._dl_state = "done"
            self._log.info("whisper 模型下载完成", extra={"extra_fields": {"model": name}})
        except Exception as exc:  # 边界：线程内异常转状态，不向上抛
            with self._download_lock:
                self._dl_state = "error"
                self._dl_error = "下载失败，请检查网络后重试"
            self._log.error(
                "whisper 模型下载失败",
                extra={"extra_fields": {"model": name, "err": type(exc).__name__}},
            )

    def _download_stream(self, data_dir: Path, name: str) -> None:
        """直接从 HF resolve 流式下载（可报告字节进度；不经过 hf_hub 嵌套缓存）。"""
        endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        if not endpoint.startswith(("https://", "http://")):
            raise ValueError("HF_ENDPOINT 必须是 http(s) URL")
        url = f"{endpoint}/{WHISPER_REPO}/resolve/main/ggml-{name}.bin"
        target_dir = self._model_dirs(data_dir)[0]
        target_dir.mkdir(parents=True, exist_ok=True)
        flat = target_dir / f"ggml-{name}.bin"
        tmp = flat.with_name(flat.name + ".part")
        done = 0
        try:
            req = urllib.request.Request(  # noqa: S310 - endpoint 已校验为 http(s)
                url, headers={"User-Agent": "DocMind/0.1 (+https://github.com/junfei26/DocMind)"}
            )
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
                ctype = resp.headers.get("Content-Type", "")
                if "text/html" in ctype:
                    raise ValueError("模型地址返回 HTML")
                total = int(resp.headers.get("Content-Length") or 0)
                self._set_progress(0, total)
                with tmp.open("wb") as fh:
                    while True:
                        chunk = resp.read(DOWNLOAD_CHUNK)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        self._set_progress(done, total)
            if done == 0 or (total > 0 and done != total):
                raise ValueError("模型下载不完整")
            tmp.replace(flat)
            self._set_progress(done, done)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    def get_model(self, data_dir: Path) -> Any | None:
        """加载（幂等）并返回 pywhispercpp Model；不可用返回 None。

        状态机与嵌入模型同风格（工作单 §4.4）：not_loaded → loading → ready/unavailable。
        """
        with self._lock:
            if self._state == "ready" and self._model is not None:
                return self._model
            if self._state == "unavailable":
                return None

            name = self.model_name()
            self._state = "loading"
            try:
                path = self.model_path(data_dir, name)
                if path is None:
                    path = self.download(data_dir, name)

                # 延迟导入（打包 spike：模块级 import 会 +207ms 启动）
                from pywhispercpp.model import Model

                self._model = Model(str(path), print_progress=False, n_threads=4)
                self._loaded_name = name
                self._state = "ready"
                size_mb = round(path.stat().st_size / 1048576, 1)
                self._log.info(
                    "whisper 模型就绪",
                    extra={"extra_fields": {"model": name, "size_mb": size_mb}},
                )
                return self._model
            except DocMindError:
                self._state = "unavailable"
                raise
            except Exception as exc:
                self._state = "unavailable"
                self._log.error(
                    "whisper 模型加载失败",
                    extra={"extra_fields": {"err": type(exc).__name__}},
                )
                raise DocMindError(
                    E_MODEL_NOT_READY,
                    "whisper 模型加载失败",
                    hint="请重试，或离线导入模型到 models/whisper 目录",
                ) from exc

    def loaded_name(self) -> str:
        return self._loaded_name


_SINGLETON: AudioModelManager | None = None
_SINGLETON_LOCK = threading.Lock()


def get_audio_model(data_dir: Path, logger: logging.Logger) -> AudioModelManager:
    """进程内单例（§7.6：模型对象禁止每次调用重建）。"""
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = AudioModelManager(data_dir, logger)
        return _SINGLETON
