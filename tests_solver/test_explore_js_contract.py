import shutil
import subprocess
import unittest
from pathlib import Path


class ExploreJavaScriptContractTest(unittest.TestCase):
    def test_store_contract_with_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("当前环境未安装 Node，跳过前端纯函数契约测试")
        script = Path(__file__).parent / "js" / "explore_store.contract.js"
        result = subprocess.run(
            [node, str(script)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(0, result.returncode, msg=result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
