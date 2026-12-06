# Sandbox Template

[English](README.md)

適用於 Linux 與 WSL 的開發工作區範本，可搭配 Claude Code、Codex CLI 與
GitHub Copilot CLI，並在同一個 sandbox 儲存庫管理多個專案的工作範圍、設定及
代理指引。

## 讓代理協助導入

讓代理讀取本儲存庫，並交代以下任務。

> 請用這份範本和我目前的環境，建立適合我的 sandbox 工作模式。
> 從 BOOTSTRAP.md 開始，並把每個採用決定記錄在 ADOPTION.md。

代理會先盤點環境，再逐項確認模組的採用方式。經你同意後，才會匯入、
備份並連結現有設定。核心需要 Bash 4+、Git、Python 3.11+（含 `tomllib`）、
jq 與 flock（util-linux）。如要管理 dotfiles，另需 GNU Stow。

[導入流程](BOOTSTRAP.md) · [工作模式](docs/concepts.md)

## 試用核心工具

```bash
scripts/bootstrap/discover.sh "$PWD"
scripts/setup.sh
source scripts/shell/sandbox-shell-init.sh
scripts/environment-status.sh --format json
scripts/repo-add.sh https://example.com/my-org/web-app.git web-app
scripts/workspace-new.sh web web-app:feat/first-task --describe "Work on the web app"
```

把範例網址換成自己的專案遠端。最後一個指令會建立位於
`workspaces/web/worktrees/web-app/` 的 checkout，並配置工作區的連接埠範圍、
資料庫後綴、manifest 和代理指引。需要並行開發時，可在同一工作區建立另一組
worktree。

## 提供的模組

- [核心](modules/core/MODULE.md)與[工作區生命週期](modules/workspaces/MODULE.md)
- [操作防護](modules/guardrails/MODULE.md)與[環境辨識](modules/environment/MODULE.md)
- [Dotfiles](modules/dotfiles/MODULE.md)與[命令捷徑](modules/shortcuts/MODULE.md)
- [共用 AGENTS.md](modules/agents-md/MODULE.md)與[技能](modules/skills/MODULE.md)
- 選用 [Herdr 終端](modules/herdr/MODULE.md)與[任務委派](modules/delegation/MODULE.md)，透過共享規格交接任務，並依負載、配額與模型政策安排工作。
- 選用[共享記憶](modules/memory/MODULE.md)，讓三種 CLI 共用你自行架設的 Hindsight 伺服器，每個工作區各有獨立的記憶庫。
- 選用[通知](modules/notify/MODULE.md)，可搭配本機桌面或遠端服務。
- 選用 [MCP](modules/mcp/MODULE.md)，從共用 TOML 產生各 CLI 的專案設定。
- 選用 [Forge 工具](modules/forge/MODULE.md)與[自訂命令指引](modules/sandbox-command/MODULE.md)。

可用 `tests/run.sh` 執行離線測試。[MIT 授權](LICENSE)
