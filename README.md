<h1 align="center">
  <img src="assets/product-doctor.svg" width="408" alt="戴着听诊器的终端"><br>
  Product Doctor
</h1>

<p align="center">
  <strong>Codex 开发技能</strong><br>
  先查现成方案，接续开发，逐项验收。
</p>

<p align="center">
  <a href="#安装">安装</a> · <a href="#使用">使用示例</a> · <a href="INSTALL.md">配置</a> · <a href="CHANGELOG.md">更新记录</a>
</p>

## 安装

复制给 Codex，装好后新开会话。

```text
请安装 Ann5t/product-doctor。
使用 GitHub 上的 main 分支，
按 INSTALL.md 设为开发默认技能。
保留现有配置并验证。
```

[正式版](https://github.com/Ann5t/product-doctor/releases/latest) · [试用预览版](https://github.com/Ann5t/product-doctor/releases) · [更新已有安装](INSTALL.md#更新与维护)

需要 Python 3.9+。独立技能包和插件包都能[离线安装](INSTALL.md#安装或换机恢复)，包含三个需求访谈技能。换机可恢复个人偏好，外发权限要重新确认。旧版进度留在本机，升级时[一次转换](references/migration.md)。

## 使用

设为默认后，直接在项目里描述任务。

**接着开发**

> 上次说好的功能，接着做完吧。

比如你说“发布新版并更新本机”，Codex 会分别检查公开下载包和本机运行的版本。只验过下载，不能算两项都完成。

- **中断了**　发布后断网，恢复时先查回执。已有结果先核实，换了版本单独验收。
- **改需求**　Codex 根据原话确认变更范围。说“两项都取消”时，两项一起撤回。说“取消导出，保留预览”时，预览继续。
- **重新验收**　约定交两份文件，首次少交一份就会提示。重开任务后，仍会逐份核对原来的交付清单。
- **缺设备**　先做不依赖设备的工作。环境恢复后可以原样重跑测试。

进度保存在本机，同一 Git 仓库换工作树也能接续。Codex 理解原话、选择下一步。脚本核对已登记的依赖、文件和回执。双方都漏掉的要求，脚本无法发现。

[进度与验收](references/progress.md) · [开发者验证指南](proofs/README.md)

**修复问题**

> 导出的 PDF 少了末页，帮我修好。

Codex 会从[经验表](references/lessons.md)选出适用的检查、复现问题，再用原文件导出并核对末页。小修不用建进度表。

**只做检查**

> 对照这次改动检查 README，只列问题。

Codex 会列出过时的步骤和依据，保留原文件。

**体验审查**

> 上次的链接修好了。第一次来的人能看懂怎么用吗？

Codex 会从读者看到的首页重新走一遍，找出容易犹豫的地方。即使链接都能打开，也会检查手机上能否看清主操作，并对照同类项目说明取舍。

按需调用时，在请求前加 `$product-doctor`。

---

[推送源码](INSTALL.md#git-自动交付)、[发布安装包](INSTALL.md#github-自动发版)和[同步经验](INSTALL.md#通用经验同步)默认关闭，可以分别开启。发版可选预览版或正式版。

[设计与取舍](docs/design.md) · [开发流程](references/development.md) · [写作与排版](references/github-writing.md) · [走查示例](references/walkthrough.md)
