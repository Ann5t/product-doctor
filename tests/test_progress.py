"""Keep process, persistence and input checks here. proofs/check.py covers decision tables."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from package_skill import build, NAME


def item(accept, kind="must", **fields):
    return {"kind":kind, "accept":accept, **fields}


def trial(key, method="实际重开", **fields):
    return dict(op="try", id=key, method=method, why="先消除保存失败，推迟图表", yes="交付该能力", no="修正数据丢失") | fields


def result(key, op="pass", evidence="关闭后重开，内容一致", **fields):
    return dict(op=op, id=key, evidence=evidence, **fields) | ({"request":evidence} if op=="withdraw" else {})


def audit(*keys, text="交付原订功能", **outcomes):
    entries = []
    for i, key in enumerate(keys):
        status, build = outcomes.get(key, ("pass", None))
        entries.append(dict(part=min(i+1,len(text.splitlines())),id=key,status=status,
                            build=build,seen=f"实测结果 {i+1} {key}"))
        if key in keys[:i]:
            entries[-1]["shared"] = "核对同一项原始约定和撤回"
    return dict(op="finish", request=text, audit=entries)


class ProgressTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "独立用户"
        self.root = self.base / "项目 甲"
        self.root.mkdir()
        with ZipFile(build(self.base)) as package:
            package.extractall(self.base)
        self.tool = self.base / NAME / "scripts/progress.py"
        self.rev = 0

    def call(self, *args, data=None, ok=True, root=None):
        p = subprocess.run(
            [sys.executable, "-B", str(self.tool), str(root or self.root), *map(str, args)],
            env=dict(os.environ, CODEX_HOME=str(self.home)), cwd=self.root,
            input=json.dumps(data, ensure_ascii=False) if data is not None else "",
            capture_output=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(p.returncode, 0 if ok else 2, p.stdout + p.stderr)
        return json.loads(p.stdout) if ok else p.stderr

    def start(self, items, **kw):
        plan = dict(goal="完成约定的编辑和交接", source="交付清单及本轮消息", request="交付原订功能", items=items,
                    brief={k:v["accept"] for k,v in items.items() if v["kind"] != "idea"})
        r = self.call("abc","--start",data=plan,**kw)
        if isinstance(r,dict):
            self.rev = r["rev"]
        return r

    def act(self, data, ok=True):
        r = self.call("abc","--at",self.rev,data=data,ok=ok)
        if ok:
            self.rev = r["rev"]
        return r

    def test_original_scan_is_blind_and_source_is_reread_at_finish(self):
        source = self.base / "验收原件.txt"
        source.write_text("保存草稿，重新打开", encoding="utf-8-sig")
        self.assertEqual(self.call("--scan","--request",source),{"1":"保存草稿","2":"重新打开"})
        self.assertFalse(self.home.exists())
        plan = dict(goal="测试", source="约定", brief={"save":"保存","use":"读取"})
        self.rev = self.call("abc","--start","--request",source,data=plan)["rev"]
        for k in ("save","use"):
            self.act(trial(k))
            self.act(result(k))
        check = dict(op="finish",audit=[
            dict(part=1,id="save",status="pass",seen="保存文件可见"),
            dict(part=2,id="use",status="pass",seen="重开后保留原内容")])
        source.write_text("保存草稿，删除记录",encoding="utf8")
        self.call("abc","--at",self.rev,"--request",source,data=check,ok=False)
        source.write_text("保存草稿，重新打开",encoding="utf8")
        self.assertTrue(self.call("abc","--at",self.rev,"--request",source,data=check)["complete"])

    def test_handoff_priorities_and_end(self):
        self.assertEqual(self.call(), [])
        self.assertFalse(self.home.exists())
        items = {"charts":item("导出按日图"),"theme":item("可选主题","idea"),
                 "watch":item("真机表盘显示"),"edit":item("重开能输入","core")}
        initial = self.start(items)
        self.assertEqual(initial["next"], "edit")
        self.assertCountEqual(initial["available"], ["edit", "charts", "watch"])
        self.act(result("edit", "first", "用户要求先验证输入"))
        self.act(trial("charts"),False)
        registered = self.act(trial("edit"))
        self.assertIn("已登记", registered["reason"])
        resumed = self.call("abc")
        self.assertEqual(resumed["action"], "inspect")
        self.assertNotEqual(registered["reason"], resumed["reason"])
        self.act(result("edit",evidence=""),False)
        self.assertEqual(self.act(result("edit"))["next"],"charts")
        self.act(result("watch","block","检查无手表连接",resume="接入手表"))
        self.act(trial("charts"))
        self.assertEqual(self.act(result("charts",evidence="打开导出文件，图例正确"))["action"],"review")
        self.act(audit("edit","charts"),False)
        stopped = self.act(audit("charts","watch","edit",watch=("block",None)))
        self.assertEqual(stopped["action"],"blocked")
        self.assertFalse(stopped["complete"])
        self.assertEqual(self.act(result("watch","reopen","已接入测试表"))["next"],"watch")
        self.act(trial("watch","对照设备显示"))
        self.act(result("watch",evidence="表盘实际显示"))
        self.assertTrue(self.act(audit("charts","watch","edit"))["complete"])
        self.assertEqual(self.call("abc")["action"],"deliver")
        self.assertFalse(list(self.root.iterdir()))

    def test_repeat_and_scale(self):
        self.start({"edit":item("草稿无丢失")})
        self.act(trial("edit",no="交付该能力"),False)
        self.act(trial("edit",build="b"))
        self.assertEqual(self.act(result("edit","stalled","没有区分两种情况"))["action"],"change")
        self.act(trial("edit"," 实际重开 ",build="b"))
        self.act(result("edit","stalled","已恢复环境，仍然丢失草稿"))
        self.act(trial("edit","切换账户后看原文件",build="b"))
        self.act(result("edit","sample","在单一目标手动重试，保留内容"))
        self.act(trial("edit","打发布包",build="c",full=True),False)
        self.act(trial("edit","打发布包",build="b",full=True))
        self.act(result("edit","progress","发现跨平台丢失"))
        self.act(trial("edit","打全包重验",build="b",full=True),False)
        self.act(trial("edit","比对文件版本",build="c"))
        self.act(result("edit","sample","新目标已改正"))
        self.act(trial("edit","打发布包",build="c",full=True))
        self.act(result("edit",evidence="两种目标安装后重开成功"))
        self.assertTrue(self.act(audit("edit",edit=("pass","c")))["complete"])

    def test_false_finish_does_not_erase_scope(self):
        self.start({"run":item("可重开"),"note":item("主题","idea")})
        self.act(trial("run"))
        self.act(result("run"))
        self.act(audit("run","export"),False)
        old = self.rev
        self.act({"op":"add","id":"export","origin":"idea","item":item("导出"),"source":"想法"},False)
        self.act({"op":"add","id":"export","origin":"gap","item":item("导出"),"source":"原清单第二项",
                  "affects":[],"reason":"独立功能"})
        self.call("abc","--at",old,data=audit("run"),ok=False)
        self.act(audit("run"),False)
        self.assertEqual(self.call("abc")["remaining"],["export"])
        self.act(trial("export"))
        self.act(result("export",evidence="重开表格核对末行"))
        self.act(audit("run","export"))
        self.assertEqual(self.call("abc")["action"],"deliver")
        self.start({"empty":item("丢弃第一版")},ok=False)
        self.assertEqual(self.call("abc","--history")[0]["event"]["items"]["run"],item("可重开"))
        self.assertTrue((self.home/"product-doctor-state"/"progress.sqlite3").is_file())
        self.assertFalse((self.home/"product-doctor").exists())

    def test_regression_reopens_only_affected_evidence(self):
        items = {"palette":item("调色板"), "export":item("导出","core",needs=["save"]),
                 "save":item("原始文件"), "share":item("共享","core",needs=["export"])}
        self.assertEqual(self.start(items)["next"],"save")
        for key in ("save","export","share","palette"):
            self.act(trial(key))
            self.act(result(key))
        self.act(audit(*items))
        event = {"op":"add","origin":"bug","id":"lost","source":"取消后再导出为空",
                 "item":item("取消不丢内容","risk"),"parent":"save"}
        self.act(dict(event,parent="missing"),False)
        self.assertEqual(self.act(event)["remaining"],["lost","save","export","share"])
        self.act(trial("lost","取消测试"))
        self.act(result("lost",evidence="终止时原记录保留"))
        # A report alone is not a new build. The repaired build can genuinely
        # reproduce the same observation using the original procedure.
        self.act(trial("save"))
        self.act(result("save"),False)
        self.act(result("save","stalled","仍是旧记录，尚未换包"))
        self.act(trial("save",build="after-fix"))
        self.assertEqual(self.act(result("save"))["next"],"export")
        self.act(result("save"),False)
        self.assertEqual(self.call("abc")["items"]["save"]["build"],"after-fix")

    def test_pause_is_sticky_with_unresolved_side_effects(self):
        self.start({"import":item("导入记录")})
        self.act(trial("import","检查重复导入"))
        self.assertEqual(self.act({"op":"pause","evidence":"要求存下停点"})["action"],"pause")
        self.act(result("import"), False)  # Even an outstanding command cannot advance while paused.
        self.assertEqual(self.call("abc")["action"],"pause")
        self.assertEqual(self.act({"op":"resume","evidence":"明确继续"})["action"],"inspect")
        self.assertEqual(self.call("abc")["attempt"]["method"],"检查重复导入")
        self.act(result("import",evidence="确认只导入一次"))
        self.assertTrue(self.act(audit("import"))["complete"])

    def test_dependencies_and_project_isolation(self):
        self.start({"a":item("入口",needs=["b"]), "b":item("依赖",needs=["a"])},ok=False)
        self.start({"a":item("入口",needs=["missing"])},ok=False)
        self.start({"a":item("入口",needs=["later"]),"later":item("新设计","idea")},ok=False)
        self.start({"a":item("入口",needs=["b"]),"b":item("依赖"),"c":item("独立")})
        self.act({"op":"block","id":"b","evidence":"未授权"},False)
        r = self.act(result("b","block","未授权",resume="获准"))
        self.assertEqual(r["next"],"c")
        self.assertEqual(r["blocked"],["b"])
        self.act(trial("c"))
        self.act(result("c"))
        self.assertEqual(self.act(audit("a","b","c",a=("waiting",None),b=("block",None)))["action"],"blocked")
        other = self.base / "项目 乙"
        other.mkdir()
        self.assertEqual(self.call(root=other),[])
        self.call("abc",root=other,ok=False)
        self.call("abc","--start",root=other,data=dict(goal="另一个目标",source="订单",request="导出",brief={"z":"导出"}))
        self.assertEqual(self.call("abc")["action"],"blocked")
        self.assertEqual(self.call("abc",root=other)["next"],"z")

    def test_malformed_input_cannot_skip_a_stage(self):
        self.start({"one":item("打开")})
        for invalid in ({"op":"try","id":"one"},dict(trial("one"),full="false"),
                        {"op":"block","id":"one","evidence":" ","resume":"明天"},
                        {"op":"withdraw","id":"one","evidence":""},
                        {"op":"try","id":"one","unexpected":True},
                        {"op":"reopen","id":"one","evidence":"没执行过"}):
            self.act(invalid,False)
        self.assertEqual(self.call("abc")["rev"],1)

    def test_changed_scope_and_no_optional_work(self):
        self.start({"base":item("保留原有操作"),"labels":item("美化","idea")})
        self.act({"op":"add","id":"rename","item":item("支持更名"),"origin":"request","source":"用户追加","request":"更名"})
        self.act(result("base","withdraw","用户明确取消原功能"))
        current = self.call("abc")
        self.assertEqual((current["next"], current["goal"]), ("rename", "支持更名"))
        self.assertEqual(current["withdrawn"], ["base"])
        self.assertEqual(current["original_goal"], "完成约定的编辑和交接")
        self.act(trial("rename"))
        self.act(result("rename",evidence="保存后新标题存在"))
        self.act({"op":"add","id":"more","origin":"idea","source":"以后考虑","item":item("统计","idea")})
        self.assertTrue(self.act(audit("base","rename","base",text="交付原订功能\n更名\n用户明确取消原功能",base=("withdraw",None)))["complete"])
        self.assertEqual(self.call("abc")["ideas"],["labels","more"])

    def test_new_idea_does_not_restart_a_finished_job(self):
        self.start({"current":item("当前承诺")})
        self.act(trial("current"))
        self.act(result("current"))
        self.act(audit("current"))
        r = self.act(dict(op="add", id="style",origin="idea",source="随手想到",
                          item=item("切换布局","idea")))
        self.assertEqual(r["action"],"deliver")
        self.assertTrue(r["complete"])
        self.assertEqual(self.act(dict(op="add",id="new",origin="request",source="用户补充",request="补充项目",
                                       item=item("新增承诺"),affects=[],reason="独立工作"))["next"],"new")

    def test_user_order_has_priority_but_respects_dependencies(self):
        self.start({"search":item("检索","core"),"index":item("索引"),"report":item("报表",needs=["index"])})
        self.act(result("report","first",""),False)
        r = self.act(result("report","first","用户要求先交报表"))
        self.assertEqual(r["next"],"index")
        self.act(trial("index"))
        self.act(result("index"))
        self.act(trial("report"))
        self.assertEqual(self.act(result("report"))["next"],"search")

    def test_only_one_writer_can_start_the_same_revision(self):
        self.start({"x":item("校验")})
        clients = [subprocess.Popen(
            [sys.executable, "-B", str(self.tool), str(self.root), "abc", "--at", "1"],
            env=dict(os.environ, CODEX_HOME=str(self.home)), cwd=self.root,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8",
        ) for _ in range(2)]
        for client in clients:
            client.stdin.write(json.dumps(trial("x")))
            client.stdin.close()
            client.stdin = None
        results = [client.communicate(timeout=10) for client in clients]
        self.assertEqual(sorted(c.returncode for c in clients),[0,2],results)
        self.assertEqual(self.call("abc")["rev"],2)
        self.assertEqual(self.call("abc")["action"],"inspect")

    def test_reopening_build_invalidates_checked_samples(self):
        self.start({"sample":item("验收单一入口"),"bundle":item("跨设备",needs=["sample"])})
        self.act(trial("sample"))
        self.act(result("sample"))
        self.act(trial("bundle",build="b"))
        self.act(result("bundle","sample","前置版本当时通过"))
        self.act(result("sample","reopen","上游改动"))
        self.act(trial("sample",build="fixed"))
        self.act(result("sample",evidence="新入口核对成功"))
        self.act(trial("bundle","重做全部检查",build="b",full=True),False)

    def test_uninformative_attempt_yields_to_independent_work(self):
        items = {"search":item("打开结果","core"),"export":item("导出"),
                 "theme":item("选色","idea")}
        self.start(items)
        self.act(trial("search"))
        row = self.act(result("search","stalled","样本不包含已删除记录"))
        self.assertEqual(row["next"],"export")
        self.assertIn("search",row["remaining"])
        self.act(trial("export"))
        self.assertEqual(self.act(result("export"))["action"],"change")
        self.act(trial("search","从回收站记录构造反例"))
        self.assertEqual(self.act(result("search", evidence="已屏蔽删除项"))["action"],"review")
