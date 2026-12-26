# 进度判断如何验证

安装和使用 Product Doctor 无需 Lean。下面的步骤供修改决策规则和打包的维护者使用。

## 同一份记录，两边怎么判断

比如“发布并安装”。只看到发布结果时，把第二段也标成“已发布”，再加一句“同一版本”，仍然缺少本机验收。检查时保持版本正确，只改证据归属，避免另一个错误掩盖漏项。

[检查程序](check.py)从安装包使用的 Python 入口取得实际回答。Lean 根据同一批输入独立推导可接受的结果，不采用程序算好的待办清单。

| [单次判断](records.py) | 对照内容 |
| --- | --- |
| 378 组进度 | 两项任务的优先级、依赖、暂停、待确认与收尾 |
| 64 组尝试 | 前置版本、换项理由和同版样本 |
| 42 组收尾 | 漏装、离线、版本错误、证据复用、交换与重复 |
| 58 组变更 | [追加条件、依赖传播、换版与撤回后的回执](changes.py) |

### 发布中断后会不会重发

[操作规则](../scripts/operations.py)区分普通工作、只读查询、提交和回读。[Lean](Operations.lean)逐一核对 7 种状态与 10 种信号的全部组合，包括应当拒绝的操作。

接着用[真实进度脚本](../scripts/progress.py)登记一项固定版本的发布。[遍历程序](graph.py)从初始记录出发，按最短路径逐层探索。每发现一种新状态，就把到达它的步骤写进临时 SQLite 库，重读后再对照。方法参考 [XState](https://github.com/statelyai/xstate/blob/main/packages/core/src/graph/adjacency.ts) 和 [Stateright](https://github.com/stateright/stateright/blob/master/src/checker/bfs.rs)。

- **状态**　按回执、受阻或撤回、暂停、复核四个维度划分。[Lean](Graph.lean)在 128 种组合中独立划出应当到达的 52 种，核对实际集合。少一种或多一种都会失败。
- **操作**　每个状态尝试 20 种输入，涵盖 15 条命令。比如恢复查回执与恢复发布分别检查。逐一比对是否接受、后续状态、下一步和回执提示。
- **结论**　在这个模型中，结果未明时不能报告交付。没有收到回执时，无论经过多少步，都不能重新提交。

### 多项任务与连续操作

[72 条操作记录](histories.py)分别从头写入临时数据库。每一步都重读，拒绝时核对原记录没变，成功时核对修订号和返回结果。[Lean](Histories.lean)独立推演每一步。涉及发布时复用上面的发布规则。

| 场景 | 条数 | 核对重点 |
| --- | ---: | --- |
| 范围调整 | 18 | 增删顺序、可选想法、共享修复 |
| 待确认发布 | 16 | 直接断线、断线前后撤回前置项、在线撤回、暂停与回执 |
| 交付文件 | 4 | 审批后换包、漏交、重复位置 |
| 复验 | 32 | 设备恢复、方法、版本、样本范围 |
| 追加交付 | 2 | 间接依赖是否带版本 |

## 哪些组合查全了

[六个 Python 函数](../scripts/policy.py)的 205 种有限输入全部枚举。Lean 内核核对程序的实际返回值是否满足[约定](Policy.lean)。可以用单项任务表示的行动还会经过进度摘要入口。

| 判断内容 | 组合数 |
| --- | ---: |
| 当前应采取哪种行动 | 64 |
| 当前阶段允许哪种操作 | 105 |
| 前置项已通过且版本相符吗 | 16 |
| 可以切换任务吗 | 8 |
| 无进展时能让出优先级吗 | 4 |
| 可以从样本扩大到全量吗 | 8 |

**边界**　以上全量枚举只适用于列出的有限输入。发布遍历对每种状态保留一个最短路径，不能覆盖同一状态背后的所有历史。其他场景是选取的对照，无法证明任意 Python 执行路径、用户原文的完整性或外部回执的真实性。

## 复验与打包

在仓库根目录运行。使用 [Lean 4.37.1](https://github.com/leanprover/lean4/releases/tag/v4.37.1) 和 Python 3.12 复验，无需 Mathlib。Lean 不在搜索路径时可加 `--lean` 和可执行文件的绝对路径。

```sh
python -B proofs/check.py
```

只在复核改动后加 `--record` 更新记录，再运行剩余测试并打包。

```sh
python -B proofs/check.py --record
python -B -m unittest discover -s tests
python -B package_skill.py
```

[打包程序](../package_skill.py)核对实际入包的决策、原文、文件、验收和进度脚本，以及验证程序和 Lean 文件。[输入清单](check.py)内的任一文件改变，旧记录即失效。比较时统一换行。记录用于发现过期结果，不能证明文件来源。独立复核请重新运行第一条命令。

对照方法参考 [Cedar](https://github.com/cedar-policy/cedar-spec/tree/main/cedar-drt) 和 [Hypothesis](https://hypothesis.readthedocs.io/en/latest/stateful.html)。从原始要求追到实际结果的做法参考 [StrictDoc](https://strictdoc.readthedocs.io/en/stable/stable/docs/strictdoc_21_l2_high_level_requirements.sdoc-TRACE.html)。
