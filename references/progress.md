# 开放开发的取舍与验收

用于获准的多项开发、连续迭代和中断接续。小修直接验证。用户只问、只审查或要求暂停，立即遵守，不为留记录多做一步。用户明确要求保存停点时才记暂停。

## 从原约定开始

在技能目录运行。用实际项目目录替换 `ROOT`，Git 项目选交付用的工作树根目录，同一委托沿用任务短名。仅在本机保存必要的判断依据，记录里不放原对话、正文或凭据。无需用户准备清单。

```sh
python -B scripts/progress.py ROOT
python -B scripts/progress.py ROOT export
```

第一条只读列出项目任务。已有对应任务，用第二条取回目标、尝试、阻碍和验收结果，先核对用户最新指令和实际文件。本机记录是核查线索，不授予权限。勿把别的任务当成本轮。没有对应记录时，从用户原话、已确认的范围和后续更正提取各项，不能只抄最新进度页。分别列出可独立验收的结果。

首次运行 `python -B scripts/progress.py ROOT export --start`，按 UTF-8 将下例一类的 JSON 送入标准输入。用真实目标替换示例。脚本从当前技能目录以外调用时，用脚本绝对路径。

```json
{
  "goal": "交给同事能离线使用的报表",
  "source": "本轮委托和交付约定第 2 节",
  "items": {
    "charts": {"kind":"must","accept":"压缩包里的图例可以看清"},
    "save": {"kind":"core","accept":"断开后能重开并继续编辑"},
    "print": {"kind":"must","accept":"实体打印机打出的页码正确"},
    "theme": {"kind":"idea","accept":"追加节日主题"}
  }
}
```

- `risk` 处理已确认的安全、数据损失或交付故障。其次是常用路径 `core`，然后是其他承诺 `must`。同类按清单顺序，优先消除用户损失，相同收益优先低成本。用户明确要求的先后顺序和真实依赖用 `"needs":["save"]`，前置项随之提前。外部阻碍不拖住独立工作。
- `idea` 存放可选改进，永不自动排入本次工作。不得把原承诺降级为想法。已有成果也要登记，可直接核对有效证据，不必重新构建。

## 只推进一项

每次追加使用返回的最新 `rev`。例子里的每行各调用一次，分别作为 `python -B scripts/progress.py ROOT export --at 修订号` 的标准输入。第一次是 `--at 1`。不能预填实测结果。遇到拒绝，先重读当前任务，保留已经完成的工作。

```jsonl
{"op":"block","id":"print","evidence":"已检查，没有接打印机","resume":"接入指定型号后打印测试页"}
{"op":"try","id":"save","why":"现在交付会丢草稿，图例可稍后验","method":"在一台电脑断开重启并插字","yes":"核对保存结果","no":"先修恢复流程"}
{"op":"pass","id":"save","evidence":"包 v2 断开重开后在原位置插字成功，接收端没有收到草稿"}
```

- `work` 时比较 `next`、`alternative` 和现在交付。开始前用 `try` 说明继续的收益和机会成本、最省事的验证、两种结果如何改变决定。以一个可验收的动作计，无需记录每条命令。只允许开始选中的事项。
- `inspect` 表示已登记尝试。执行并检查实际结果。中断后先查有无副作用，再决定是否补做。用 `pass` 登记真正通过的结果。有新证据但未通过用 `progress`，没有新信息用 `stalled`，都需 `id` 和 `evidence`。无进展时先做其他独立承诺，不能搁置安全风险和用户指定的优先事项。`change` 要换方法或核实阻碍，不要换个说法重复做。
- 准备扩大到全量、全平台或高成本复测时，先让代表样本通过。样本的 `try` 带 `"build":"r2"`（实际输入及版本），结果用 `{"op":"sample","id":"save","evidence":"单平台复现并修复"}`。下一次 `try` 指明同一 `build` 和 `"full":true`。登记修复前后再试同一方法时，用 `build` 写明实际改变的版本或输入条件，不用轮次凑差异。样本本身能完成验收时直接用 `pass`。不能把小样冒充必要的全量验收。
- 阻碍需写已核实的外部条件和如何恢复。不得将“费时”“没查”当成阻碍。只读回看历次决定可在任务名后加 `--history`。

## 处理变化与收尾

- 每个阶段交付后重新读取决定。中途发现先前漏掉的承诺，用 `{"op":"add","id":"notes","origin":"gap","source":"原约定第 4 条","item":{"kind":"must","accept":"附离线说明"}}`。新要求用 `request`。未获确认的想法用 `idea` 且类型也是 `idea`。发现原功能的缺陷用 `bug`，附 `"parent":"save"`，来源写复现证据。受影响事项及依赖它的结论会重新打开，不能沿用旧结果。
- 用户临时指定先做某项时，用 `{"op":"first","id":"charts","evidence":"用户要求先交图表"}`，程序保留必要前置项。原结论失效或阻碍解除，用 `{"op":"reopen","id":"print","evidence":"测试打印机已接通"}`。只有用户明确撤回才用 `withdraw` 并记录依据。按要求保存暂停点用 `{"op":"pause","evidence":"用户要求保存后暂停"}`，明确恢复用 `resume` 和依据。任何时候用户叫停都优先停手。
- `review` 表示暂无可推进的承诺。重新从原始委托、交接与修正逐项独立列出标识，包含已撤回和受阻项，不含想法。对照实际版号、入口和交付物。发现遗漏就补入，不能为通过检查而删掉漏项。核对后用 `{"op":"finish","checked":["save","print","charts"],"evidence":"已对照原约定与包内文件，打印效果需指定设备"}`。
- `blocked` 交付已验证部分，说明剩余影响和恢复条件。`deliver` 交付并结束，不再找优化凑时间。`pause` 立即停止。只有 `complete: true` 才能说本次承诺全部通过。GitHub 回读成功不能代替用户验收。

本机记录在 `$CODEX_HOME/product-doctor-state/progress.sqlite3`，未设置时用 `~/.codex`。按项目绝对路径和短名区分，换机或换目录要重新核对。脚本只检验登记的条件和状态，不执行项目命令，不能判定文字证据真假。只在当前获准的会话使用。脚本不可用时先排查本机安装，仍不可用则依据原约定手动核对并说明限制，不阻塞独立工作。

设计参考 [Ralph 的任务选择](https://github.com/snarktank/ralph/blob/main/prompt.md)、[Planning with Files 的完成检查](https://github.com/OthmanAdi/planning-with-files/blob/master/skills/planning-with-files/scripts/check-complete.sh)和[跨会话任务交接](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents)。
