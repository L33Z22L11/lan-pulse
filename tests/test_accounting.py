import unittest
from collections import defaultdict

from accounting import Household, IntervalAccounting
from monitor import Store
from rd16 import parse_telemetry


class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.pending = defaultdict(lambda: [0, 0])
        self.meter = IntervalAccounting()

    def record(self, at, counters, rates=(None, None)):
        return self.meter.record(self.pending, "rd16_wan", "", at, at - 3000, counters, rates)

    def test_counters_cross_midnight_reset_and_missing_sample(self):
        self.record(3595, (200, 400))
        self.record(3605, (300, 600))
        self.record(3610, (5, 7))
        self.record(3615, (8, 9))
        self.record(3999, (9999, 9999))
        self.assertEqual(self.pending, {(0, "rd16_wan", ""): [50, 100], (1, "rd16_wan", ""): [53, 102]})

    def test_trapezoid_split_and_fractional_carry(self):
        self.record(3595, (None, 100), (0, 99))
        self.record(3605, (None, 140), (10, 99))
        self.assertEqual(self.pending[0, "rd16_wan", ""], [12, 20])
        self.assertEqual(self.pending[1, "rd16_wan", ""], [38, 20])
        self.record(3606, (None, 140), (11, 99))
        self.record(3607, (None, 140), (10, 99))
        self.assertEqual(self.pending[1, "rd16_wan", ""], [59, 20])

    def test_router_reboot_duplicate_absence_and_paired_ratio(self):
        home = Household()

        def tick(at, count, uptime, proxy):
            snap = parse_telemetry(
                {
                    "wan": {"upload": str(count), "download": "0"},
                    "dev": [{"mac": "aa:bb:cc:dd:ee:ff", "upload": count, "download": 0}],
                },
                {},
            )
            snap.update(observed_at=at, monotonic=at, uptime=uptime)
            home.record_router(self.pending, snap, proxy)
            home.record_router(self.pending, snap, proxy)

        tick(10, 100, 20, (900, 0))
        tick(20, 150, 30, (925, 0))
        tick(30, 500, 1, (940, 0))
        tick(40, 550, 11, None)
        home.record_router(self.pending, {"state": "unavailable"}, None)
        tick(50, 800, 31, (999, 0))
        self.assertEqual(self.pending[0, "rd16_wan", ""], [100, 0])
        self.assertEqual(self.pending[0, "paired_proxy", ""], [25, 0])
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        store.flush(self.pending, 50)
        period = store.history(50, {})[1]
        self.assertEqual(period["totals"]["proxy_percent"], 50)
        self.assertEqual(period["top_rd16_devices"][0]["upload_bytes"], 100)
        self.assertIsNone(period["totals"].get("iface_wifi1"))

    def test_real_router_decimal_uptime_and_counters(self):
        snapshot = parse_telemetry(
            {
                "upTime": "123456.78",
                "wan": {"upload": "9876543210", "download": "123", "upspeed": "0", "downspeed": "19"},
            },
            {},
        )
        self.assertEqual(snapshot["uptime"], 123456)
        self.assertEqual(
            snapshot["wan"], {"up": 0, "down": 19, "upload_bytes": 9876543210, "download_bytes": 123}
        )

    def test_interface_disappearance_and_zero_observation(self):
        home = Household()
        for at, totals in [
            (1, {"lan1": (10, 10)}),
            (6, {"lan1": (10, 10)}),
            (11, {}),
            (16, {"lan1": (1050, 1100)}),
            (21, {"lan1": (1060, 1120)}),
        ]:
            home.record_interfaces(self.pending, totals, at, at)
        self.assertEqual(self.pending, {(0, "iface_lan1", ""): [10, 20]})
