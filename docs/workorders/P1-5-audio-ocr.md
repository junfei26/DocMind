# 工作单 P1-5 · 音频转写与图片 OCR（方案 C）

| 项 | 值 |
| --- | --- |
| 任务 | P1-5（`docs/backlog.md`） |
| 选型 | **方案 C**：whisper.cpp（pywhispercpp）+ Windows.Media.Ocr |
| 依据 | [`P1-5-feasibility.md`](P1-5-feasibility.md)、[`P1-5-audio-spike.md`](P1-5-audio-spike.md)、[`P1-5-packaging-spike.md`](P1-5-packaging-spike.md) |
| 预估包体 | 162.6 → **≈175MB**（音频 +11MB，OCR +1.1MB），预算 180MB，余量约 5MB |
| 验收人 | lead（提交前必须附命令输出，§8.4-29） |

---

## 0. 契约先行（先改 AGENTS.md，再写代码）

按 §10-4「契约先行」，第一步必须提交 `docs(agents)` 改动，否则后续代码一律算违规：

### 0.1 §2.2 文档解析表：替换两行

| 类型 | 改为 | 备注 |
| --- | --- | --- |
| 音频 | `whisper.cpp`（`pywhispercpp`，无 torch） | 模型首次下载到 `<data>/models/whisper`；**不用 faster-whisper**（ctranslate2+PyAV 约 150MB，超预算，见可行性报告） |
| 图片 | `Windows.Media.Ocr`（系统 OCR） | 依赖系统 OCR 语言包；缺失时报 `E_INGEST_PARSE_FAILED` 并提示安装；**不用 rapidocr**（cv2 单文件 90MB） |

### 0.2 §2.5 体积预算：追加一句

> P1-5 后包体约 175MB，余量约 5MB；后续任何新增体积需先写 ADR 并说明取舍。

### 0.3 §7.3 locator：明确音频时间格式

音频 → `tHH:MM:SS.mmm-tHH:MM:SS.mmm`（示例 `t00:01:23.400-00:01:58.100`），起止均为该 segment 在音频中的绝对时间，毫秒三位。

### 0.4 错误码：不新增，复用

- 解码/转写/OCR 失败 → `E_INGEST_PARSE_FAILED`
- 模型下载失败/不可用 → `E_MODEL_NOT_READY`（retryable，hint 指向「重试或离线导入模型」）
- 图片无可用 OCR 语言包 → `E_INGEST_PARSE_FAILED`，hint「系统未安装对应语言的 OCR 语言包」

---

## 1. 目标与验收故事

- 已索引 `testdata/` 后提问「音频里违约金怎么规定的」，答案引用 `sample.mp3`，`locator` 为 `t..-..` 且落在音频时长内；
- 提问「图片里写了什么」，答案引用 `sample.png`，`locator=page:1`；
- 模型未下载时首次索引音频：日志有下载提示，`capabilities.audio_model_state` 从 `not_loaded → loading → ready`；
- OCR 语言包缺失的机器上：图片解析返回 `E_INGEST_PARSE_FAILED` + 明确 hint，**不静默跳过**。

---

## 2. 范围

### 2.1 新建

| 文件 | 职责 |
| --- | --- |
| `sidecar/src/docmind/ingest/audio.py` | miniaudio 解码 → whisper.cpp 转写 → 按 segment 生成 `t..-..` 块 |
| `sidecar/src/docmind/ingest/image.py` | WinRT OCR → 文本归一化 → `page:1` 块 |
| `sidecar/src/docmind/ingest/audio_model.py` | 模型定位/下载/校验（`<data>/models/whisper/ggml-<name>.bin`） |
| `sidecar/tests/test_audio.py` | 音频解析单测（模型缺失则 SKIP） |
| `sidecar/tests/test_image.py` | OCR 单测（语言包缺失则 SKIP） |

### 2.2 修改

