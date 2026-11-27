# P1-5 打包验证 spike 结果 · pywhispercpp + miniaudio 在 PyInstaller 下是否可用

| 项 | 值 |
| --- | --- |
| 日期 | 2026-11-27 |
| 目的 | 验证方案 C 的音频组件（pywhispercpp / miniaudio）能否被 PyInstaller 正确收集并在打包后转写 |
| 结论 | **可用**。exe 内 `frozen=true`，DLL 自动收集，转写结果与 venv 内一致；应用净增量约 **11MB** |
| 环境 | PyInstaller 6.22.3 / Python 3.11 / Windows x64 / onedir |

---

## 1. 方法

用**最小入口**单独打包，避免改动产品 spec：

- 基线：只 `import numpy` → 量纯运行时底噪；
- whisper 版：`import miniaudio, pywhispercpp`，解码 mp3 → 16kHz 单声道 → `pywhispercpp` 转写；
- 打包命令（可复现，见 `scripts/spike-audio-pack.py`）：

```powershell
pyinstaller --noconfirm --clean --onedir --name spike-whisper `
  --collect-all pywhispercpp --collect-all miniaudio `
  --hidden-import _miniaudio --hidden-import _cffi_backend `
  scripts\spike-audio-pack.py
```

## 2. 结果：打出来的 exe 能正常转写

```
{"frozen": true, "meipass": "...\\spike-whisper\\_internal",
 "audio_s": 11.84, "decode_ms": 3, "load_ms": 154, "transcribe_ms": 888,
 "segments": [{"t0_ms": 0, "t1_ms": 11844, "text": "根据采购合同第三条,违约金按合同总额的百分之零点五计算。于其超过三十日,甲方有权解除合同。"}]}
```

- `frozen=true` 证明跑的是打包产物，不是开发环境；
- 转写内容与 venv 内一致（CER 4.9%，见 `P1-5-audio-spike.md`）；
- `t1` 已裁到音频时长 11844ms（whisper 默认会补到 30000ms）。

### DLL 收集情况（自动，无需手写 hook）

```
whisper-*.dll            1.25 MB
ggml-cpu-*.dll           0.75 MB
ggml-base-*.dll          0.61 MB
ggml-*.dll               0.07 MB
_pywhispercpp.pyd        0.38 MB
_miniaudio.pyd           0.60 MB
_cffi_backend.pyd        0.17 MB
```

pywhispercpp 是 **delvewheel** 打包的：`_pywhispercpp.pyd` 与 ggml/whisper DLL 都放在 `site-packages` 根目录（不是包内），包初始化时用 `os.add_dll_directory(父目录)` 注册。PyInstaller 把它们都放到了 `_internal/`，而冻结后包的父目录正好是 `_internal/`，所以 `add_dll_directory` 依然成立——**这个布局依赖 onedir**，将来若改 onefile 需要重新验证。

## 3. 体积：应用净增量约 11MB

| 构建 | 体积 |
| --- | --- |
| 基线（numpy） | 51.7 MB |
| whisper 版 | 68.4 MB |
| 差值 | **+16.7 MB** |
| 其中应用**已有**（cryptography 9.44 / certifi 0.21 / msvcp 0.55） | −10.2 MB |
| **应用实际净增量** | **≈11 MB** |

净增量的构成：

| 项 | 体积 |
| --- | --- |
| exe 内嵌纯 Python（requests / urllib3 / tqdm / cffi / pywhispercpp） | ~6.8 MB |
| whisper + ggml DLL | 2.7 MB |
| `_pywhispercpp.pyd` + `_miniaudio.pyd` + `_cffi_backend.pyd` | 1.15 MB |

> 注意：`requests` 是 pywhispercpp 的硬依赖（模块级 import），不能 exclude。它带来的 urllib3/certifi 里，certifi 应用已有。

**包体预估**：162.6 + 11（音频）+ 1.1（Windows OCR 的 WinRT 绑定）≈ **175MB**，在 180MB 预算内，但只剩 **约 5MB** 余量。

## 4. 启动开销

| 可执行文件 | 启动（3 次中位） |
| --- | --- |
| 基线 | 152 ms |
| whisper 版（**模块级** import） | 359 ms |

即"启动即 import"会多 **约 207ms**。实现时应**懒加载**（首次遇到音频文件再 import），握手与冷启动不受影响；首次转写请求会多这 ~200ms。

## 5. 结论与建议

1. **方案 C 的音频组件通过打包验证**：DLL 自动收集、exe 可转写、体积 +11MB、启动可懒加载规避。
2. **预算只剩 5MB 余量**，P1-5 的 OCR 侧建议就用 Windows 系统 OCR（WinRT 绑定 1.1MB）；若改用 rapidocr，cv2 会直接超预算 90MB。
3. **spec 需要加的内容**（实施时）：
   - `hiddenimports += ["pywhispercpp", "miniaudio"]`（或用 `collect_all`）；
   - 若要裁剪，可 `excludes` 掉 `pywhispercpp.examples`、`tqdm` 的 CLI（收益很小，不建议为此冒险）；
   - **不要** exclude `requests`/`urllib3`（pywhispercpp 模块级依赖）。
4. **回归门禁要加一条**：`build-sidecar.ps1` 后跑一次"打包 exe 转写 30s 样例"的断言，否则 DLL 收集回退不会被发现（本次是手工验证的）。

## 6. 未验证

- 只在 **onedir** 下验证；onefile 未测（契约本来也要求 onedir）。
- 未在**干净机器**（无 VC++ 运行库）上测——`msvcp140`/`vcomp140` 已进包，但目标机若有旧版运行库冲突仍需实测。
- 未测长音频（>10 分钟）的分段与内存。
