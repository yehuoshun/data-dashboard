import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sources import github


class CumulativeTotalTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)

    @patch("sources.github._count", return_value=6708)
    def test_initializes_from_legacy_native_total(self, count):
        total, through, added = github._cumulative_total("yehuoshun", "token", self.now, {})
        self.assertEqual((total, through, added), (6708, "github-search", 0))
        count.assert_called_once_with("/search/commits", "author:yehuoshun", "token")

    @patch("sources.github._count", side_effect=[10, 11, 12])
    def test_backfills_each_completed_day_once(self, count):
        previous = {
            "commits": {"total": 6708, "total_through": "2026-12-09"},
            "collected_at": "2026-12-09T16:00:00+00:00",
        }
        total, through, added = github._cumulative_total("yehuoshun", "token", self.now, previous)
        self.assertEqual((total, through, added), (6741, "2026-12-12", 33))
        self.assertEqual(
            [call.args[1] for call in count.call_args_list],
            [
                "author:yehuoshun author-date:2026-12-10",
                "author:yehuoshun author-date:2026-12-11",
                "author:yehuoshun author-date:2026-12-12",
            ],
        )

    @patch("sources.github._count")
    def test_same_day_rerun_does_not_add_or_advance_ledger(self, count):
        previous = {
            "commits": {"total": 6741, "total_through": "2026-12-12"},
            "collected_at": "2026-12-13T08:00:00+00:00",
        }
        result = github._cumulative_total("yehuoshun", "token", self.now, previous)
        self.assertEqual(result, (6741, "2026-12-12", 0))
        count.assert_not_called()

    @patch("sources.github._count", return_value=15)
    def test_current_partial_day_is_not_counted(self, count):
        previous = {
            "commits": {"total": 6708, "total_through": "2026-12-11"},
            "collected_at": "2026-12-12T16:00:00+00:00",
        }
        result = github._cumulative_total("yehuoshun", "token", self.now, previous)
        self.assertEqual(result, (6723, "2026-12-12", 15))
        count.assert_called_once_with(
            "/search/commits", "author:yehuoshun author-date:2026-12-12", "token"
        )

    @patch("sources.github._count", return_value=6708)
    def test_legacy_snapshot_uses_collection_date_as_baseline(self, count):
        previous = {
            "commits": {"total": 6708},
            "collected_at": "2026-12-12T16:00:00+00:00",
        }
        result = github._cumulative_total("yehuoshun", "token", self.now, previous)
        self.assertEqual(result, (6708, "2026-12-12", 0))
        count.assert_not_called()


if __name__ == "__main__":
    unittest.main()