| 文件 | 改动 |
| --- | --- |
| `sidecar/src/docmind/ingest/dispatch.py` | 增加 `audio` / `image` 分支；错误 hint 去掉「音视频与图片在 P1-5 接入」 |
| `sidecar/src/docmind/state.py` | 增加音频模型状态与 OCR 可用性（供 capabilities） |
| `sidecar/src/docmind/schemas/responses.py` | `CapabilitiesResponse` 增加 `audio_model_state`、`ocr_state` |
| `docs/openapi.yaml` | 同步 capabilities 两个字段 |
| `sidecar/pyproject.toml` / `uv.lock` | 新增依赖（见 §6） |
| `sidecar/pyinstaller.spec` | `collect_all` + hiddenimports（见 §6） |
| `scripts/fetch-models.ps1` | 目前是 M0 占位（直接 exit 0）；改为支持 `-Whisper base`，下载到 `.cache/models/whisper`（供本地/冒烟复用，幂等） |
| `scripts/smoke.ps1` | 新增媒体语料断言（模型/语言包缺失时 SKIP 并说明） |
| `testdata/make-fixtures.py` | 生成 `sample.png`；`sample.mp3` 由 SAPI 生成（Windows，见 §5） |
| `docs/backlog.md` | P1-5 标记完成；登记 S-11（音频模型档位进设置页） |

---

## 3. 数据契约（照抄）

### 3.1 音频块

```python
Block(
    locator=f"t{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}-t{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}",
    title_path=f"{path.name} > {seg_start}",   # 例：会议录音.mp3 > 00:00:12
    text=segment_text.strip(),
    start_off=segment_index,                    # 用序号占位，保证 chunk_id 稳定
    end_off=segment_index,
)
```

> `start_off/end_off` 对音频没有字符偏移语义，用 segment 序号保证 `chunk_id` 唯一且可复现（§7.3）。

### 3.2 图片块

每个 OCR 行一个块，`locator="page:1"`，`title_path=path.name`，`start_off/end_off` 为该行在归一化文本中的字符偏移。

### 3.3 capabilities 新增字段

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `audio_model_state` | `not_loaded`/`loading`/`ready`/`unavailable` | 与 `model_state`（嵌入模型）同风格 |
| `ocr_state` | `ready`/`unavailable` | 启动时探测一次，不阻塞握手 |

---

## 4. 实现要点（逐条实现，别自由发挥）

### 4.1 audio.py

1. **懒加载**：`import pywhispercpp` 放在函数内（模块级会 +207ms 启动，见打包 spike）。
2. 解码：`miniaudio.stream_file(path, output_format=SIGNED16, nchannels=1, sample_rate=16000, frames_to_read=…)`
   逐块读取（实测签名：返回 `array('h')` 的生成器）；按 5 分钟一片累积成 `np.int16 → float32/32768`。
   **禁止一次性解整段长音频**（120 分钟 16kHz float32 ≈ 460MB，超 §7.6 内存上限）。
3. 分段：按 **5 分钟**切片转写，时间戳加片偏移；每片结束检查是否被取消。
4. 模型：默认 `base`；`DOCMIND_WHISPER_MODEL` 可覆盖为 `tiny`/`base`/`small`；路径 `<data>/models/whisper/ggml-<name>.bin`。
5. 下载：`huggingface_hub.hf_hub_download("ggerganov/whisper.cpp", f"ggml-{name}.bin", cache_dir=<data>/models/whisper)`（实现在 `ingest/audio_model.py`）；失败 → `E_MODEL_NOT_READY`。
6. 转写参数：`language="zh"`、`n_threads=4`、`max_len=40`、`initial_prompt=<领域词表>`（见下）。
7. 领域词表（常量，随代码走，后续进设置项）：
   `"以下是普通话的合同/会议内容，涉及采购合同、违约金、甲方、乙方、金额、期限、百分之。"`
8. 时长上限：`ingest.audio_max_minutes`（默认 120），超限 → `E_INPUT_TOO_LARGE`。
9. 文件大小上限：沿用 `ingest.max_file_mb`。

### 4.2 image.py

