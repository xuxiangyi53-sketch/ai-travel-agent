import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class M15FrontendWiringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = (ROOT / "static/explore/store.js").read_text(encoding="utf-8")
        cls.app = (ROOT / "static/explore/app.js").read_text(encoding="utf-8")
        cls.bridge = (ROOT / "static/explore/bridge.js").read_text(encoding="utf-8")
        cls.explore_html = (ROOT / "templates/explore.html").read_text(encoding="utf-8")
        cls.plan_html = (ROOT / "solver_web/plan_page.html").read_text(encoding="utf-8")
        cls.travel_html = (ROOT / "templates/travel.html").read_text(encoding="utf-8")
        cls.workspace_js = (ROOT / "static/journey/workspace.js").read_text(encoding="utf-8")

    def test_photo_fields_are_isolated_from_solver_request(self):
        self.assertIn("photoUrl", self.store)
        self.assertIn("photoSource", self.store)
        self.assertIn("isSafePhotoUrl", self.store)
        self.assertIn("delete", self.store)  # 配额剥离递归会删除图片字段
        self.assertIn('"photoUrl"', self.store)
        self.assertIn('"photoSource"', self.store)

    def test_explore_ui_renders_thumbnails_and_one_click_copy(self):
        self.assertIn("photoOrInitial", self.app)
        self.assertIn("list-thumb", self.app)
        self.assertIn("生成路线（", self.app)
        self.assertIn("正在生成路线…", self.app)
        self.assertIn("createAutorunNonce", self.app)
        self.assertIn("autorun=", self.app)
        self.assertNotIn("去确认路线", self.explore_html)
        self.assertIn('id="generateDraftBtn"', self.explore_html)

    def test_bridge_uses_nonce_pending_and_plan_priority(self):
        self.assertIn('params.get("plan")', self.bridge)
        self.assertIn("consumeAutorunNonce", self.bridge)
        self.assertIn("readPendingPlan", self.bridge)
        self.assertIn("showPendingBanner", self.bridge)
        self.assertIn("我确认未创建，手动重试", self.bridge)
        self.assertIn("source: \"autorun\"", self.bridge)
        # plan= 分支必须在 autorun 之前直接返回。
        plan_pos = self.bridge.index('if (params.get("plan")')
        autorun_pos = self.bridge.index("const nonce = params.get(\"autorun\")")
        self.assertLess(plan_pos, autorun_pos)

    def test_solver_page_has_result_focus_and_query_recovery(self):
        self.assertIn("xwy-result-focus", self.plan_html)
        self.assertIn("xwyParamBar", self.plan_html)
        self.assertIn("xwyContinueQuery", self.plan_html)
        self.assertIn("继续查询", self.plan_html)
        self.assertIn("markPendingPlan", self.plan_html)
        self.assertIn("clearPendingPlan", self.plan_html)
        self.assertIn("submitPlan", self.plan_html)
        self.assertIn("source === \"manual\"", self.plan_html)
        # POST 成功后的轮询失败不能直接重新 POST /plan。
        polling_error = self.plan_html.split('查询方案进度失败', 1)[1].split("xwyContinueQuery", 1)[0]
        self.assertNotIn('api("/plan"', polling_error)

    def test_travel_page_uses_integrated_planner_v2_shell(self):
        # 融合方案已改为同一页面内的 planner-v2 工作台，不再使用 iframe 拼接旧站。
        self.assertIn('id="planner"', self.travel_html)
        self.assertIn("/static/travel/planner-v2.js", self.travel_html)
        self.assertIn("/static/travel/planner-v2.css", self.travel_html)
        self.assertNotIn("/static/journey/workspace.js", self.travel_html)

    def test_embedded_child_pages_delegate_navigation_to_parent(self):
        self.assertIn('classList.add("xwy-embed")', self.explore_html)
        self.assertIn('classList.add("xwy-embed")', self.plan_html)
        self.assertIn('type: "xwy:autorun"', self.app)
        self.assertIn('type: "xwy:return-basket"', self.bridge)
        self.assertIn("html.xwy-embed header", self.plan_html)

    def test_javascript_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("当前环境未安装 Node")

        files = [
            ROOT / "static/explore/store.js",
            ROOT / "static/explore/app.js",
            ROOT / "static/explore/bridge.js",
            ROOT / "static/journey/workspace.js",
        ]
        for path in files:
            result = subprocess.run([node, "--check", str(path)], capture_output=True, text=True, timeout=30)
            self.assertEqual(0, result.returncode, msg=f"{path.name}: {result.stderr}")

        scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", self.plan_html, flags=re.S)
        inline_scripts = [js for js in scripts if js.strip()]
        self.assertTrue(inline_scripts)
        for index, js in enumerate(inline_scripts):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tmp:
                tmp.write(js)
                tmp_path = tmp.name
            result = subprocess.run([node, "--check", tmp_path], capture_output=True, text=True, timeout=30)
            self.assertEqual(0, result.returncode, msg=f"plan inline script {index}: {result.stderr}")


if __name__ == "__main__":
    unittest.main()
