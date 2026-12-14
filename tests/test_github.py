import json
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest.mock import patch

from sources import github


class ContributionsTest(unittest.TestCase):
    """贡献数查询：窗口拼接 + 解析 + GraphQL 报错处理。"""

    def setUp(self):
        self.now = datetime(2026, 12, 14, 3, 0, tzinfo=timezone.utc)
        self.payload = {
            "user": {
                "d1": {"contributionCalendar": {"totalContributions": 15}},
                "d7": {"contributionCalendar": {"totalContributions": 412}},
                "d30": {"contributionCalendar": {"totalContributions": 2501}},
                "d365": {
                    "contributionCalendar": {"totalContributions": 7225},
                    "totalCommitContributions": 7108,
                    "totalIssueContributions": 21,
                    "totalPullRequestContributions": 15,
                    "totalPullRequestReviewContributions": 0,
                },
            }
        }

    @patch("sources.github._graphql")
    def test_parses_windows_and_breakdown(self, graphql):
        graphql.return_value = self.payload
        result = github._contributions("yehuoshun", "token", self.now)
        self.assertEqual(result["d1"], 15)
        self.assertEqual(result["d7"], 412)
        self.assertEqual(result["d30"], 2501)
        self.assertEqual(result["d365"], 7225)
        self.assertEqual(
            result["breakdown"], {"commits": 7108, "issues": 21, "pulls": 15, "reviews": 0}
        )

    @patch("sources.github._graphql")
    def test_query_covers_four_windows_and_breaks_down_year(self, graphql):
        graphql.return_value = self.payload
        github._contributions("yehuoshun", "token", self.now)
        query = graphql.call_args.args[0]
        self.assertIn('user(login: "yehuoshun")', query)
        self.assertIn("d1: contributionsCollection", query)
        self.assertIn("d365: contributionsCollection", query)
        self.assertIn('to: "2026-12-14T03:00:00Z"', query)
        self.assertIn('from: "2026-12-13T03:00:00Z"', query)   # 1 天
        self.assertIn('from: "2025-12-14T03:00:00Z"', query)   # 365 天
        self.assertIn("totalCommitContributions", query)

    @patch("sources.github._graphql", return_value={"user": None})
    def test_unknown_user_raises(self, graphql):
        with self.assertRaises(github.GitHubError):
            github._contributions("nobody", "token", self.now)

    def test_graphql_error_payload_raises(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps(
                    {"errors": [{"message": "Could not resolve to a User"}]}
                ).encode("utf-8")

        with patch("sources.github.urllib.request.urlopen", return_value=Resp()):
            with self.assertRaises(github.GitHubError) as ctx:
                github._graphql("{ user(login: \"x\") { login } }", "token")
        self.assertIn("Could not resolve to a User", str(ctx.exception))

    def test_http_error_reports_status(self):
        err = urllib.error.HTTPError("https://api.github.com/graphql", 401, "Bad credentials", {}, None)
        with patch("sources.github.urllib.request.urlopen", side_effect=err):
            with self.assertRaises(github.GitHubError) as ctx:
                github._graphql("{ viewer { login } }", "token")
        self.assertIn("HTTP 401", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
