import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import collect


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "需要 Node.js 验证页面实际渲染")
class RepositoryPrivacyTest(unittest.TestCase):
    """以 mock 仓库名验证两处榜单的页面展示口径。"""

    def test_private_repository_names_are_not_rendered(self):
        data = {
            "sources": {
                "github": {
                    "user": {},
                    "repos": {
                        "top_starred": [
                            {"name": "mock-private-secret", "stars": 3, "private": True},
                            {"name": "mock-public-example", "stars": 2, "private": False},
                        ],
                        "recent_active": [
                            {"name": "mock-private-secret", "pushed_at": "2027-01-01", "private": True},
                            {"name": "模-示例后缀", "pushed_at": "2027-01-01", "private": True},
                            {"name": "自在飞花", "pushed_at": "2027-01-01", "private": True},
                            {"name": "😀demo", "pushed_at": "2027-01-01", "private": True},
                        ],
                    },
                    "contributions": {},
                },
            },
        }
        html = collect.TEMPLATE.read_text(encoding="utf-8").replace(
            collect.DATA_PLACEHOLDER, json.dumps(data, ensure_ascii=False)
        )
        # 数据初始化与源码保留原始值，页面执行后才检查用户可见的 DOM。
        script = re.search(r"<script>\s*(const DATA[\s\S]*?)</script>", html).group(1)
        visible_text = subprocess.run(
            [
                "node",
                "-e",
                """
const elements = {};
global.document = {getElementById: id => elements[id] ||= {innerHTML: ''}};
global.window = {addEventListener: () => {}};
const source = require('fs').readFileSync(0, 'utf8');
new Function(source)();
process.stdout.write(elements.sources.innerHTML);
""",
            ],
            input=script,
            text=True,
            capture_output=True,
            check=True,
            encoding="utf-8",
            cwd=ROOT,
        ).stdout
        self.assertNotIn("mock-private-secret", visible_text)
        self.assertIn("mock-public-example", visible_text)
        self.assertEqual(visible_text.count("mock-***"), 2)
        self.assertIn("模-***", visible_text)
        self.assertNotIn("示例后缀", visible_text)
        self.assertIn("自***", visible_text)
        self.assertNotIn("在飞花", visible_text)
        self.assertIn("😀***", visible_text)
        self.assertNotIn("demo", visible_text)


if __name__ == "__main__":
    unittest.main()
