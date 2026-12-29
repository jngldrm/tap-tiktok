"""Offline regression tests for API errors, calendar windows and report keys."""
import datetime as dt
import json
import unittest
from unittest.mock import Mock, patch

from singer_sdk.exceptions import FatalAPIError, RetriableAPIError
from tap_tiktok.tap import TapTikTok
from tap_tiktok.streams import refresh_start, AdsMetricsByDayStream


class Reports(unittest.TestCase):
    def setUp(self):
        self.tap = TapTikTok(config=dict(access_token="dummy", advertiser_id="42",
                                        start_date="2023-01-01T00:00:00Z"))
        self.stream = self.tap.streams["ads_basic_data_metrics_by_day"]

    def test_calendar(self):
        first = dt.date(2023, 1, 1)
        for day, expected in [(dt.date(2026, 12, 29), 7), (dt.date(2026, 12, 28), 30),
                              (dt.date(2026, 12, 1), 90)]:
            self.assertEqual(refresh_start(first, day, day, 7, True),
                             day - dt.timedelta(days=expected))
        day = dt.date(2027, 1, 1)
        self.assertEqual(refresh_start(first, day, day, 7, True), first)
        self.assertEqual(refresh_start(first, first, day, 7, False), first)

    def test_error_codes(self):
        r = Mock(status_code=200, ok=True)
        for code, error in [(40002, FatalAPIError), (40100, RetriableAPIError)]:
            r.json.return_value = {"code": code, "data": {}}
            with self.assertRaises(error):
                self.stream.validate_response(r)
        r.json.return_value = {"code": 0, "data": {"list": []}}
        self.stream.validate_response(r)
        r.status_code = 429
        with self.assertRaises(RetriableAPIError):
            self.stream.validate_response(r)

    def test_lifetime(self):
        self.assertEqual(len(self.tap.streams), 18)
        for level in ("campaigns", "ads"):
            s = self.tap.streams[level + "_attribute_metrics"]
            p = s.get_url_params(None, 2)
            self.assertEqual(p["page"], 2)
            self.assertEqual(json.loads(p["dimensions"]), s.primary_keys)
            self.assertEqual(p["query_lifetime"], "true")
            self.assertNotIn("placement", json.loads(p["metrics"]))
            self.assertIn("spend", json.loads(p["metrics"]))
            self.assertNotIn("spend", s.post_process({"dimensions": {}, "metrics": {"spend": "1"}}))

    def test_date_pagination(self):
        p = self.stream.get_url_params(None, {"start_date": "2025-01-01", "page": 2})
        self.assertEqual(p["end_date"], "2025-01-30")
        r = Mock()
        r.request.url = "https://example.org/?start_date=2025-01-01&end_date=2025-01-30"
        r.json.return_value = {"data": {"page_info": {"page": 2, "total_page": 2}}}
        self.assertEqual(self.stream.get_next_page_token(r, p), {"page": 1, "start_date": "2025-01-31"})

    def test_incomplete_chunk(self):
        stream = self.tap.streams["ads_in_app_event_metrics_by_day"]
        row = {"dimensions": {"ad_id": "1", "stat_time_day": "2026-01-01"}, "metrics": {}}
        with patch.object(AdsMetricsByDayStream, "request_records", side_effect=[[row], []]):
            with self.assertRaises(RuntimeError):
                list(stream.request_records(None))
