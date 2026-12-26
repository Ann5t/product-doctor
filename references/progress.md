# 开放任务的接续与验收

仅用于已获准的连续开发。小修直接实测。只问、只审查、叫停时不写记录。命令在本技能目录运行，`ROOT` 换成项目根目录，`export` 换成同一委托的短名。中文输入用 UTF-8。每次写入送一个 JSON 对象到标准输入。

## 接手

```sh
python -B scripts/progress.py ROOT
python -B scripts/progress.py ROOT export
```

列出已有委托，再读相符的一项。先核对最新指令、工作树、版本和文件。出现 `other_worktree` 时检查上次成果的实际位置。不能把另一分支的结果当成本地已生效。上次操作尚未确认时先查副作用，已有成果直接验证。任务名后加 `--history` 可读原始记录。

## 进度与原记录不符

如果命令报告承诺丢失、受阻状态改变或收尾结论不符，本次写入不会生效。用 `python -B scripts/progress.py ROOT export --history` 查原始记录。先核对任务、版本和最后一次实际结果。不要删库、重做已经执行的操作或把错误当作完成。安装包损坏时先恢复完整的同版文件。

## 首次登记

直接从用户委托、原约定和后续更正独立提取 `brief`，每个可验收结果一项，包括本机更新等后续动作。先看原材料，不从进度表或已做的事倒推。只存必要摘要，不复制聊天、正文、账号或凭据。用 `items` 补优先级和依赖，不必再抄验收条件。

```sh
python -B scripts/progress.py ROOT export --start
```

```json
{
  "goal": "交付能离线续写的报表工具",
  "source": "用户最初的交付要求和补充的打印约定",
  "brief": {"save":"断网后能继续输入","zip":"用户可下载并打开新版","print":"实体打印页码正确"},
  "items": {
    "save":{"kind":"core"},
    "zip":{"needs":["save"],"output":"file"},
    "theme":{"kind":"idea","accept":"新主题"}
  }
}
```

已有独立验收清单时可用 `--brief 文件` 读入上述 `brief` 对应的 JSON 对象，输入中省去该字段。源材料需要执行者判断。原件和复核若同时漏掉同一承诺，程序无法凭空发现。

- 默认 `must`。优先处理数据损失等 `risk`，其次是日常路径 `core`。额外想法 `idea` 不自动开工。
- `needs` 是硬依赖，前置验收有版本时后续必须同版。`after` 只表示顺序，适合独立版本、不同项目。不要把普通先后顺序写成技术依赖。
- 最终交付的文件标 `output:"file"`。可用链接、服务、本机启用等标 `output:"result"`。各交付环节用同一构建标识。不同发布线分别核对。

## 执行

用返回的最新 `rev` 替换下方修订号。按可验收的结果记录，不逐条登记命令。例子里的每行各调用一次。拒绝时重读进度，保留已有成果。

```sh
python -B scripts/progress.py ROOT export --at REV
```

```jsonl
{"op":"block","id":"print","evidence":"未接入指定打印机","resume":"接入后打印测试页"}
{"op":"try","id":"save","build":"r2","method":"离线重开后插字","why":"先排除草稿丢失","yes":"检查下载包","no":"修复恢复流程"}
{"op":"pass","id":"save","evidence":"旧段落保留，重开后可在原位置续写"}
```

- `work` 比较下一项、备选和现在交付。想先做另一个可行的独立事项，在 `try` 加 `instead` 说明实际取舍。不能跳过风险、用户指定的顺序或依赖。交付物的 `try` 必须给出实际的 `build`。
- `inspect` 先查当前尝试。返回 `lesson` 时，执行其中适用的反例，`pass` 加 `applied` 写明具体操作和结果。误匹配用 `skip` 说明原因。无提示也要核对相关项目经验。
- 有进展未通过用 `progress`，无新证据用 `stalled`，均加 `id` 与 `evidence`。`change` 时换有区分力的办法。同样的动作确需换序测试时，用 `change` 说明顺序改变了什么。只有实际输入、版本或条件变化才改 `build`。外部阻碍用 `block` 写明已核实的事实和恢复条件。修复关联代码不会自动解除阻碍。
- 全量或高成本操作先做代表样本。`try` 指明 `build`，结果用 `sample`。下一次 `try` 带同一 `build` 和 `"full":true`。样本本身满足约定时可直接 `pass`。
- 文件通过时给命令加 `--file 实际文件`，多个文件重复指定。只记录文件名和 SHA-256。先核对下载、安装与实际行为，摘要一致只证明文件相同。

## 调整范围

- 补遗漏用 `{"op":"add","id":"notes","origin":"gap","source":"原约定第 4 项","item":{"kind":"must","accept":"离线帮助可用"}}`。新请求用 `request`。默认重新核对交付物。只影响部分结果时指定 `affects` 数组与 `reason`。有已验项但未标出交付物时必须明确影响范围。完全独立才用空数组。
- 已有承诺出现缺陷用 `origin:"bug"` 并指定 `parent`。受影响的验收会重开。独立想法用 `origin:"idea"` 和 `kind:"idea"`。
- `first` 指定用户明确要求先做的事项。`reopen` 重开失效结果或解除已核实的阻碍。`withdraw` 只用于用户撤回，连带撤回独占缺陷，保留共享工作。以上操作都要 `id` 和 `evidence`。撤回硬依赖后，只有确认该关系已不需要才用 `detach` 并给出 `parent` 和依据。
- 用户要求保存停点才记 `pause`，明确恢复用 `resume`，两者只加 `evidence`。叫停优先，不能为了留记录延迟停手。

## 收尾

每次阶段交付后读回进度。`review` 时从原材料重新列出验收标识，包含补充、缺陷、受阻和撤回项，不含想法。对照实际交付版本、用户入口和验收结果。漏项先补，不能照抄进度凑齐。用 `{"op":"finish","checked":["save","print","zip"],"evidence":"已核对原定功能、真实下载包和打印阻碍"}`，并用 `--file` 重新传入全部已验收且未撤回的最终文件。

`blocked` 交付已验证部分，说明剩余影响和恢复条件。`deliver` 且 `complete:true` 才可报告全部通过。`pause` 停手。GitHub 回执不代替验收。

进度仅在本机的 `$CODEX_HOME/product-doctor-state/progress.sqlite3`。未设置时使用 `~/.codex`。同一 Git 仓库的工作树可接续，独立克隆和普通目录分开。旧版记录可读。接续后，与前置版本不符的旧验收会重开。接续旧任务时用 `{"op":"adopt","brief":{"id":"原验收条件"}}` 覆盖原有承诺。补漏且已有验收时，和 `add` 一样说明 `affects` 与 `reason`。已有尝试时先接续并核对结果，再用 `add` 补漏。旧工作树重名时回原目录核对。换机或项目搬迁后重查原约定。脚本不可用时先排查安装，再按原材料手动复核并说明限制。

参考 [Ralph](https://github.com/snarktank/ralph/blob/main/prompt.md)、[Superpowers](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md) 和 [Git 工作树](https://git-scm.com/docs/git-worktree)。