1. 用 Pillow 读图 → 转 BGRA8 → 包成 WinRT `SoftwareBitmap`（spike 已跑通，见 `scripts/spike-audio-pack.py` 同类写法）。
2. 引擎选择顺序：`TryCreateFromUserProfileLanguages()` → `zh-Hans-CN` → `en-US`；都失败 → `E_INGEST_PARSE_FAILED` + hint「系统未安装对应语言的 OCR 语言包」。
3. **输出归一化**（实测必须做）：
   - 去掉汉字之间的空格（`(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])`）；
   - 全角数字/百分号/句号转半角（`０-９`、`％`、`．`）；
   - 连续空白折叠为一个空格；空行丢弃。
4. 逐行成块，`locator="page:1"`；整张图无文本 → `E_INGEST_PARSE_FAILED`（"图片中没有可提取的文字"）。

### 4.3 dispatch.py

```python
if ext in {".mp3", ".wav", ".m4a"}:
    return audio.parse(path)
if ext in {".png", ".jpg", ".jpeg"}:
    return image.parse(path)
```

扩展名集合以 `AGENTS §11-D` 的 `ingest.extensions` 为准，不要在代码里另立白名单。

### 4.4 状态上报

`AppState`（dataclass）新增两个字段，默认值保证"未加载/不可用"：

```python
audio_model_state: str = "not_loaded"   # not_loaded | loading | ready | unavailable
ocr_state: str = "unavailable"          # ready | unavailable
```

- 首次需要音频模型时置 `loading`，成功 `ready`，失败 `unavailable`（失败原因只进日志，且不落用户路径）。
- 启动时探测一次 OCR（`OcrEngine.AvailableRecognizerLanguages` 非空即 `ready`），探测异常按 `unavailable`，**不得阻塞握手**。

---

## 5. 测试样本（必须入库）

| 文件 | 生成方式 | 断言 |
| --- | --- | --- |
| `testdata/sample.mp3` | Windows SAPI（Huihui zh-CN）合成 11s 合同语音 → `lameenc` 转 mp3 | 转写文本含「违约金」「百分之零点五」；`locator` 匹配 `^t\d{2}:\d{2}:\d{2}\.\d{3}-t\d{2}:\d{2}:\d{2}\.\d{3}$` 且 `t1 ≤ 音频时长` |
| `testdata/sample.png` | Pillow 绘制中文合同片段（simsun） | 文本含「违约金」；`locator == "page:1"` |

> `sample.mp3` 的生成依赖 Windows SAPI，`make-fixtures.py` 里只放 `sample.png`；mp3 由 `scripts/make-audio-fixture.ps1`（新建，Windows only）重新生成，文档写明。

---

## 6. 依赖与打包

### 6.1 pyproject（Windows 标记，避免非 Windows 安装失败）

```toml
"pywhispercpp>=1.5,<2; sys_platform == 'win32'",
"miniaudio>=1.73,<2; sys_platform == 'win32'",
"winrt-runtime==4.2.1; sys_platform == 'win32'",
"winrt-Windows.Media.Ocr==4!10.0.28000.2957; sys_platform == 'win32'",
"winrt-Windows.Graphics.Imaging==4!10.0.28000.2957; sys_platform == 'win32'",
"winrt-Windows.Storage.Streams==4!10.0.28000.2957; sys_platform == 'win32'",
"winrt-Windows.Globalization==4!10.0.28000.2957; sys_platform == 'win32'",
"winrt-Windows.Foundation==4!10.0.28000.2957; sys_platform == 'win32'",
```

`uv lock` 后**不要手改** `uv.lock`。

### 6.2 pyinstaller.spec

- `collect_all` 的包列表加入 `pywhispercpp`、`miniaudio`；
- `hiddenimports` 加入 `_miniaudio`、`_cffi_backend`、`winrt.windows.media.ocr`、`winrt.windows.graphics.imaging`、`winrt.windows.storage.streams`、`winrt.windows.globalization`、`winrt.windows.foundation`；
- **不要** exclude `requests`/`urllib3`（pywhispercpp 模块级依赖，排除即启动失败）；
- 保持 onedir（pywhispercpp 的 delvewheel DLL 依赖 `_internal` 作为 DLL 目录，onefile 未验证）。

### 6.3 体积门禁

`build-sidecar.ps1` 现有 ≤180MB 断言保留；实测应约 **175MB**，超出必须停下来说明。

---

## 7. 验收（缺一不可）

