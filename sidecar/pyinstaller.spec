# -*- mode: python ; coding: utf-8 -*-
"""docmind-sidecar 的 PyInstaller 配置：onedir + console（AGENTS.md §2.5）。

- 不用 onefile：解压到临时目录会让冷启动远超 3s 红线。
- uvicorn 的 loop / protocol / worker 都经字符串动态导入，必须 collect_all。
- 不引入 torch / 模型权重（体积红线 ≤180MB，不含模型）。
"""

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

datas = []
binaries = []
hiddenimports = []

for pkg in ("uvicorn", "anyio", "docmind", "fastembed", "sqlite_vec", "pywhispercpp", "miniaudio"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# anyio 的 collect_all 会带上 anyio.pytest_plugin；一旦 venv 里装了 dev extra（pytest），
# PyInstaller 会顺着它把整个 pytest 打进包（实测 +5.8MB，直接把 180MB 预算撑爆）。
hiddenimports = [
    m
    for m in hiddenimports
    if not m.startswith(("pytest", "_pytest", "anyio.pytest_plugin"))
]

# P1-2：sqlite-vec 的 vec0.dll 与 onnxruntime 的推理后端
binaries += collect_dynamic_libs("sqlite_vec", "onnxruntime")
# P1-5：whisper.cpp（delvewheel DLL 在 site-packages 根，onedir 布局下 add_dll_directory 成立）
# 与 Windows.Media.Ocr 的 WinRT 投影（工作单 P1-5 §6.2；不要 exclude requests/urllib3）
hiddenimports += [
    "jinja2",
    "httpx",
    "onnxruntime",
    "tokenizers",
    "huggingface_hub",
    "_miniaudio",
    "_cffi_backend",
    "winrt.windows.media.ocr",
    "winrt.windows.graphics.imaging",
    "winrt.windows.storage.streams",
    "winrt.windows.globalization",
    "winrt.windows.foundation",
]

a = Analysis(
    ["entry.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "unittest",
        "pydoc_data",
        # 开发期工具绝不进包：它们只在 sidecar/.venv 里存在，运行期用不到
        "pytest",
        "_pytest",
        "anyio.pytest_plugin",
        "ruff",
        "mypy",
        "mypy_extensions",
        # ---- 包体瘦身（为 P1-5 腾预算，2026-11-27）----
        # hf_xet：huggingface 的 xet 下载后端，缺失时自动回退普通 HTTP（实测有回退日志）
        "hf_xet",
        # pypdfium2：仅 pdfplumber.display（to_image 渲染）使用，主链路 extract_text
        # 不导入（pdfplumber/__init__.py 无 display）→ 排除 -8MB
        "pypdfium2",
        "pypdfium2_raw",
        # PIL 的 Tk 插件：tkinter 已排除，此插件必死
        "PIL._imagingtk",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="docmind-sidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="docmind-sidecar",
)
