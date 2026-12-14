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
        self.assertEqual(result["year_through"], "2026-12-14")

    @patch("sources.github._graphql")
    def test_query_covers_four_windows_and_breaks_down_year(self, graphql):
        graphql.return_value = self.payload
        github._contributions("yehuoshun", "token", self.now)
        query = graphql.call_args.args[0]
        self.assertIn('user(login: "yehuoshun")', query)
        self.assertIn("d1: contributionsCollection", query)
        self.assertIn("d365: contributionsCollection", query)
        self.assertIn('to: "2026-12-14T03:00:00Z"', query)     # 1 天窗口截止到此刻
        self.assertIn('from: "2026-12-13T03:00:00Z"', query)   # 1 天
        self.assertIn('from: "2025-12-14T03:00:00Z"', query)   # 近一年：此刻往前 365 天
        self.assertIn('to: "2026-12-14T03:00:00Z"', query)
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
                github._graphql('{ user(login: "x") { login } }', "token")
        self.assertIn("Could not resolve to a User", str(ctx.exception))

    def test_http_error_reports_status(self):
        err = urllib.error.HTTPError("https://api.github.com/graphql", 401, "Bad credentials", {}, None)
        with patch("sources.github.urllib.request.urlopen", side_effect=err):
            with self.assertRaises(github.GitHubError) as ctx:
                github._graphql("{ viewer { login } }", "token")
        self.assertIn("HTTP 401", str(ctx.exception))


class CumulativeContributionTest(unittest.TestCase):
    """累计贡献的增量加算：首跑播种、次日加增量、同日不重复、窗口缩水不倒扣。"""

    def test_first_run_seeds_from_year_total(self):
        total, through, added = github._cumulative(7225, "2026-12-13", {})
        self.assertEqual((total, through, added), (7225, "2026-12-13", 7225))

    def test_next_day_adds_delta(self):
        previous = {"contributions": {"total": 7228, "total_through": "2026-12-13"}}
        total, through, added = github._cumulative(7240, "2026-12-14", previous)
        self.assertEqual((total, through, added), (7240, "2026-12-14", 12))

    def test_same_day_rerun_does_not_double_count(self):
        previous = {"contributions": {"total": 7240, "total_through": "2026-12-14"}}
        total, through, added = github._cumulative(7240, "2026-12-14", previous)
        self.assertEqual((total, through, added), (7240, "2026-12-14", 0))

    def test_window_shrink_does_not_decrease_total(self):
        previous = {"contributions": {"total": 7240, "total_through": "2026-12-13"}}
        total, through, added = github._cumulative(7200, "2026-12-14", previous)
        self.assertEqual((total, through, added), (7240, "2026-12-14", 0))

    def test_stale_snapshot_keeps_newer_through(self):
        previous = {"contributions": {"total": 7240, "total_through": "2026-12-14"}}
        total, through, added = github._cumulative(7230, "2026-12-10", previous)
        self.assertEqual((total, through, added), (7240, "2026-12-14", 0))

    def test_legacy_snapshot_without_contributions(self):
        previous = {"commits": {"total": 6999, "total_through": "2026-12-13"}}
        total, through, added = github._cumulative(7228, "2026-12-13", previous)
        self.assertEqual((total, through, added), (7228, "2026-12-13", 7228))


if __name__ == "__main__":
    unittest.main()