### 7.1 命令

```powershell
. .\scripts\env.ps1

# 模型预下载（153MB，只需一次）
powershell -ExecutionPolicy Bypass -File scripts\fetch-models.ps1 -Whisper base

cd sidecar
uv sync --extra dev --extra build --frozen
uv run pytest -q                          # 全绿；模型/语言包缺失的用例 SKIP 并给原因
uv run ruff check src tests
uv run mypy src

cd ..
go build ./... ; go vet ./... ; go test ./... -count=1
powershell -ExecutionPolicy Bypass -File scripts\build-sidecar.ps1   # ≤180MB，冷启动 ≤3s
powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1          # VERIFY OK
```

### 7.2 smoke 新增断言

1. 索引 `testdata/` 后 `failed=0`，且 `indexed` 包含 mp3/png；
2. 提问「违约金」时，至少 1 条引用的 `rel_path` 以 `.mp3` 结尾，`locator` 匹配 `^t\d\d:\d\d:\d\d\.\d{3}-`；
3. 提问图片中的文字，引用 `rel_path` 以 `.png` 结尾，`locator == "page:1"`；
4. 模型缺失或 OCR 语言包缺失 → 对应断言 `SKIP` 并打印原因（不得静默通过）。

### 7.3 结构断言

```powershell
# 禁止模块级 import 重依赖（会拖慢握手）
Get-ChildItem sidecar\src\docmind\ingest -Filter *.py |
  Select-String '^import (pywhispercpp|miniaudio)|^from (pywhispercpp|miniaudio)'   # 期望 0 命中

# 禁止一次性解整段音频
Get-ChildItem sidecar\src\docmind\ingest\audio.py |
  Select-String 'miniaudio\.decode\('                                              # 期望 0 命中
```

---

## 8. 风险与已知限制（写进 PR 描述）

1. **OCR 依赖系统语言包**：非 zh 系统上中文图片会被判为解析失败；这是方案 C 的既定代价。
2. **首次音频索引要等模型下载**（153MB）：慢网下可能数分钟；本单只做日志 + `audio_model_state`，**不做下载进度 UI**。
3. **识别质量**：TTS 干净音频 CER 4.9%，真实录音预计 10–20%；引用片段可能有错字，但 `t..-..` 定位不受影响。
4. **预算剩 5MB**：后续任何新依赖都要先算体积。
5. **未测长音频/多说话人/中英混排**。
6. `sample.mp3` 依赖 Windows SAPI 重新生成，非 Windows 开发者无法重建（二进制已入库）。

---

## 9. 提交拆分（建议 4 个）

```
docs(agents): P1-5 选型改为 whisper.cpp + Windows OCR
feat(sidecar): 音频转写（miniaudio + pywhispercpp，t..-.. locator）
feat(sidecar): 图片 OCR（WinRT，page:1 locator）与 capabilities 状态
build(sidecar): 新增 pywhispercpp/miniaudio/winrt 依赖与打包收集
test(sidecar): 音频/图片样本与 smoke 断言
```

---

## 10. 自检清单（提交前逐条打勾，写进交付说明）

- [ ] AGENTS §2.2/§2.5/§7.3 已改，且与代码一致
- [ ] 音频 `locator` 格式与 §7.3 完全一致，`t1` 不超过音频时长
- [ ] 图片 `locator` 为 `page:1`，OCR 文本已归一化（汉字间无空格、全角转半角）
- [ ] 重依赖懒加载，握手耗时无明显变化（冷启动仍 ≤3s）
- [ ] 长音频按 5 分钟切片，内存不随文件长度线性增长
- [ ] 模型缺失/OCR 语言包缺失都有明确 `E_*` + hint，不静默跳过
- [ ] `pyproject` 依赖带 `sys_platform == 'win32'` 标记，`uv.lock` 未手改
- [ ] spec 未 exclude `requests`/`urllib3`
- [ ] 包体 ≤180MB（实测值写进交付说明）
- [ ] `pytest` / `ruff` / `mypy` / `go test` / `verify.ps1` 全绿并贴输出
- [ ] smoke 的媒体断言在模型缺失时 SKIP 且打印原因
