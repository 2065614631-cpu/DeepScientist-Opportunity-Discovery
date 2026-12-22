# DeepScientist 机会发现增强版：完整安装指南

本仓库是 [ResearAI/DeepScientist](https://github.com/ResearAI/DeepScientist) `v1.6.0` 的增强分支，主要新增：

- arXiv 监测 → 论文初筛 → 机会分析 → 深度文献调研 → 最终推荐
- deep-scout 前的 arXiv API 确定性查新（`closest_prior_work` / `novelty_audit`）
- 机会发现 Web 工作台 `/opportunity`
- 全文关键词检索、筛选、按更新时间/arXiv 日期排序与按日折叠
- 连接器里的机会问题路由、长报告文档化、中文汇报规则

> **重要：** 请不要用 `npm install -g @researai/deepscientist` 安装本仓库的增强功能——npm 上的公开包是上游版本。本仓库要从源码安装，先 `git clone`，再运行仓库里的 `bash install.sh`。

## 0. 安装前准备

推荐环境：

- **Windows 10/11 + WSL2（Ubuntu 24.04）**；或原生 Linux；macOS 也可
- **Node.js >= 18.18**、npm >= 9、git、Python 3
- 一个已经能独立跑通的 runner；第一次建议使用 **Codex**
- 首次安装依赖需要访问 npm/网络，通常需要几分钟

以下命令均在 **WSL2 的 Ubuntu 终端**里执行（或原生 Linux 终端）。不要用 `sudo` 运行 `install.sh` 或 `ds`。

## 1. 准备 WSL2（已有则跳过）

在 Windows 的**管理员 PowerShell** 中执行：

```powershell
wsl --install -d Ubuntu-24.04
```

安装完成后重启 Windows，按提示创建 Ubuntu 用户名和密码。验证：

```powershell
wsl -l -v
```

列表里应看到 `Ubuntu-24.04`，版本为 `2`。之后从开始菜单打开 “Ubuntu 24.04” 终端即可。后面的命令都在这个终端里执行。

## 2. 安装基础工具和 Node.js

在 Ubuntu 终端中：

```bash
sudo apt-get update
sudo apt-get install -y git curl ca-certificates python3 python3-venv gh
```

安装 Node.js 22（满足 `>=18.18`）：

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt-get install -y nodejs
node -v
npm -v
```

`node -v` 应为 `v22.x`，`npm -v` 应大于等于 `9`。如果已经装过符合条件的 Node.js 可以跳过。

## 3. 获取本仓库

本仓库已公开，直接克隆即可，不需要登录 GitHub：

```bash
mkdir -p ~/src
cd ~/src
git clone https://github.com/2065614631-cpu/DeepScientist-Opportunity-Discovery.git
cd DeepScientist-Opportunity-Discovery
```

也可以在 GitHub 仓库页面点击绿色 **Code → Download ZIP** 下载源码，然后在 WSL 中解压并进入目录。

如果你习惯使用 GitHub CLI，也可以（需先安装 `gh` 并完成登录）：

```bash
gh repo clone 2065614631-cpu/DeepScientist-Opportunity-Discovery
cd DeepScientist-Opportunity-Discovery
```

## 4. 安装 DeepScientist

在当前仓库目录执行：

```bash
bash install.sh
```

它会：

- 把当前这份带机会发现增强的源码复制到 `~/DeepScientist/cli`
- 安装 npm 依赖并构建 Web UI / TUI（首次需要网络，耗时几分钟）
- 生成 `ds` 命令包装器到 `~/.local/bin`
- 把运行数据目录保持在 `~/DeepScientist`（现有数据不会被覆盖；可以从已有数据继续）

安装完成后，如果 `ds` 还找不到：

```bash
export PATH="$HOME/.local/bin:$PATH"
```

为了以后新开终端也能直接使用：

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
```

验证：

```bash
ds --help
```

## 5. 配置 runner（以 Codex 为例）

先让底层 runner 独立可用：

```bash
which codex
codex login
```

如果提示找不到 `codex`，可以安装它的全局 CLI：

```bash
npm install -g @openai/codex
codex login
```

然后检查 DeepScientist 是否识别：

```bash
ds doctor --runner codex
```

如果已经能通过 `codex` 独立工作，可以跳过这里的登录。Claude Code / Kimi / OpenCode 的配置见仓库 `docs/zh/24_CLAUDE_CODE_PROVIDER_SETUP.md`、`docs/zh/27_KIMI_CODE_PROVIDER_SETUP.md`、`docs/zh/25_OPENCODE_PROVIDER_SETUP.md`；第一次建议先用 Codex。

### 可选：改用 OpenAI 兼容 API（例如学术助手接入的 API）

机会发现的 AI 分析默认使用 Codex CLI。如果已有 OpenAI 兼容的 Chat Completions API，可以在启动 `ds` 前设置环境变量：

```bash
export DEEPSCIENTIST_OPPORTUNITY_API_BASE_URL="https://your-gateway.example/v1"
export DEEPSCIENTIST_OPPORTUNITY_API_MODEL="your-model-id"
export DEEPSCIENTIST_OPPORTUNITY_API_KEY="your-local-key"
ds --port 20999
```

也可以只设置 `DEEPSCIENTIST_OPPORTUNITY_API_KEY_ENV="你的环境变量名"` 来复用已有密钥环境变量。设置后，机会发现的初筛、评分、机会生成和 deep-scout 会改走该 API；未设置时仍用 Codex。该 API 后端没有 web 搜索工具，deep-scout 只依据自动 arXiv 查新候选和给定摘要评估，不声称做过外部网页检索。详见[机会发现流水线说明](docs/zh/92_OPPORTUNITY_DISCOVERY.md)。


## 6. 启动并打开机会发现工作台

启动：

```bash
ds --port 20999
```

如果浏览器没有自动打开，在 Windows 浏览器中访问：

- DeepScientist：<http://127.0.0.1:20999>
- 机会发现：<http://127.0.0.1:20999/opportunity>

WSL2 默认会把 Windows 的 `localhost` 转发到 WSL。如果打不开，先确认 `ds` 仍在终端中运行，再尝试用 `http://localhost:20999/opportunity`。

首次使用：

1. 打开 `/opportunity` 的 **研究画像**，填写研究方向、关注来源和实验室能力，保存。
2. 可先点 **立即运行一轮** 验证流程：arXiv 监测 → 机会分析 → 深度调研 → 最终推荐。
3. 在画像页确认开启定时监测。增强版默认按 arXiv 公告节奏运行：美国东部时间周日–周四 20:10（公告后 10 分钟、自动处理夏令时；北京时间夏季约 08:10 / 冬季约 09:10），周五、周六不运行。
4. 在 **机会分析** 中查看筛选和深评状态；在 **最终推荐** 中接受、继续观察或暂不采用。接受会在 DeepScientist 中创建并启动研究任务。

停止 DeepScientist：

```bash
ds --stop
```

## 7. 更新、数据与卸载

更新到本仓库最新代码：

```bash
ds --stop
cd ~/src/DeepScientist-Opportunity-Discovery
git pull
bash install.sh
```

数据位置：

- 运行数据/配置/Quest/机会库：`~/DeepScientist`
- 已安装的 CLI 代码：`~/DeepScientist/cli`
- 启动命令：`~/.local/bin/ds`

升级前建议先备份 `~/DeepScientist` 中的配置和研究数据。

卸载程序（保留本地数据）：

```bash
ds uninstall
```

只有确认不再需要任何数据时，才手动删除 `~/DeepScientist`。

## 8. 可选：连接器与文档

- 机会发现工作台说明：[docs/zh/92_OPPORTUNITY_DISCOVERY.md](docs/zh/92_OPPORTUNITY_DISCOVERY.md)
- 微信连接器：[docs/zh/10_WEIXIN_CONNECTOR_GUIDE.md](docs/zh/10_WEIXIN_CONNECTOR_GUIDE.md)
- 安全边界：DeepScientist 可以执行命令、修改文件、联网和发送外部消息；不要把 `0.0.0.0` 端口或反向代理地址直接公开到公网，不要在带敏感数据的生产机上首次试用。先在隔离环境里使用非 root 账号。

## 常见问题

**`git clone` 返回 Repository not found？**  
仓库是公开的，克隆不需要 GitHub 登录。请确认仓库地址拼写正确，并检查当前网络能否访问 GitHub。

**`install.sh` 报 `Missing required command: node` 或 npm 版本不够？**  
回到第 2 步，确认 `node -v` >= v18.18、`npm -v` >= 9，再重新执行 `bash install.sh`。

**`ds` 找不到？**  
执行 `export PATH="$HOME/.local/bin:$PATH"`，或用绝对路径 `~/.local/bin/ds`。

**访问 `/opportunity` 没有增强功能？**  
确认安装的是本仓库的源码（`bash install.sh` 是在本仓库目录执行的）；npm 公开包不含这些增强。
