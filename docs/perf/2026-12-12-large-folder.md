# 大文件夹性能与边界验收（2026-12-12）

## 结论

| 项目 | 结果 |
| --- | --- |
| 5GB / 5,000 文件全量索引 | **421.4s**，indexed 5000 / failed 0 / skipped 0 |
| P2 内存峰值 | **Working Set 280.4MB，Private 737MB**（阈值 1.5GB） |
| 增量重扫 | **1.1s**，unchanged 5000 |
| 取消 | 15s 时发起，**1s 内停止**；已落库 151 files / 302 chunks，状态 cancelled |
| 根目录丢失 | 状态 done，reason「根目录不存在: perf」；`indexed_files` 保持 5000，未被整树软删 |
| 600MB 超限文件 | **skipped=1 / failed=0**；reason「超过大小上限 500MB」 |
| 索引库 | `index.db` 30,720,000 B（5000 files / 10000 chunks） |

**发现并修复一个边界 bug**：普通文件（非音频）此前没有执行 `ingest.max_file_mb`，600MB 文本会被读入并记为 failed；现在在 sha256/parse 之前统一大小守卫，按 skipped 计数并返回原因。

## 环境与语料

- 机器：Windows 11（10.0.26300），AMD Ryzen 7 H 250（8C/16T），32GB RAM；Python 3.11.18。
- 引擎：`python -m docmind`（headless，P2 单进程；未经过 PyInstaller exe）。
- 语料：`.cache/perf-corpus`，5,000 份合法 PDF，每份由 `testdata/docs/sample-spec.pdf` + 1MB 尾部填充构成，总计 **5,248,530,000 B（约 5.25 GB / 4.89 GiB）**；每份约 2 个文本块，共 10,000 chunks。
- 索引参数：`chunk_size=512`、`chunk_overlap=64`、`max_file_mb=500`。
- 采样：每秒读取真正引擎子进程的 `WorkingSet64` / `PrivateMemorySize64`，取全程最大值。
- 说明：语料是**合成 PDF**，用于验证 5GB/5000 文件的扫描、哈希、解析、切块、嵌入、落库链路，不代表真实 PDF 的文本密度。

## 全量索引

- 首次冷缓存运行：**488.9s**（内存采样脚本尚未修正到子进程，未作为内存结论）。
- 修正采样后的正式运行：**421.4s**，`done=5000/5000`，`indexed=5000`，`failed=0`，`skipped=0`。
- 吞吐约 **12.4 MB/s / 11.9 files/s**。
- 内存峰值：Working Set **280.4MB**；Private **737MB**；远低于 1.5GB 阈值。
- index.db：30,720,000 B；files 5000 / chunks 10000。

## 增量

同一 root 再索引：`done`，`indexed=0`，`unchanged=5000`，耗时 **1.1s**；内存峰值 Working Set 70.8MB / Private 536MB。

## 取消

索引启动后第 15s 发起 `POST /v1/jobs/{id}/cancel`：

- 状态 `cancelled`，从请求到停止 **1s**；
- 已落库 `indexed=151`，对应 151 files / 302 chunks；
- 引擎保持健康，未产生孤儿进程。

## 根目录丢失

索引完成后把语料目录移走，再对同一 root 发起索引：

- job 状态 `done`；
- reason：`根目录不存在: perf`；
- `indexed_files` 仍为 **5000**，没有因扫描失败把整棵树软删。

## 超限文件

在已有 5000 文件索引上加入 `oversize-600mb.txt`（600MB > `max_file_mb=500`）：

- 修复前：`failed=1`，reason「文本文件读取失败」；
- 修复后：`skipped=1`、`failed=0`，reason「超过大小上限 500MB」；
- `indexed_files` 保持 5000，旧索引不受影响。

修复位置：`sidecar/src/docmind/index/store.py` 的 scan 循环，在 sha256/parse 前检查 `stat.st_size`；单测 `test_scan_skips_file_over_max_size` 覆盖。

## 局限

- 只测了 **P2 引擎进程**；P1/WebView 的内存与 UI 帧率没有自动化采集，`UI 不卡` 仍需真实窗口手工确认。
- 取消通过 API 验证了后端停止与部分内容保留；UI 的「取消按钮」交互未在本轮自动化。
- 语料是合成 PDF，未覆盖真实 5GB Office/图片/音频混排；音视频模型/OCR 不在本轮范围。
- 真实文档的文本密度更高时，chunk/embedding 数量会显著增加，耗时可能高于本次结果。

## 复现要点

1. 用合法 PDF 模板 + 1MB 尾部填充生成 5000 份（总计约 5.25GB）；
2. 启动 `python -m docmind --data-dir <tmp> --port <p> --token <t>`，设置 `DOCMIND_MODELS_DIR=<repo>/.cache/models`；
3. `POST /v1/index`，每秒轮询 `/v1/jobs/{id}` 并采样引擎子进程内存；
4. 分别执行增量、cancel、移走 root、加入 600MB 文件四组操作。

原始测试脚本在本地 `.cache/perf-run.ps1`、`.cache/perf-boundary.ps1`（gitignore，不随仓库提交）。
