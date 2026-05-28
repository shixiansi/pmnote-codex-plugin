# PMNote

[English](./README.md)

PMNote 是一个轻量级的本地 MCP server，用于维护项目连续性。它把稳定背景、当前状态、每日记录和机器可读的 revision/checksum 放在项目本地 sidecar 目录中，避免把长期上下文散落在对话历史、README 或源码文件里。

你可以保留 Codex 插件结构，但 V1 最推荐的使用方式是：把 PMNote 当作普通 MCP server 配到目标项目的 `.codex/config.toml` 中。

## 管理内容

- `senior_background.md`：稳定项目背景、边界和长期约束
- `ongoing_process.md`：当前工作状态、风险和下一步
- `update_protocol.md`：项目级连续性规则和交接约定
- `daily_logs/*.md`：按日期记录的里程碑、决策、风险和产物
- `config.json` 与 `state.json`：机器可读配置、revision 和 checksum

## Sidecar 位置

- 隐藏模式：`<project-root>/.pmnote/`
- 可见模式：`<project-root>/pmnote/`

默认建议使用隐藏模式，除非项目明确要求把连续性文件作为可见文档提交或审阅。

## MCP 工具

- `pmnote_init`
- `pmnote_resume`
- `pmnote_update_layer`
- `pmnote_append_log`
- `pmnote_validate`

## 最简 Codex 配置

在目标项目的 `.codex/config.toml` 中添加：

```toml
[mcp_servers.pmnote]
type = "stdio"
command = "npx"
args = [
  "-y",
  "--loglevel",
  "silent",
  "--package",
  "github:shixiansi/pmnote-codex-plugin",
  "pmnote-mcp"
]
cwd = "/path/to/current-project"

[mcp_servers.pmnote.env]
PYTHONUTF8 = "1"
PYTHONIOENCODING = "utf-8"
```

说明：

- `npx` 会直接从 GitHub 安装启动器，目标项目不需要保留这个插件的本地 checkout。
- `pmnote-mcp` 这个 npx binary 只负责把 stdio 转发给 [run_pmnote_server.py](./run_pmnote_server.py)。
- `cwd` 会让 PMNote 把目标项目目录当作项目根。
- 如果 `python3` 或 `python` 已经在 `PATH` 中，`PMNOTE_PYTHON` 可以不填。
- 只有在你明确希望 PMNote 写入其它目录时，才需要设置 `PMNOTE_PROJECT_ROOT` 或使用 `--project-root`。

显式指定项目根的写法：

```toml
[mcp_servers.pmnote]
type = "stdio"
command = "npx"
args = [
  "-y",
  "--loglevel",
  "silent",
  "--package",
  "github:shixiansi/pmnote-codex-plugin",
  "pmnote-mcp",
  "--project-root",
  "/path/to/current-project"
]
cwd = "/path/to/current-project"
```

## 在 Codex 中使用

1. 在目标项目中启动 Codex。
2. 首次使用时调用 `pmnote_init`，参数为 `mode="hidden"`、`versioning="tracked"`。
3. 后续会话开始时调用 `pmnote_resume` 恢复项目连续性。
4. 使用 `pmnote_update_layer` 更新 `senior_background`、`ongoing_process` 或 `update_protocol`。
5. 有重要决策、风险确认或阶段性交付时，使用 `pmnote_append_log` 追加当天日志。

## update_protocol 的默认内容

初始化时，`update_protocol.md` 会自动写入一组默认操作协议，包含：

- 开始工作前恢复 PMNote 连续性
- 使用最新 `global_revision` 执行写入
- 重要进展后追加 daily log
- 避免手工编辑 sidecar 文件
- 避免把 continuity 内容复制进源码或 README

项目有特殊规则时，可以通过 `pmnote_update_layer(layer="update_protocol", ...)` 覆盖为项目自己的协议。

## 本地验证

在 PMNote 仓库根目录运行：

```powershell
python -m unittest discover -s scripts\tests
python run_pmnote_server.py --help
npx -y --loglevel silent --package file:$PWD pmnote-mcp --help
```

如果你在上层 `project_memory` 工作区验证活动插件，可以运行：

```powershell
python -m unittest discover -s plugins\pmnote\scripts\tests
python plugins\pmnote\run_pmnote_server.py --help
```

## 常见问题

### Codex 中看不到 `pmnote_*` 工具

确认当前项目的 `.codex/config.toml` 已配置 `mcp_servers.pmnote`，然后重启 Codex 或开启新会话。MCP server 配置通常不会在当前会话中热加载。

### `.pmnote/update_protocol.md` 仍然是占位内容

旧版本初始化时可能只生成 `Not set yet.`。可以重新初始化一个新 sidecar，或使用 `pmnote_update_layer(layer="update_protocol", ...)` 手动写入项目协议。

### sidecar 写到了错误目录

优先检查 MCP 配置中的 `cwd`、`PMNOTE_PROJECT_ROOT` 和 `--project-root`。普通项目推荐 `cwd = "."`；只有明确要覆盖项目根时才使用 `--project-root`。
