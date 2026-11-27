# P1-5 可行性评估 · 音频转写与图片 OCR

| 项 | 值 |
| --- | --- |
| 任务 | P1-5（`docs/backlog.md` → P1-5） |
| 评估日期 | 2026-11-27 |
| 当前包体 | **162.6MB**（门禁实测，预算 180MB，余量 17.4MB） |
| 结论 | **按契约原样实现不可行**（约 375MB）；有两条可行路径，需你决策 |

> 音频侧已按方案 C 做了 spike，实测 `base` + 领域词表 prompt：**CER 4.9%、RTF 0.08、三个关键词全中**，
> 详见 [`P1-5-audio-spike.md`](P1-5-audio-spike.md)；打包验证见
> [`P1-5-packaging-spike.md`](P1-5-packaging-spike.md)（exe 可转写，应用净增量约 11MB）。

---

## 1. 结论先行

契约 §2.2 指定的 `faster-whisper` + `rapidocr-onnxruntime`，实测依赖闭包 **约 300MB 原始体积**，即使激进裁剪后仍约 **212MB**，包体会到 **约 375MB**，是 180MB 预算的 2.1 倍。

| 方案 | 包体估算 | 是否可行 | 代价 |
| --- | --- | --- | --- |
| **A. 契约原样**（faster-whisper + rapidocr） | ~375MB | ❌ 超预算 195MB | 需把 §2.5 预算改到 ~420MB |
| **B. whisper.cpp + rapidocr** | ~283MB | ❌ 仍超 103MB | 换引擎但不解决 OCR 的 cv2 成本 |
| **C. whisper.cpp + Windows 系统 OCR** | **~171MB** | ✅ 在预算内（余 9MB） | 需改 §2.2 选型 + 依赖系统 OCR 语言包 |
| **D. 只做其中一件** | ASR 169MB / OCR(系统) 164MB | ✅ | 另一类文件仍不支持 |

建议二选一：**要么接受 C 并改契约，要么接受 A 并改预算**。不建议先按 A 开工再发现装不下。

---

## 2. 测量方法

所有数字来自本机实测（Python 3.11 / Windows），不是估算：

```powershell
# 1) 装进独立环境量体积（不污染项目）
uv pip install --python sidecar\.venv\Scripts\python.exe faster-whisper rapidocr-onnxruntime
# 2) 逐 distribution 累加 site-packages 文件大小（含 .pyd/.dll）
# 3) PyAV/OpenCV 裁剪可行性做功能验证，而不是只看体积
# 4) Windows OCR 用真实中文图片跑识别并计时
# 5) miniaudio 用真实 mp3（lameenc 现场编码）验证解码
```

---

## 3. 体积账（实测）

### 3.1 契约原方案的新增依赖

| 包 | 体积 | 最大文件 | 许可证 |
| --- | --- | --- | --- |
| `ctranslate2` | **68.9MB** | `ctranslate2.dll` 65.5MB | MIT |
| `av`（PyAV，faster-whisper 解码音频） | **80.9MB** | `av.libs` 共 73.5MB | BSD |
| `opencv-python` | **132.6MB** | `cv2.pyd` 90.5MB + ffmpeg 插件 41.2MB | Apache-2.0 |
| `rapidocr-onnxruntime` | **16.3MB** | 自带 PP-OCRv4 模型 16.2MB（rec 10.9 / det 4.7 / cls 0.6） | Apache-2.0 |
| `shapely` | 5.3MB | — | BSD |
| `pyclipper` | 0.2MB | — | MIT |
| 合计 | **304.2MB** | | 无 AGPL/SSPL ✅ |

`onnxruntime` / `numpy` / `pillow` / `tokenizers` 已在包内，不重复计。

### 3.2 能裁掉多少（已做功能验证）

| 裁剪项 | 省 | 验证 |
| --- | --- | --- |
| `cv2` 的 `opencv_videoio_ffmpeg510_64.dll` | **41.2MB** | 改名后 `import cv2` 与 `imencode/imdecode` 仍正常 ✅ |
| `av.libs` 里的编码器/滤镜（x265 21.4、SvtAv1 7.8、avfilter 5.6、vpx 2.5、x264 2.2、dav1d 2.1、vmaf 1.6） | **~48MB** | 只保留 avcodec/avformat/avutil/swscale 供音频解码 |
| 合计可裁 | **~89MB** | |

裁剪后 A 方案新增 ≈ **215MB** → 包体 ≈ **375MB**。

### 3.3 备选组件的体积

| 组件 | 体积 | 说明 |
| --- | --- | --- |
| `pywhispercpp`（whisper.cpp 绑定） | **4.3MB** | 含 whisper/ggml DLL；**替代 ctranslate2+av 共 149.8MB** |
| `miniaudio`（mp3/wav/flac 解码） | 0.8MB（+ cffi 等约 2.5MB） | 实测能解 mp3（16.7KB mp3 → 解码成功） |
| `winrt-*`（调用 Windows.Media.Ocr） | **1.09MB** | 7 个小包合计 |

**关键发现**：ASR 换 `whisper.cpp` 后，音频侧从 ~150MB 降到 **~7MB**；真正的体积大头是 OCR 的 `cv2`（90.5MB 单文件，无法再拆）。

---

