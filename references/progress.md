# 开放任务的接续与验收

仅用于已获准的连续开发。小修直接实测。只问、只审查、叫停时不写记录。命令在本技能目录运行，`ROOT` 换成项目根目录，`export` 换成同一委托的短名。中文输入用 UTF-8。每次写入送一个 JSON 对象到标准输入。

## 接手

```sh
python -B scripts/progress.py ROOT
python -B scripts/progress.py ROOT export
```

列出已有委托，再读相符的一项。先核对最新指令、工作树、版本和文件。出现 `other_worktree` 时检查上次成果的实际位置。不能把另一分支的结果当成本地已生效。上次操作尚未确认时先查副作用，已有成果直接验证。任务名后加 `--history` 可读原始记录。

## 进度与原记录不符

如果命令报告承诺丢失、受阻状态改变或收尾结论不符，本次写入不会生效。用 `python -B scripts/progress.py ROOT export --history` 查原始记录。此命令不重新执行验收，不能用它证明任务已完成。先核对任务、版本和最后一次实际结果。不要删库、重做已经执行的操作或把错误当作完成。安装包损坏时先恢复完整的同版文件。

## 先看原文

这一步由 Codex 做。找最初的委托、明确同意的方案和后续更正。只取本次有关的原文，删去敏感内容。用户只说“好”时，还要取回同意的内容。不要从计划或进度表反推要求。

```sh
python -B scripts/progress.py ROOT --scan --request REQUIREMENTS.txt
```

`--scan` 只读指定材料，不打开进度库。它按换行、标点和常见连接词编号。先从每段提取可检验的结果，一段有多个要求就分开。断句只是提示，含义由执行者判断。

- **有原件**。用 `--request` 读取 UTF-8 文本。多个文件按时间顺序重复传入。不要把私有材料放进仓库。
- **来自对话**。给 `--scan` 的标准输入传纯文本。写进度时将相同文本放在 JSON 的 `request` 中。两种方式选一种，不要求用户另备文件。
- **隐私**。程序只为 `request` 的各段保存摘要。`source` 只写来源，`brief` 和验收依据只写必要事实。这些字段会留在本机。原文不可查时先找回来源，标明未核对的范围，不用待办清单冒充。

## 首次登记

`brief` 每个结果一项。`items` 只补依赖、优先级或交付方式。

```sh
python -B scripts/progress.py ROOT export --start
```

```json
{
  "goal": "交付能离线续写的报表工具",
  "source": "首轮委托",
  "request": "断网能继续输入。提供可下载的安装包。检查实体打印页码。",
  "brief": {"save":"断网后能继续输入","zip":"用户可下载并打开新版","print":"实体打印页码正确"},
  "items": {
    "save":{"kind":"core"},
    "zip":{"needs":["save"],"output":"file"},
    "theme":{"kind":"idea","accept":"新主题"}
  }
}
```

已有独立验收清单时可用 `--brief 文件` 传入 `brief` 的 JSON 对象，输入中省去该字段。仍需提供原文。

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

用户补充（`add` 的 `origin` 为 `request`）或撤回（`withdraw`）时，附上这次变更对应的 `request` 原文。同一句话既撤回又新增，两个操作可使用同一段原文。也可以提供按时间追加的完整原件。补录已有漏项用 `gap`，不重复登记原文。

- 补遗漏用 `{"op":"add","id":"notes","origin":"gap","source":"原约定第 4 项","item":{"accept":"离线帮助可用"}}`。新请求用 `request`。默认重新核对交付物。只影响部分结果时指定 `affects` 数组与 `reason`。有已验项但未标出交付物时必须明确影响范围。完全独立才用空数组。
- 已有承诺出现缺陷用 `origin:"bug"` 并指定 `parent`。受影响的验收会重开。独立想法用 `origin:"idea"` 和 `kind:"idea"`。
- `first` 指定用户明确要求先做的事项。`reopen` 重开失效结果或解除已核实的阻碍。`withdraw` 只用于用户撤回，连带撤回独占缺陷，保留共享工作。以上操作都要 `id` 和 `evidence`。撤回硬依赖后，只有确认该关系已不需要才用 `detach` 并给出 `parent` 和依据。
- 用户要求保存停点才记 `pause`，明确恢复用 `resume`，两者只加 `evidence`。叫停优先，不能为了留记录延迟停手。

## 收尾

1. 出现 `review` 时，从原件重新运行 `--scan`。先不看待办，逐段核实用户能拿到的结果、版本或实际阻碍。补充和撤回也要核对。
2. 再与任务对照。漏项用 `add` 补回，失效结果用 `reopen` 重验。每个原文段号和每个承诺都要有对应依据。可选想法不参与。
3. 将完整原文和逐项观察一起提交。文件用 `--file` 再读一遍，已验且未撤回的每份最终文件都要提供。示例中先验过 `save` 和 `zip`，两项都是 `r2`，打印机尚未接入。

```sh
python -B scripts/progress.py ROOT export --at REV --file report.zip
```

```json
{
  "op": "finish",
  "request": "断网能继续输入。提供可下载的安装包。检查实体打印页码。",
  "audit": [
    {"part":1,"id":"save","status":"pass","build":"r2","seen":"断网重开后可续写，原内容仍在"},
    {"part":2,"id":"zip","status":"pass","build":"r2","seen":"从公开链接下载并安装后显示 r2"},
    {"part":3,"id":"print","status":"block","seen":"未连接打印机，接入后核实页码"}
  ]
}
```

- `part` 是从 1 开始的段号。`id` 是对应事项。`seen` 写观察到的事实，不能复用一条结论。多项对应同一段时重复段号。同一结果确实回答多段时，从第二条起用 `shared` 说明关联。例如原功能及其撤回要用同一编号。下载成功和本机生效要分别验。
- `status` 取 `pass`（已验，有版本时填写实测 `build`）、`block`（外部受阻）、`waiting`（等待前置）或 `withdraw`（已撤回）。版本区分大小写。
- 上例应返回 `blocked`。交付可用部分，说明未验内容和恢复条件。`pause` 立即停手。只有 `deliver` 且 `complete:true` 才能按本次验收报告完成。GitHub 回执只证明该次交付操作。
- 程序核对已输入的原文段落、任务、状态、版本和文件。无法证明提供的原文没有遗漏、证据真实或两次判断相互独立。资料缺失时明确保留未验项。

## 升级和接续

进度留在 `$CODEX_HOME/product-doctor-state/progress.sqlite3`，默认位于 `~/.codex` 下。旧版记录可读，`legacy_review` 表示当时没有逐段复核。新写入的 `finish` 一律使用原文和 `audit`。升级前没有原文摘要的任务，首次按新格式收尾时建立摘要。

只有提示 `legacy` 时才用 `{"op":"adopt","brief":{"id":"原验收条件"}}` 补齐旧承诺。补漏且已有验收时，和 `add` 一样说明 `affects` 与 `reason`。已有尝试先查实际结果，再补漏。版本不符的旧验收会重开。旧工作树重名时回原目录核对。换机或项目搬迁后重查原约定。脚本不可用时先排查安装，明确说明哪些检查未执行。

参考 [Ralph](https://github.com/snarktank/ralph/blob/main/prompt.md)、[Superpowers](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md) 和 [Git 工作树](https://git-scm.com/docs/git-worktree)。
