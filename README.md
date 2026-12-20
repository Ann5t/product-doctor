<h1 align="center">
  <img src="assets/product-doctor.svg" width="408" alt="戴着听诊器的终端"><br>
  Product Doctor
</h1>

<p align="center">
  <strong>Codex 开发技能</strong><br>
  查找现成方案，接续开发，逐项验收。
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

使用[安装包](https://github.com/Ann5t/product-doctor/releases)请看对应版本的说明。

## 使用

设为默认后，直接在项目里描述任务。

**接着开发**

> 上次说好的功能，接着做完吧。

Codex 会从本机读回上次的进度。比如安装包已生成，先打开验证，避免再打一遍。

- 还有承诺没验完，先查数据损失和日常使用问题。
- 只差真机时，交付已验证的部分，列出还缺的实测。
- 只剩额外想法时，到此收尾。

[查看进度如何保存和核对](references/progress.md)

**修复问题**

> 导出的 PDF 少了末页，帮我修好。

Codex 会先复现问题。修好后，用原文件重新导出，打开 PDF 核对末页。

**只做检查**

> 对照这次改动检查 README，只列问题。

Codex 会列出过时的步骤和依据，保留原文件。

**重新验收**

> 上次的链接修好了。第一次来的人能看懂怎么用吗？

Codex 会从读者看到的首页重新走一遍，找出容易犹豫的地方。即使链接都能打开，也会检查手机上能否看清主操作，并对照同类项目说明取舍。

按需调用时，在请求前加 `$product-doctor`。

---

[推送源码](INSTALL.md#git-自动交付)、[发布安装包](INSTALL.md#github-自动发版)和[同步经验](INSTALL.md#通用经验同步)默认关闭，可以分别开启。发版可选预览版或正式版。

[开发流程](references/development.md) · [写作与排版](references/github-writing.md) · [走查示例](references/walkthrough.md)
