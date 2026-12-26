# 进度判断如何验证

安装和使用 Product Doctor 无需 Lean。下面的步骤供修改决策规则和打包的维护者使用。

## 同一份记录，两边怎么判断

例如任务是“发布并安装”。执行记录只有发布，复核也只填发布。即使两张表相符，原文的第二段仍没有结果。程序应拒绝收尾，保留原记录。

[检查程序](check.py)把同一批[合成输入](records.py)交给实际 Python 入口和 [Lean 规则](Records.lean)。两边分别判断。Lean 不采用 Python 算好的待办列表来决定能否收尾。

- **进度判断，378 组。** 两项任务的状态、优先级或依赖变化后，核对下一步、剩余项、阻碍和完成标志。
- **开始操作，64 组。** 核对前置版本、优先级、换项理由和同版样本。
- **收尾，24 组。** 模拟漏装、设备离线和安装成功。检查删短原文、漏验或版本不符时能否阻止误报。

收尾案例分别写入临时 SQLite 库中的独立任务。核对拒绝后修订号不变，成功后读写一致。每组对照都有可定位的编号。出现差异时，先查报告中的输入和两边的约定。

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

另外三条定理约束完成、暂停和版本匹配。例如，只要传入的未完成清单非空，就不能报告全部完成。清单长度不限。

**边界**　466 组对照是选定的场景。Lean 核对传入的数据，不能证明 Python 解释器、输入转换或任意长的操作历史都正确。原文是否齐全、实测是否真实、用户是否拿到正确版本，都要另外核实。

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

[打包程序](../package_skill.py)对照本次实际入包的决策、原文核对、验收和进度脚本，以及验证程序和 Lean 文件。八份源码任一改变，旧记录即失效。比较时统一换行。记录用于发现过期结果，不能证明文件来源。独立复核请重新运行第一条命令。

对照方法参考 [Cedar](https://github.com/cedar-policy/cedar-spec/tree/main/cedar-drt)。从原始要求追到实际结果的做法参考 [StrictDoc](https://strictdoc.readthedocs.io/en/stable/stable/docs/strictdoc_21_l2_high_level_requirements.sdoc-TRACE.html)。
