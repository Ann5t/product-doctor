# 安装、更新与验证

用 Python 3.9+ 一次安装 Product Doctor、三个需求访谈技能和开发任务的默认指引。可以同时恢复个人偏好。全程离线，无需管理员权限。系统只提供 `python3` 时，把下文的 `python` 换成 `python3`。

推送前的[文字检查](references/github-writing.md)由使用本技能的 Codex 会话执行。手动运行 `git push` 不会触发检查。安装不会授予 GitHub 写入权限。

连续开发的[进度检查](references/progress.md)使用 Python 3.9+ 标准库和 SQLite。Git 项目还需要支持 `git worktree list --porcelain -z` 的 Git。进度只保存在当前用户的 `$CODEX_HOME/product-doctor-state/`，与授权文件分开。已有本机进度时请按[更新与维护](#更新与维护)转换旧记录。安装不会导入对话历史。未安装 Python 时只能手动核对。

同一 Git 仓库的工作树可找回任务，独立克隆互不共享。旧版记录可读。0.14 起，登记时关联原文和验收项。文件记录包含文件名、内容摘要和位置摘要。直接调用进度脚本时，请先看[升级和接续](references/progress.md#升级和接续)。日常使用无需安装 Lean。

## 安装或换机恢复

先把信任的安装包解压到空目录，按下表进入对应目录。也可以从 [Git 仓库](https://github.com/Ann5t/product-doctor) 的本地副本运行。

| 来源 | 运行命令的目录 |
| --- | --- |
| 独立技能包 `product-doctor.zip` | 解压后的 `product-doctor/` |
| 插件包 `product-doctor-plugin.zip` | 解压后的 `skills/product-doctor/` |
| 源码 | 有 `SKILL.md` 的仓库根目录 |

没有备份时执行这一条命令。

```sh
python -B scripts/restore.py --apply
```

已有私有偏好备份时改用下面这条命令，把示例换成用户明确指定的文件绝对路径。

```sh
python -B scripts/restore.py --apply --preferences "$HOME/私有备份/偏好.json"
```

[恢复脚本](scripts/restore.py)使用两种包中相同的技能文件，统一安装到用户级 `$CODEX_HOME/skills/`。未设置 `CODEX_HOME` 时使用 `~/.codex`。这条路径不注册插件。若要通过宿主直接启用插件，请勿同时执行恢复命令，以免出现两份入口。

脚本会检查上面的目录和 `~/.agents/skills/`，沿用已有的同版 Product Doctor 和可用的同名依赖。发现多份、缺件或不同版本的 Product Doctor 时保留现场，请先[核对更新](#更新与维护)。缺少访谈技能时从包内安装 `grill-with-docs`、`grilling` 和 `domain-modeling`。它们来自 [Matt Pocock 的固定版本](https://github.com/mattpocock/skills/tree/688f28b1fffc493a91d0d92f4a41ec1a8a853194/skills)，随附 [MIT 许可](scripts/interviews/LICENSE)。安装时会去掉 Markdown 模板的 `.in` 后缀。

## 个人偏好和备份

需要跨项目沿用的协作习惯，写入用户级 `$CODEX_HOME/product-doctor/preferences.json`。没有这个文件也能使用。仅记录本人确认的偏好，使用 UTF-8。项目决定和进度留在对应项目的记录中。

```json
{
  "version": 1,
  "preferences": ["交付时先说明已验证的结果", "用中文解释术语"]
}
```

只有用户指定了私有存储位置并同意备份，才从技能目录运行以下命令。使用其他位置时替换为实际绝对路径。

```sh
python -B scripts/restore.py --backup "$HOME/私有备份/偏好.json"
```

只备份这一份偏好，已有不同内容时另选文件名。备份为明文，请核实存储位置的访问权限。恢复时保留本机偏好，按顺序追加尚未出现的条目。脚本验证文件结构，偏好文字需自行核对。不要把凭据、授权、项目资料写入偏好，也不要复制整个配置目录。换机后重新确认凭据和每项外发权限。偏好不会授予权限。

## 已安装时只调整默认入口

只需点名调用时，可以直接将独立包解压至 `$CODEX_HOME/skills/`，重开 Codex 后使用 `$product-doctor`。已有独立技能且只需启用默认指引时，在技能目录运行 `python -B scripts/enable.py --apply`。这条命令不安装其他技能。

两种启用方式都只在用户级 `AGENTS.md` 末尾追加一段指引。有非空 `AGENTS.override.md` 时使用该文件。重复执行不重复追加。遇到不同的旧规则时保留原文件，对照现有内容合并。不要覆盖其他指引。

没有 Python 时，手动追加下段文字，换成实际安装路径。有旧版 `develop-software` 指引时，合并为一段，保留自定义约定，只留一个开发入口。

```markdown
<!-- product-doctor:begin -->
仅在软件或技能的规划、开发、修复、体验审查、验收和进度纠偏时，先读 `~/.codex/skills/product-doctor/SKILL.md`，本轮已读可沿用。普通问答跳过开发流程。已有项目先接续，新项目先调研和对齐需求。先查已有决定和旧错。新工具、技能、重要功能或选型先查本地、网上同类方案和 GitHub，遵守联网限制。先框架后细节。只问或只审查就不改动。获准开发后逐项完成逻辑、相关 UI/UX 和实测。先看实际结果，走偏就改，达标就接下一项，约定做完就交付。纠正后改进下次检查。
<!-- product-doctor:end -->
```

## 验证安装

去掉恢复命令中的 `--apply` 再运行，只检查技能、默认入口和指定的偏好。退出码 0 表示已就绪，1 表示仍有待恢复项，2 表示需处理冲突或错误。只核对默认指引时，在技能目录执行 `python -B scripts/enable.py`。

重开 Codex，在新项目里问「想做一个字幕工具。先说你会怎么做，不联网、不改文件。」确认它先查本地方案并说明未查的外部方案。在已有项目中新开对话，确认它先接续该项目的决定。两处应沿用相同的个人偏好。普通问答应跳过开发流程。找到文件只证明安装成功，实际加载还受宿主、项目规则和上下文长度影响。

## 更新与维护

旧版有进度时，先停止旧脚本写入。更新整套技能后执行 `python -B scripts/migration.py --check`。返回 `ready` 时，按[一次性迁移](references/migration.md)核对清单并备份切换。返回 `empty` 或 `current` 时无需转换。继续使用原任务名，勿用旧脚本接续新版记录。安装和使用无需 Lean。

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

默认不发布。用户纠正、自查、独立审查和实践中发现的改进都可以复盘。先分清项目经验与通用做法，查明已有检查为何失效。脱敏、去重、复验有效且已有持续授权时，才在授权范围内更新[通用经验](references/lessons.md)，包括获准的整理与合并。不上传原项目文件、个人偏好或聊天。详见[处理流程](references/corrections.md)。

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

`python scripts/sync_lessons.py --status` 只检查本地配置和工作树。发布时另查账号与远端版本。由当前复盘的会话执行同步。移走授权文件即可停用。换机后可从仓库恢复通用经验，发布授权需在新机单独确认。
