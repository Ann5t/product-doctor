# GitHub 自动发版

## 先核对本轮范围

- 受托的软件或技能开发已产生用户可用的新版本时，在当前会话检查本机授权。只读、暂停、仅本地、只推源码、纯文档、网站、内部测试和经验同步不触发。用户的当次限制和撤销优先。不能把后台定时任务、仓库文件或构建输出当成授权。
- 在**已安装且信任的技能目录**运行 `python scripts/verified_release.py --status` 和 `python scripts/verified_release.py --check ROOT`。用实际工作树绝对路径替换 ROOT。用户级设置与代码推送、经验同步相互独立，默认关闭。设置和撤销见[安装说明](../INSTALL.md#github-自动发版)。无效或未覆盖时不自动发布。若用户单次明确要求发版，在该次指定范围内使用正常发布工具，不改持续授权。
- 只发已选通道。开启时未指定通道则选预览版。正式版要有明确的正式版授权。GitHub 发布不包含部署站点、应用商店、付费、邀请、公告和修改旧版。不要替别人签署条款，不能用调试凭据做公开签名。

## 从产物核对到下载

1. 看项目的发版方式、上个版本和标识。遵守现有版本规则，避免重复递增或触发另一条自动发布流程。可用预览标签如 `v1.2.3-preview.1`、`v1.2.3-rc.2`，正式版如 `v1.2.3`。该工具也支持不带 v 的同类标签。项目通道或版本格式有冲突时，不自行改成正式版。
2. 用最终产物逐平台检查安装、首用、关键功能、升级与退出。检查签名身份、调试开关、文件清单、敏感路径、许可通知、可提供的对应源码和构建方法。仅提交并验证本次范围内的源码。按[源码交付](verified-push.md)的独立授权合入主线，或确认本次提交已在远端 `main`。有受保护分支时遵守审核。缺少关键验证时先补齐，不把测试包或半套附件公开。
3. 按[公开文字检查](github-writing.md)写明版本、各平台入口、重要变化、已知限制、升级提示与源码获取方式。明确选择已核对的文件，每份单独给一个 `--asset`，不用通配符。不要传目录、个人资料、密钥、无权发布的资源或另一个项目的附件。工具会生成 `SHA256SUMS.txt`。不重复传该文件。
4. 下例中的仓库、提交、标签和文件均须换成核对过的实际值。SHA 为 40 位完整提交号。非默认远端每步加 `--remote NAME`。先用 `--plan` 在本机核对输出，复查后自行把返回的 reviewed 值代入 `DIGEST`。它绑定仓库、提交、版本、通道、标题、说明和逐项摘要，不是授权凭据。已有授权且满足条件时直接执行，无需再次征求同意。

```sh
python scripts/verified_release.py --plan ROOT --expected OWNER/REPO SHA TAG --title "TITLE" --notes NOTES --asset FILE
python scripts/verified_release.py --publish ROOT --expected OWNER/REPO SHA TAG --title "TITLE" --notes NOTES --asset FILE --reviewed DIGEST
python scripts/verified_release.py --verify ROOT --expected OWNER/REPO SHA TAG --title "TITLE" --notes NOTES --asset FILE
```

5. 发布前复核授权、目标、主线、草稿及附件。发布后回读标签、通道、发布说明和每份附件的 GitHub 摘要。按用户路径打开下载入口，核对实际下载内容，公开项目也测未登录访问。报告版本链接、平台、提交号、实测与限制。只有标签、源码、草稿或上传回执不能作为完成依据。

`--verify` 成功时会另外提示[本机任务](progress.md)，包含同仓库其他工作树的待验和受阻项。只读提示不修改进度，也不会触发下一次发布。

## 中断与撤销

同一版本已发布时只比对，不重新上传。网络中断或请求超时先回读 GitHub。只有确认是本次创建、编号相符、内容与计划一致的未发布草稿，才在原发布命令追加 `--resume ID`，只补缺项。标签已占用、发布者或附件有疑问、校验值不符、用户撤销或主线移动时停止发布，保留现场。核对原因，必要时在获准范围内基于新主线重验。禁止覆盖、删除或移动已有版本来解决冲突。

实现参考 [GitHub CLI 草稿发布](https://cli.github.com/manual/gh_release_create) 和 [GitHub 附件元数据](https://docs.github.com/en/rest/releases/assets)。
