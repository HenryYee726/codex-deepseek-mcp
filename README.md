# Codex × DeepSeek MCP

在 Codex 里向 DeepSeek Flash 要一个独立答案、复核一段代码，或一次整理四份文档。主模型、登录方式和原有的 Codex 工作流保持不变。

**[下载 Windows 安装包](https://github.com/HenryYee726/codex-deepseek-mcp/releases/latest) · [使用示例](docs/usage.md) · [可选协作规则](examples/AGENTS.optional.md) · [MIT](LICENSE)**

Windows 10/11 · Python 3.10+ · 本地 stdio · 中文控制台

> 这是独立社区项目。需要自己的 [DeepSeek API 密钥](https://platform.deepseek.com/api_keys)。远程工具按 DeepSeek API 用量独立计费。主模型可以按需选择工具，实际调用由客户端和审批设置决定。

## 快速安装

1. 在 Windows 上启动过一次 Codex，确认已有 `%USERPROFILE%\.codex\config.toml`。如果设置了 `CODEX_HOME`，使用该目录。准备带 Tcl/Tk 的 [Python 3.10 或更新版本](https://www.python.org/downloads/windows/)，建议 3.11–3.13。
2. 从 [Releases](https://github.com/HenryYee726/codex-deepseek-mcp/releases/latest) 下载以 `-windows.zip` 结尾的附件，完整解压到本地，双击 `Install.cmd`。此压缩包已包含校验过的 Python 依赖，安装过程无需联网。GitHub 自动生成的 Source code 压缩包需按下文源码方式安装。
3. 在弹出的控制台输入密钥，点击「保存密钥」和「验证连接」。验证只查询可用模型列表。**不要在聊天中输入密钥。**
4. 重启 Codex 并新开对话，输入 `/mcp` 查看 `deepseek`。可先试下面的本地状态查询。

> 只调用 deepseek_status 检查服务状态，告诉我今天已尝试多少次请求。

**从 v1.2.1 起，本机不再设置每日请求次数上限。** 新安装默认关闭长期授权。可在 `Manage.cmd` 查看近 30 天用量、开启或撤销授权。开启后，Codex 可按任务选择不同目录中的本机文档，文件分析会发送整份文档可提取的全部文字。请先了解[授权范围与用量](docs/usage.md#长期授权与用量)。已有安装请先阅读[升级说明](docs/usage.md#从旧版升级)。

接下来尝试一次独立复核。先查看 Codex 提示的外发内容，再决定是否批准。

> 请你和 DeepSeek 分别计算 1 到 1000 中能被 3 或 5 整除的整数个数。给它原题，不要泄露你的答案。最后用容斥原理复核两边的结果。

## 使用方式

```mermaid
flowchart LR
    U[用户] --> C[Codex 主模型]
    C -->|选择任务| M[本机 MCP]
    M -->|仅限已批准的任务与材料| D[DeepSeek Flash]
    D -->|独立答案| M
    M -->|结果与用量| C
    C -->|核验后交付| U
```

| 工具 | 用途 | 远程请求 |
| --- | --- | --- |
| `deepseek_ask` | 独立求解、解释、摘要或改写 | 1 次 |
| `deepseek_review` | 复核现有推导、代码和边界条件 | 1 次 |
| `deepseek_batch` | 对一批独立文本并行执行相同任务 | 每项 1 次，最多 4 项 |
| `deepseek_read` | 从单次授权的资料目录或长期授权的任务文件提取 TXT、MD、PDF、DOCX、PPTX 文字并分析 | 每份 1 次，最多 4 份 |
| `deepseek_status` | 检查开关、长期授权、按日用量与成功率 | 0 次 |

调用模型名为 `deepseek-flash`，具体版本跟随 [DeepSeek 发布记录](https://api-docs.deepseek.com/zh-cn/updates/)。服务不授予 DeepSeek 终端、浏览器或写入本机文件的权限。文件工具不做 OCR，图片、扫描页和部分公式可能遗漏。

## 本机控制与隐私

| 双击入口 | 作用 |
| --- | --- |
| `Manage.cmd` | 管理长期授权、用量、密钥、连接和备份 |
| `Pause.cmd` | 阻止新请求，保留密钥。已发出的请求可能继续完成 |
| `Enable.cmd` | 重新启用已安装的服务 |
| `Uninstall.cmd` | 确认后移除服务配置、未改动的程序、加密密钥与计数，保留原始备份及资料 |

- **配置保护**　安装前备份并校验 `config.toml`，只追加 `mcp_servers.deepseek`。已有同名服务时停止，避免覆盖。启用、暂停和卸载后请重启 Codex 刷新工具列表。
- **数据发送**　远程工具默认配置为请求审批。只向工具提供获准外发的材料。服务端不会自动上传工作区。默认关闭长期授权，单次文件分析仅接受 inbox 文件名。用户主动开启长期授权后，文件工具可按任务读取本机不同目录的指定文档并发送全部可提取文字。敏感信息检测只能辅助筛查。
- **本机存储**　密钥由 Windows 当前用户的 DPAPI 加密。同一用户下运行的程序仍可能解密。备份位于 Codex 主目录的 `backups\deepseek-mcp`，请按私密配置妥善保管。
- **用量**　按本地日期记录推理尝试，批量请求逐项计数，失败也可能计入。统计不会自动停止请求或限制费用。金额以 [DeepSeek 账单及价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 为准。如需阻止新请求，使用 `Pause.cmd`。
- **自动选择**　工具描述会引导 Codex 主动选择 DeepSeek，可能增加付费请求。安装不会修改 `AGENTS.md`。如希望明确分工，可把[协作规则](examples/AGENTS.optional.md)合并到已有指令中，详见[分工示例和停用方式](docs/usage.md#按任务类型分工)。

## 从源码安装

在项目根目录用 PowerShell 执行以下命令。请保留用于安装的 Python 环境，Codex 会使用其绝对路径启动服务。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -I -B src\install.py install
```

源码安装后，可用同一 Python 执行 `src\install.py panel`、`pause`、`enable` 或 `uninstall`。若使用快捷入口，请先激活虚拟环境。

## 测试与打包

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B tests\verify_stdio.py
.\.venv\Scripts\python.exe -B scripts\build_release.py
.\.venv\Scripts\python.exe -B scripts\smoke_release.py
```

测试使用临时目录和模拟数据，不需要真实 API 密钥。构建脚本使用文件白名单，从 PyPI 下载固定版本的纯 Python 依赖并校验 SHA-256。已有对应 wheel 时可传 `--wheel-dir` 离线构建。产物和校验文件位于 `dist`。

## 许可证

项目代码使用 [MIT 许可证](LICENSE)。Windows 发行包附带的 pypdf、tomli 和 typing_extensions 各自遵循其原始许可证，文本随包保存在 `licenses` 目录。
