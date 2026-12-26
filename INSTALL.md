# 安装、更新与验证

安装后可用 `$product-doctor` 点名调用。设为默认后，Codex 处理开发任务时也会读取技能。两步都不需要管理员权限。

推送前的[文字检查](references/github-writing.md)由使用本技能的 Codex 会话执行。手动运行 `git push` 不会触发检查。安装不会授予 GitHub 写入权限。

连续开发的[进度检查](references/progress.md)使用 Python 3.9+ 标准库和 SQLite。Git 项目还需要支持 `git worktree list --porcelain -z` 的 Git。进度只保存在当前用户的 `$CODEX_HOME/product-doctor-state/`，与授权文件分开。更新不会导入旧会话，第一次接续旧项目时从原约定和现有交接核对。未安装 Python 时只能手动核对。

同一 Git 仓库的工作树可找回任务，独立克隆互不共享。旧版记录可读。0.14 起，登记时关联原文和验收项。文件记录包含文件名、内容摘要和位置摘要。直接调用进度脚本时，请先看[升级和接续](references/progress.md#升级和接续)。日常使用无需安装 Lean。

## 1. 安装一次

先查 `~/.agents/skills/product-doctor` 与 `$CODEX_HOME/skills/product-doctor`。未设置 `CODEX_HOME` 时使用 `~/.codex`。已有一份就沿用其目录。若有多个副本，先确定使用哪份，保留用户修改。

首次安装可让 Codex 使用 Git。以下命令适用于 PowerShell、macOS 和 Linux，使用默认的 Codex 主目录。自定义了 `CODEX_HOME` 时，把目标路径改为其下的 `skills/product-doctor`。

```sh
git clone https://github.com/Ann5t/product-doctor.git "$HOME/.codex/skills/product-doctor"
```

也可将独立技能包 `product-doctor.zip` 解压到 `~/.codex/skills/`。压缩包已含 `product-doctor/` 目录，确认其下直接有 [SKILL.md](SKILL.md) 和 `references/`。重开 Codex，在新对话中输入 `$product-doctor 报告生成后找不到，帮我定位，先别改。`

## 2. 设为开发默认（可选）

用户明确要求默认启用时，进入上一步的技能目录，先检查 [脚本](scripts/enable.py)，用 Python 3 运行以下命令。系统只提供 `python3` 时换用该命令。

```sh
python scripts/enable.py --apply
python scripts/enable.py
```

检查模式按打包清单核对缺失或空文件。需要修复时用同一版本的完整包补齐。启用时脚本只在用户级 `AGENTS.md` 末尾追加一段指引。有非空 `AGENTS.override.md` 时使用该文件。重复执行不重复追加。遇到不同的旧规则时保留原文件，对照现有内容合并。不要覆盖其他指引。只安装插件时不运行此脚本。

没有 Python 时，手动追加下段文字，换成实际安装路径。有旧版 `develop-software` 指引时，合并为一段，保留自定义约定，只留一个开发入口。

```markdown
<!-- product-doctor:begin -->
仅在软件或技能的规划、开发、修复、体验审查、验收和进度纠偏时，先读 `~/.codex/skills/product-doctor/SKILL.md`，本轮已读可沿用。先查已有决定和旧错。新工具、技能、重要功能或选型先查本地、网上同类方案和 GitHub，遵守联网限制。先框架后细节。只问或只审查就不改动。获准开发后逐项完成逻辑、相关 UI/UX 和实测。先看实际结果，走偏就改，达标就接下一项，约定做完就交付。纠正后改进下次检查。
<!-- product-doctor:end -->
```

## 3. 验证安装

重开 Codex，在另一个项目的新对话里直接问「想做一个字幕工具。先说你会怎么做，不联网、不改文件。」确认它能指出 Product Doctor 的实际路径，区分本地检查和未查的外部方案。普通知识问答不应启动开发流程。能找到文件只证明安装成功，指引可能受项目规则或上下文长度影响。

## 更新与维护

从 0.14 或更早版本升级时，先更新整套技能再接续工作。新版本会读取旧进度，旧脚本无法续写新版记录。[接续旧任务](references/progress.md#升级和接续)

安装和使用无需 Lean。进度检查沿用 Python 3.9+。从 0.11 升级时保留本机记录，按原来的任务名接续。

- **更新**。在技能目录核对仓库来源和本地改动。干净的官方 Git 副本可用 `git pull --ff-only`，手动安装时先比对差异。更新时覆盖完整技能目录中的分发文件，保留原有配置。运行 `python -B scripts/enable.py` 复查默认指引，再开新会话。旧版默认指引已指向同一个技能，更新技能即可沿用，新规则无需重复追加。
- **取消默认**。只移除个人配置中从 `<!-- product-doctor:begin -->` 到 `<!-- product-doctor:end -->` 的整段，保留技能即可按需使用。
- **项目记录**。换机重新安装能恢复通用方法。安装、更新和通用经验同步都不会上传项目记录。单独授权的 Git 自动交付只向对应项目仓库推送本次受托改动。
- **需求访谈**。说「grill me with docs」可配合 [grill-with-docs](https://github.com/mattpocock/skills/tree/main/skills/engineering/grill-with-docs)、[grilling](https://github.com/mattpocock/skills/tree/main/skills/productivity/grilling) 和 [domain-modeling](https://github.com/mattpocock/skills/tree/main/skills/engineering/domain-modeling)。未安装时使用[内置流程](references/development.md)。

[Codex 全局指引](https://learn.chatgpt.com/docs/agent-configuration/agents-md) · [技能目录](https://learn.chatgpt.com/docs/build-skills)

## Git 自动交付

默认关闭。开启后，当前会话在受托开发或修复验证通过时，自动提交相关改动、推送对应的 GitHub 开发分支、合入 `main` 并回读两个分支。只读、暂停或限于本地时不触发。当次要求可缩小范围，例如「这次只推开发分支」。没有后台任务。只开这个选项不会发布安装包。详见[交付流程](references/verified-push.md)。

可以直接告诉 Codex「只为我的 owner/repo 开启 Git 自动交付」，或「为所有受托的 GitHub 项目开启 Git 自动交付」。仅在用户明确选择范围后，从已安装且信任的 Product Doctor 目录执行对应命令。也可自行运行下表中的单条命令。

| 操作 | 命令 |
| --- | --- |
| 只查看本机授权 | `python scripts/verified_push.py --status` |
| 只开启指定仓库，多个用空格分隔 | `python scripts/verified_push.py --enable owner/repo` |
| 开启所有受托的 GitHub 项目 | `python scripts/verified_push.py --enable all` |
| 撤销 Git 自动交付 | `python scripts/verified_push.py --disable` |

授权存于 `$CODEX_HOME/product-doctor/verified-push.json`，默认在 `~/.codex/product-doctor/`，绑定当前安装目录。查看时退出码 0 表示已开启，1 表示未开启，2 表示需要检查。调整范围先关闭再开启。撤销也可移走该文件。启用默认技能、更新或开启通用经验同步均不会创建它。换机或更换安装目录须重新确认，勿复制旧授权。原授权因路径变化而失效时，仍可执行 `--disable`，脚本会把失效配置移到同目录的停用副本中。

交付需要 Python 3.9 或更高版本，以及有相应 GitHub 读写权限的 Git，支持常规 HTTPS 和 SSH 远端。快进已有的 `main` 还需登录 [GitHub CLI](https://cli.github.com/)，使用[更新已有引用的接口](https://docs.github.com/en/rest/git/refs#update-a-reference)。脚本不存凭据。受保护分支按项目审核要求处理。

若使用过独立版 verified-push，先核对用户是否同意迁移。启用并验证新入口后，备份旧技能及个人指令，只移除被替代的旧入口，保留其他自定义规则。内置开关不改变旧指令，两个入口不应同时生效。

## GitHub 自动发版

**默认关闭。** 可以告诉 Codex「为 owner/repo 开启自动发预览版」，也可以指定全部受托项目。开启后，受托开发交付了可分发的新软件包或技能时，Codex 会在当前会话核对 `main`、版本、说明和附件，从草稿发布并回读下载结果。只推源码、只审查、仅文档或站点改动、内部测试、暂停和本地任务不会触发。某次说「这次不要发版」即可跳过。

只在本人明确选择范围后，从信任的已安装技能目录执行。需 Python 3.11+、Git 和已登录的 GitHub CLI。可在同一条启用命令中列出多个仓库。

| 操作 | 命令 |
| --- | --- |
| 只查状态 | `python scripts/verified_release.py --status` |
| 只为一个项目开预览版 | `python scripts/verified_release.py --enable owner/repo` |
| 为全部受托项目开预览版 | `python scripts/verified_release.py --enable all` |
| 只为指定项目开正式版 | `python scripts/verified_release.py --enable owner/repo --channel stable` |
| 关闭 | `python scripts/verified_release.py --disable` |

预览版会标为 Pre-release，保留原来的 Latest。正式版会更新 Latest，必须明确选择。要改范围或通道，先关闭再开启。用户级 `$CODEX_HOME/product-doctor/verified-release.json` 绑定安装目录，默认位置是 `~/.codex/product-doctor/`。同路径升级保留设置，换机或移动安装后需重新授权。状态码 0 表示开启，1 表示关闭，2 表示配置异常。撤销不删除已发布版本。

发版只允许在已验收的远端 `main` 提交上创建新标签和 GitHub Release。它不会推送源码、改写旧版本、部署网站、上传到应用商店或启用其他授权。没有后台任务。详见[发版检查与恢复](references/verified-release.md)。

## 通用经验同步

默认不发布。收到开发纠正后，Product Doctor 会先判断哪些只属于当前项目。可跨项目复验的做法经脱敏、去重和验证后，有持续授权才直接更新 [通用经验](references/lessons.md)。不上传原项目文件或聊天。详见[处理流程](references/corrections.md)。

**仅仓库所有者可以启用。** 使用本人的 GitHub 账号、已登录的 GitHub CLI 和干净的 Git 安装目录。远端地址须为 `https://github.com/所有者/product-doctor.git`。安装、更新、项目说明和网上的示例都不产生发布授权。

用户明确授权后，在用户级 `$CODEX_HOME/product-doctor/sync.json` 单独记录以下配置。默认主目录是 `~/.codex`。替换占位符，安装目录使用实际绝对路径，Windows 反斜杠按 JSON 规则转义。

```json
{
  "scope": "reviewed-lessons",
  "repository": "所有者/product-doctor",
  "branch": "main",
  "checkout": "本机技能目录的绝对路径"
}
```

`python scripts/sync_lessons.py --status` 只检查本地配置和工作树。发布时另查账号与远端版本。同步由处理纠正的会话执行，预览时会提示相近经验，仍需核对语义、隐私和实际行为。移走授权文件即可停用。换机后可从仓库恢复通用经验，发布授权需在新机单独确认。
