"""PyInstaller 打包入口：以包方式导入 docmind，保证包内相对导入可用（AGENTS.md §2.5）。

直接以 src/docmind/__main__.py 作为脚本打包会丢失包上下文（相对导入失败），
所以必须有这个薄入口。由 sidecar/pyinstaller.spec 引用。
"""

from docmind.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