## 4. 两条可行路径的细节

### 4.1 方案 C：whisper.cpp + Windows 系统 OCR（~171MB）

**实测证据**

- Windows OCR 可用：`OcrEngine.AvailableRecognizerLanguages` → `zh-Hans-CN`（本机）；单张 900×120 中文图 **28ms**。
- 识别输出需要归一化：原样返回 `采 购 合 同 违 约 金 … 0 ． 5 ％`（汉字间有空格、全角标点），需做「CJK 之间去空格 + 全角转半角」后处理。
- `pywhispercpp` 导入正常；但**非 WAV 需要 ffmpeg**（其源码里 `shutil.which('ffmpeg')`），所以 mp3 要先用 `miniaudio` 解码成 16kHz 单声道 numpy 数组再喂给模型——实测可行，且不引入 ffmpeg 依赖。

**体积**：162.6 + 4.3 + 2.5 + 1.1 ≈ **170.5MB**

**必须接受的代价**

1. **改契约**：AGENTS §2.2 的 `faster-whisper` / `rapidocr-onnxruntime` 选型要改，需写 ADR 说明理由。
2. **OCR 依赖系统语言包**：本机有 zh-Hans-CN；若用户系统只装了 en-US OCR，中文图片无法识别 → 必须有「不可用则明确报错/引导安装语言包」的降级路径，不能静默失败。
3. **OCR 质量**：系统 OCR 对排版复杂/低分辨率图片弱于 PP-OCR；无置信度分值。
4. **模型下载**：whisper.cpp 的 ggml 模型要首次下载（上游公布 tiny 75MB / base 142MB / **small 466MB**；中文建议 small，等于首次使用要下 ~466MB）。
5. **性能未实测**：whisper.cpp 在 4 核 CPU 上的中文识别速度（RTF）与质量尚未测，需在实现阶段用真实音频补。

### 4.2 方案 A：契约原样 + 提预算（~375MB）

**优点**：选型不变、质量最稳（faster-whisper 的中文效果与 CTranslate2 的 CPU 速度都经过大量验证）、OCR 用 PP-OCRv4 自带模型（离线、无需系统语言包）、不依赖系统组件。

**代价**：AGENTS §2.5 的 180MB 预算要改成 **≥450MB**（留 P2 余量），安装包体积翻 2.3 倍；这与"轻量本地工具"的定位冲突，需要产品决策。

### 4.3 方案 B（不推荐）：whisper.cpp + rapidocr（~283MB）

省掉了 ctranslate2+av，但 cv2 的 90.5MB 仍在，**依然超预算 103MB**，属于"两边不讨好"，不建议。

---

## 5. 需要你决策的三件事

1. **预算还是选型？** 选 A（改预算到 ~450MB，最稳）还是 C（改选型，~171MB）？
2. **如果选 C**：Windows 没有对应 OCR 语言包时，产品行为是什么？建议：`E_INGEST_PARSE_FAILED` + hint「系统未安装中文 OCR 语言包」，并在设置页给出说明（不静默跳过）。
3. **whisper 模型档位**：中文质量与下载体积的取舍——`base` 142MB（快、质量中等）还是 `small` 466MB（质量好、首次下载慢）？建议默认 `small` 但允许设置项切换，并支持离线导入。

---

## 6. 若选 C 的实施拆解（供后续工作单）

| 步骤 | 内容 | 验收 |
| --- | --- | --- |
| 1 | 契约先行：AGENTS §2.2 改选型 + ADR；backlog P1-5 更新 | `docs(agents)` 提交 + ADR |
| 2 | `ingest/audio.py`：miniaudio 解码 → 16kHz 单声道 → pywhispercpp 转写，按段生成 `t..-..` locator | `testdata/sample.mp3` 命中，locator 形状正确 |
| 3 | `ingest/image.py`：Pillow 读图 → WinRT OCR → 文本归一化，locator `page:1` | `testdata/sample.png` 命中，中文关键词命中 |
| 4 | 模型下载管理：ggml 放 `<data>/models/whisper`，失败可重试、可离线导入 | 首次下载进度事件 `model:progress` |
| 5 | 降级路径：OCR 语言包缺失 / 模型未下载 | 明确 `E_*` + hint，不静默跳过 |
| 6 | 包体回归 | `build-sidecar.ps1` ≤ 180MB，冷启动 ≤ 3s |

---

## 7. 本次未验证（实现阶段必须补）

- whisper.cpp 在中文音频上的**识别质量**与 **RTF**（需真实音频样本）。
- Windows OCR 在**非 zh 系统**上的可用性（本机只有 zh-Hans-CN 可测）。
- 长音频（>30 分钟）的内存峰值：契约 §7.6 要求单文件峰值 ≤ 512MB，whisper small 的模型常驻内存可能接近上限，需要分段转写。
- `testdata/` 目前**没有 mp3/png 样本**，P1-5 需要先造样本（可用 `lameenc` 生成 mp3、Pillow 生成图片）。

---

## 8. 我建议的下一步

先做**方案 C 的半天 spike**：只实现 `audio.py`（miniaudio + pywhispercpp + tiny 模型），用一段真实中文音频测 RTF 与识别质量；若质量不可接受，再回到方案 A 谈预算。这样在改动契约和打包配置之前就有数据。
