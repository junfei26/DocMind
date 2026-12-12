# 故障排查

先看日志目录：`%LOCALAPPDATA%\DocMind\logs\`（`app.log` / `sidecar.log`）。
应用内任何错误卡片都带 `trace_id`，用它在日志里定位同一次请求。

## 双击 DocMind.exe 没有任何反应

最省事：`powershell -ExecutionPolicy Bypass -File scripts\run.ps1`，它会把退出码 + 日志尾部直接打出来。

手动排查按顺序看这三个文件（都在 `%LOCALAPPDATA%\DocMind\logs\`）：

| 现象 | 结论 | 处置 |
| --- | --- | --- |
| `boot.log` **没有**新增行 | 进程根本没被启动：杀软拦截 / 被隔离 / 组策略禁止 | 查 Windows 安全中心 →「保护历史记录」；把 exe 加入白名单后重试 |
| `boot.log` 有、`fatal.log` 有内容 | 启动阶段失败，原因就在 `fatal.log`（同时会弹窗） | 按弹窗提示处理，通常是 WebView2 缺失或数据目录不可写 |
| 只有「应用初始化完成」，没有「已拉起引擎」 | 卡在窗口创建：WebView2 控制器创建失败 | 安装 Microsoft Edge WebView2 Runtime；仍失败则删除 `<data>\webview` 后重试 |
| 有「引擎就绪」 | 应用其实起来了，窗口在别处 | 检查任务栏/其他显示器；也可能是已有实例在运行（会弹提示） |

另注：应用是 GUI 子系统程序，**双击时没有控制台**，任何错误都只写日志 + 弹窗，
所以"没反应"通常等于"进程被系统挡住了"，而不是程序自身静默退出。

## 引擎起不来

| 现象 | 排查 | 处置 |
| --- | --- | --- |
| 状态一直 `starting` 后变 `failed` | 读 `sidecar.log` 与 `app.log` 中的 `sidecar stderr` | 见下两行 |
| 日志出现 `端口绑定失败` | 8765 被占用：`Get-NetTCPConnection -LocalPort 8765` | 关掉占用进程；开发模式不自动换端口（契约 §6.5） |
| 日志出现 `未找到引擎可执行文件` | 未打包且没有 Python | 设 `DOCMIND_PYTHON` 指向解释器，或跑 `scripts/build-sidecar.ps1` |
| `引擎健康检查失败` | 端口通了但 `/healthz` 报错 | 常见于 token 不匹配或被中间件拦截 |

## 问答没有结果

1. 是否点了「建立索引」？索引完成前检索是空的。
2. 该文件格式是否在 M0 支持范围内？M0 只解析纯文本类（`.txt/.md/.csv/.json/.html` 等），
   PDF/Office/音频/图片会进入 `skipped` 并在索引摘要里给出原因。
3. 问题是否太短（如"这个呢"）？关键词提取不到内容会返回"未找到"。

## 引用点了没反应

`RevealInExplorer` / `OpenFile` / `OpenFileWith` 会校验目标必须位于已授权根目录内，
不在范围内返回 `E_INPUT_INVALID`。如果文件被移动或删除，返回 `E_NOT_FOUND`。

如果日志里出现：

```
ShellExecuteW(open) 失败（code 5）：Access is denied.
```

或 `.json` 等无默认关联文件出现 `Server execution failed`，通常是 **DocMind 以管理员权限运行**：
Windows 不允许管理员进程激活 AppX 默认应用（如 Windows 11 的 Notepad）或弹出“打开方式”。

处置：

1. 关闭 DocMind；
2. 从**资源管理器双击** `DocMind.exe`，或从普通权限终端启动（不要用“以管理员身份运行”）；
3. 重新点「定位 / 打开方式…」。启动时若检测到管理员权限，会有一次权限提示。

如果文件类型确实没有默认应用，「打开方式…」会弹出 Windows 应用选择框；「打开」失败时卡片会显示
`E_INTERNAL · 无法打开文件`，不会再静默无反应。

如果 Windows 的「打开方式」本身不弹框（部分 Win11/AppX 环境），使用引用卡片的 **「选择应用…」**：
选 `C:\Windows\System32\notepad.exe`、浏览器或 VS Code 的 exe 即可直接打开，不依赖系统关联。

如果外部应用窗口在当前会话完全不可见，使用引用卡片的 **「预览」**：文本/Markdown/JSON/CSV 直接显示，
图片/PDF/音频在应用内渲染，不需要启动外部进程。

## 退出后还有 `docmind-sidecar` 进程

正常情况下不会：Windows 用 Job Object 绑定进程树，引擎侧还有父进程监听双保险。
若复现，请记录 `build/bin/DocMind.exe` 的退出方式（关窗口 / 任务管理器强杀）与
`app.log` 尾部，并作为 bug 处理。

## 构建环境问题

- Go/npm 缓存默认写到用户目录，沙箱环境下会失败：先 `. .\scripts\env.ps1`，
  它把 `GOCACHE` / `GOMODCACHE` / `npm_config_cache` 指到仓库内 `.cache/`。
- `go test -race` 在 `CGO_ENABLED=0` 下不可用，属预期（见 ADR 0001）。
- `wails doctor` 报 WebView2 缺失：安装 Evergreen WebView2 Runtime。
