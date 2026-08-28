# Emby 1Password Broker

把 Emby 账号通知粘贴进来，在本地隔离敏感信息，检查识别结果后再安全写入 1Password。

当前公开稳定版为 [v0.3.1](https://github.com/PicaChill/emby-1password-broker/releases/tag/v0.3.1)。它仍是便携式 Windows 应用，没有安装器、自动更新、macOS/Linux 图形界面、网页端或服务端模式。

## 它如何工作

```text
粘贴完整通知
      ↓
本地识别并隔离账号、密码和线路
      ↓
只把脱敏结构交给 OpenAI Structured Outputs
      ↓
在本机检查服务、线路、订阅和操作类型
      ↓
明确确认后写入 1Password，并回读非敏感字段
```

应用提供三个清晰步骤：

1. **粘贴通知**：输入完整 Emby 通知，原文只保留在当前进程内存中。
2. **检查结果**：以卡片查看服务信息、已遮盖的账号状态、线路、订阅信息和风险提示。
3. **确认保存**：核对新建或重建操作，点击明确的写入按钮后才允许变更 1Password。

现有项目不会原地更新。安全重建固定按“创建新项目 → 回读验证 → 切换本地登记 → 将旧项目移入 Archive”的顺序执行。

## 安全边界

- 账号、密码、安全密码和线路地址先在本地隔离；模型请求只包含不透明引用和脱敏文本。
- `OPENAI_API_KEY` 只从当前进程环境读取。应用仅显示“可用/未提供”，从不显示密钥值，也不提供带密钥的示例文件。
- 密码不会持久化到 JSON、YAML、SQLite、Windows 注册表或 Git 跟踪文件。
- 只有完成本地预览并明确确认后，应用才会调用 1Password。明文 HTTP 线路另有独立风险确认。
- 含凭据的 1Password 创建载荷经标准输入传递，不进入命令行参数或临时文件。
- 回读只验证非敏感字段和逻辑服务标识。
- 项目没有遥测。识别时会进行用户触发的 OpenAI API 请求；确认后会调用本机 `op` CLI。
- 失败或结果不确定时自动停止，禁止自动重试；应先人工检查 1Password 和本地登记。
- 仓库只包含合成示例，不含维护者账号、端点、1Password 项目标识、保险库标识或 API 密钥。

处理真实数据前请先阅读 [SECURITY.md](SECURITY.md)。源代码和测试所证明的行为见 [BEHAVIOR_INVENTORY.md](BEHAVIOR_INVENTORY.md)。

## Windows 便携版

正式用户应从 [GitHub Releases](https://github.com/PicaChill/emby-1password-broker/releases/latest) 下载当前稳定版 ZIP。解压整个 ZIP 后，双击 `Emby-1Password-Broker.exe`。

便携包自带 Python 运行时，不需要另装 Python、`pip`、管理员权限，也不会写入 `Program Files`。它仍依赖：

- Windows 10 或 Windows 11；
- 已安装并解锁的 1Password Desktop；
- 1Password CLI 2.x，并已启用桌面端 CLI 集成；
- 名为 `Emby` 的现有 1Password 保险库；
- 由用户通过可信进程环境提供的 `OPENAI_API_KEY`。

启动后顶部状态条只做非变更检查：1Password CLI、桌面端集成、OpenAI API 密钥是否存在，以及 `%LOCALAPPDATA%\Emby1PasswordAI\` 是否可写。检查过程不会创建或修改 1Password 项目，也不会调用 OpenAI。

当前 EXE 未签名，Windows SmartScreen 或杀毒软件可能显示信誉提示。详细安装、状态兼容和卸载说明见 [Windows 便携版说明](docs/WINDOWS_PORTABLE.md)。

## 使用方法

1. 把完整通知粘贴到应用中，不要贴到公开 Issue、终端日志或截图里。
2. 点击 **识别通知**。本地代码会先隔离敏感值，再请求模型识别脱敏结构。
3. 检查服务名称、线路、订阅信息、风险提示以及“新建项目/重建并替换”操作标记。
4. 进入确认页，确认无误后点击 **确认写入 1Password**；重建场景会明确显示 **确认重建并替换**。
5. 如果应用报告失败、部分完成或结果不确定，请先人工核对，不要自动重试。

每用户状态只保存在：

```text
%LOCALAPPDATA%\Emby1PasswordAI\services.json
%LOCALAPPDATA%\Emby1PasswordAI\audit.jsonl
```

`services.json` 只保存非敏感服务元数据和 1Password 项目绑定；`audit.jsonl` 只保存允许字段。两者均被 Git 忽略，不应附在公开问题中。

## 从源代码运行

源代码运行需要 Python 3.11 或更新版本（含 Tkinter）：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

通过你信任的本地秘密管理方式，把自己的 API 密钥放入当前进程的 `OPENAI_API_KEY`；不要写入仓库、跟踪文件、Issue、截图或日志。确认 1Password Desktop 已解锁且 CLI 集成可用后运行：

```powershell
emby-1password-ai
```

开发环境也可以使用：

```powershell
.\scripts\dev-run.ps1
```

## 开发与验证

安装开发依赖并运行完整离线测试：

```powershell
py -3.11 -m pip install -e ".[dev]"
py -3.11 -m pytest -q
```

测试使用假的 OpenAI 响应、内存适配器、临时路径或假的子进程运行器，不需要真实 API 密钥、1Password 账号、保险库、生物识别解锁、Emby 连接或网络请求。

构建源码包和 wheel：

```powershell
.\scripts\build.ps1
```

使用锁定的 PyInstaller `onedir` 配置构建本地 Windows 候选包：

```powershell
py -3.11 -m pip install -e ".[dev,windows-build]"
.\scripts\build-windows.ps1
```

构建产物默认只保留在本地。上传、打标签和创建 Release 必须由独立发布阶段明确授权。

## 已知限制

- 仅面向 Windows 图形界面和运行假设；
- 没有安装器或代码签名，EXE 未签名；
- 不探测 Emby 线路的网络可达性、所有权或 TLS 证书；
- 生产保险库名称固定为 `Emby`；
- 本地登记没有多进程锁；
- 清理进程内存引用是生命周期控制，不等同于取证级内存擦除；
- 真实 1Password/Desktop 集成始终是用户控制的验收步骤，CI 不会操作真实账号。

## English summary

Emby 1Password Broker is a Windows-first desktop tool that locally isolates sensitive values from an Emby account notice, sends only a sanitized structure to OpenAI, presents a local review, and requires explicit confirmation before creating or safely recreating a 1Password Login item. The portable package includes its Python runtime; 1Password Desktop, 1Password CLI 2.x, and a user-provided `OPENAI_API_KEY` remain required.

## License

MIT，见 [LICENSE](LICENSE)。
