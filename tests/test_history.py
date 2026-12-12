from datetime import datetime
from unittest.mock import patch

import rd16
from inventory import NAME_ORDER, Inventory
from monitor import Sampler, Settings
from tests.support import InventoryCase
from traffic import ZONE, calendar_range, report


class HistoryTests(InventoryCase):
    def setUp(self):
        super().setUp()
        self.epoch = int(datetime(2024, 3, 1, 12, tzinfo=ZONE).timestamp())
        self.mac = "00:11:32:00:11:23"

    def test_calendar_edges(self):
        expected = {
            "today": ("03-01", "03-01"),
            "yesterday": ("02-29", "02-29"),
            "this_week": ("02-26", "03-01"),
            "last_week": ("02-19", "02-25"),
            "this_month": ("03-01", "03-01"),
            "last_month": ("02-01", "02-29"),
            "7d": ("02-24", "03-01"),
            "30d": ("02-01", "03-01"),
        }
        for key, dates in expected.items():
            self.assertEqual(
                tuple(d.strftime("%m-%d") for d in calendar_range({"preset": key}, self.epoch)), dates
            )
        for start, end in [
            ("2024-02-30", "2024-03-01"),
            ("2024-03-01", "2024-02-28"),
            ("2024-01-01", "2024-03-02"),
            ("2022-01-01", "2024-03-01"),
        ]:
            with self.assertRaises(ValueError):
                calendar_range(dict(preset="custom", start=start, end=end), self.epoch)

    def test_hour_day_directions_identity_and_retention(self):
        h, ip = self.epoch // 3600, "192.168.2.10"
        with self.inv.db:
            self.inv._bind(ip, self.mac, self.epoch - 86400)
        self.store.flush(
            {
                (h - 24, "rd16_wan", ""): [3, 9],
                (h, "rd16_wan", ""): [11, 17],
                (h, "iface_wifi1", ""): [5, 7],
                (h, "total", ""): [3, 2],
                (h, "rd16_device", self.mac): [7, 9],
                (h, "device", ip): [5, 3],
                (h - 24, "device", ip): [1, 4],
                (h - 100 * 24, "total", ""): [2, 2],
            },
            self.epoch,
        )
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM traffic").fetchone()[0], 8)
        data = report(self.inv, {"preset": "7d"}, self.epoch, ["wifi1", "lan1"])
        self.assertEqual((data["granularity"], len(data["buckets"])), ("day", 7))
        self.assertEqual(data["totals"]["rd16_wan"], dict(upload_bytes=14, download_bytes=26, total_bytes=40))
        self.assertIsNone(data["totals"]["iface_lan1"])
        self.assertEqual(data["rankings"]["devices"][0]["total_bytes"], 21)
        for scope, expected in [("rd16_devices", 16), ("proxy_devices", 13)]:
            self.assertEqual(data["rankings"][scope][0]["total_bytes"], expected)
        selected = report(
            self.inv,
            dict(preset="custom", start="2024-02-29", end="2024-03-01", device_id=self.mac),
            self.epoch,
            [],
        )
        for scope, total in [("devices", 21), ("rd16_devices", 16), ("proxy_devices", 13)]:
            scoped = report(
                self.inv, dict(preset="7d", device_id=self.mac, device_scope=scope), self.epoch, []
            )
            self.assertEqual(scoped["totals"]["device"]["total_bytes"], total)
        self.assertEqual(selected["granularity"], "day")
        self.assertEqual(
            sum(b["sources"].get("device", {}).get("upload_bytes", 0) for b in selected["buckets"]), 8
        )

    def test_priority_and_events_survive_reopen(self):
        at = self.epoch
        ip = "192.168.2.10"
        self.inv.discovery = [dict(mac=self.mac, ip=ip, name="Speaker", source="Bonjour")]

        def observe(ip, name, t):
            self.inv.refresh(
                dict(state="ok", sampled_at=t, devices=[dict(mac=self.mac, ip=ip, name=name)]), [], t
            )

        observe(ip, "unknown", at)
        self.assertEqual(self.inv.display_name(self.mac), "Speaker")
        observe(ip, "Router label", at + 1)
        self.inv.update(self.mac, {"custom_name": ip})
        self.assertEqual(self.inv.display_name(self.mac), ip)
        self.inv.update(self.mac, {"custom_name": ""})
        self.assertEqual(self.inv.display_name(self.mac), "Speaker")
        order = ["router", *(k for k in NAME_ORDER if k != "router")]
        settings = Settings(self.path)
        settings.update({"name_priority": order})
        self.inv.priority = Settings(self.path).priority
        self.assertEqual(self.inv.display_name(self.mac), "Router label")
        with self.assertRaises(ValueError):
            settings.update({"name_priority": order[:-1], "sample_interval_seconds": 1})
        self.assertEqual(settings.interval, 5)
        self.inv.discovery = []
        observe("192.168.2.11", "Router label", at + 2)
        self.inv.refresh({}, [], at + 90)
        self.inv.refresh({}, [], at + 91)
        observe("192.168.2.11", "Router label", at + 92)
        other = Inventory(self.path)
        self.addCleanup(other.close)
        events = other.events({"device_id": self.mac})["events"]
        self.assertEqual(
            [r["kind"] for r in reversed(events)], ["first_seen", "online", "ip_changed", "offline", "online"]
        )
        self.assertEqual(other.events({"kind": "ip_changed"})["events"][0]["old_ip"], ip)

    def test_idle_sample_and_expiry_boundary(self):
        h = self.epoch // 3600
        sampler = Sampler()
        doc = dict(uploadTotal=90, downloadTotal=130, connections=[])
        sampler.record(doc, self.epoch)
        sampler.record(doc, self.epoch + 5)
        sampler.pending[h - 180 * 24, "total", ""] = [1, 2]
        sampler.pending[h - 180 * 24 + 1, "total", ""] = [3, 4]
        self.store.flush(sampler.pending, self.epoch)
        self.assertEqual(
            self.store.db.execute("SELECT hour,up,down FROM traffic ORDER BY hour").fetchall(),
            [(h - 180 * 24 + 1, 3, 4), (h, 0, 0)],
        )
        data = report(self.inv, {"preset": "today"}, self.epoch, [])
        self.assertEqual(data["totals"]["total"]["total_bytes"], 0)
        self.assertIsNone(data["totals"]["rd16_wan"])

    def test_promotion_keeps_events_and_peer_names(self):
        ip = "192.168.2.3"
        self.inv.refresh({}, [dict(ip=ip, name="desk")], self.epoch)
        self.inv.update("ip:" + ip, dict(custom_name="书房"))
        self.inv.refresh(
            dict(state="ok", sampled_at=self.epoch + 1, devices=[dict(ip=ip, mac=self.mac)]),
            [],
            self.epoch + 1,
        )
        events = self.inv.events({"device_id": self.mac})["events"]
        self.assertEqual(sorted(r["kind"] for r in events), ["first_seen", "online"])
        self.assertEqual(self.inv.events({"device_id": "ip:" + ip})["events"], [])
        peer = self.inv.decorate([dict(ips=[ip], name="old")], "name")[0]
        self.assertEqual(peer["name"], "书房")

    def test_router_override_gateway_and_invalid_host(self):
        path = self.path.with_name("rd16.env")
        path.write_text("RD16_HOST=192.168.2.1\n")
        path.chmod(0o600)
        with (
            patch.dict("topology.current", gateway="10.0.0.1"),
            patch("rd16.read_router", return_value={}) as read,
        ):
            router = rd16.Router(path)
            router.poll()
            self.assertEqual(read.call_args.args[0], "192.168.2.1")
            path.write_text("")
            router.poll()
            self.assertEqual(read.call_args.args[0], "10.0.0.1")
        path.write_text("RD16_HOST=bad/path\nRD16_PASSWORD=fixture\n")
        self.assertEqual(rd16.read_config(path), ("config_error", "", None))

    def test_concrete_name_choice_and_promotion(self):
        ip = "192.168.2.17"
        key = "ip:" + ip
        self.inv.refresh({}, [dict(ip=ip, name="Studio")], self.epoch)
        with self.inv.db:
            for src, name in [("NetBIOS", "STUDIO"), ("NetBIOS", "STUDIO-2"), ("Bonjour", "STUDIO-2")]:
                self.inv._label(key, src, name)
            self.inv._label(key, "型号", "Studio Pro")
        model = self.inv.update(key, dict(name_choice=dict(source="型号", value="Studio Pro")))
        self.assertEqual(model["name"], "Studio Pro")
        choice = dict(source="NetBIOS", value="STUDIO-2")
        result = self.inv.update(key, dict(name_choice=choice))
        self.assertIn(choice, result["name_options"])
        self.assertEqual((result["name"], result["name_source"]), ("STUDIO-2", "NetBIOS"))
        with self.assertRaises(ValueError):
            self.inv.update(key, dict(name_choice=dict(source="PTR", value="invented"), note="invalid"))
        self.assertEqual(self.inv.meta[key]["note"], "")
        self.inv.refresh(
            dict(state="ok", sampled_at=self.epoch + 1, devices=[dict(ip=ip, mac=self.mac)]),
            [],
            self.epoch + 1,
        )
        other = Inventory(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other._device(self.mac)["name_choice"], choice)
        self.assertEqual(other.update(self.mac, dict(name_choice=None))["name_source"], "Bonjour")

    def test_peer_only_asset_is_editable_and_counted_separately(self):
        peer = dict(name="Desk", ips=["100.64.0.8", "fd00::8"], os="windows", online=True)
        self.inv.sync_peers(dict(state="ok", sampled_at=self.epoch, peers=[peer]))
        self.assertFalse(self.inv.payload()["devices"])
        (item,) = self.inv.payload()["remote_devices"]
        self.assertEqual({a["ip"] for a in item["addresses"]}, set(peer["ips"]))
        self.assertTrue(item["online"])
        self.inv.update(item["device_id"], dict(custom_name="New desk"))
        self.assertEqual(self.inv.decorate([peer], "name")[0]["name"], "New desk")

    def test_rankings_scoped_to_selected_day_and_hour(self):
        h = self.epoch // 3600
        self.store.flush(
            {
                (h - 24, "domain", "a.local"): [400, 2],
                (h - 24, "rd16_device", self.mac): [35, 15],
                (h, "domain", "b.local"): [80, 5],
                (h, "rd16_device", self.mac): [1, 2],
            },
            self.epoch,
        )

        def scoped(preset, key):
            return report(self.inv, dict(preset=preset, bucket=key), self.epoch, [])

        day = scoped("7d", "2024-02-29")
        self.assertEqual(day["rankings"]["domains"][0]["id"], "a.local")
        self.assertEqual(day["rankings"]["devices"][0]["total_bytes"], 50)
        hour = datetime.fromtimestamp(h * 3600, ZONE).isoformat(timespec="minutes")
        self.assertEqual(scoped("today", hour)["rankings"]["domains"][0]["total_bytes"], 85)
        self.assertFalse(scoped("7d", "2024-02-28")["rankings"]["devices"])
        with self.assertRaises(ValueError):
            scoped("today", "2024-02-29")
