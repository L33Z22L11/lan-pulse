import sqlite3
import threading
from datetime import datetime
from unittest.mock import MagicMock, patch

from inventory import (
    ZONE,
    Inventory,
    defaults,
    leases,
    neighbors,
    normalize_mac,
    scan_networks,
    validate_changes,
    vendor_for,
)
from tests.support import InventoryCase, use_catalog

MAC = "b8:27:eb:01:02:03"
OTHER = "00:11:32:00:11:22"
IP = "10.48.1.15"
EPOCH = int(datetime(2026, 11, 28, 14, 20, tzinfo=ZONE).timestamp())


class InventoryTest(InventoryCase):
    def setUp(self):
        topology_patch = patch(
            "topology.current",
            {
                "gateway": "10.48.1.1",
                "interfaces": [
                    {"name": dev, "lan": True, "addresses": [{"ip": ip, "network": network}]}
                    for dev, ip, network in [
                        ("lan1", "10.48.1.3", "10.48.1.0/24"),
                        ("wifi1", "10.48.2.1", "10.48.2.0/24"),
                    ]
                ],
            },
        )
        self.enterContext(topology_patch)
        super().setUp()
        self.use_registry()

    def refresh(self, epoch=EPOCH, router=(), live=(), hints=()):
        self.inv.hints = hints
        self.inv.refresh({"state": "ok", "sampled_at": epoch, "devices": list(router)}, list(live), epoch)
        return self.inv.payload()["devices"]

    def test_edit_tags_on_existing_device_and_promote_to_mac(self):
        (device,) = self.refresh(live=[{"ip": IP, "name": "laptop"}])
        key = device["device_id"]
        self.inv.update(key, {"category": "主力电脑"})
        self.assertEqual(self.inv._device(key)["tags"], ["主力电脑"])
        self.assertEqual(self.inv.update(key, {"tags": [" 工作 ", "移动", "工作"]})["tags"], ["工作", "移动"])
        for bad in ("工作", [""], [1], ["a" * 33], list(map(str, range(13)))):
            with self.assertRaises(ValueError):
                self.inv.update(key, {"tags": bad, "note": "invalid"})
        self.assertEqual(self.inv._device(key)["note"], "")
        (promoted,) = self.refresh(router=[{"mac": MAC, "ip": IP, "name": "laptop"}])
        self.assertEqual(promoted["tags"], ["工作", "移动"])
        updated = self.inv.update(MAC, {"tags": []})
        self.assertEqual(updated["tags"], [])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT device_id, tags FROM device_tags").fetchall(), [(MAC, "[]")])
        reopened = Inventory(self.path)
        try:
            self.assertEqual(reopened._device(MAC)["tags"], [])
            self.assertEqual(reopened.update(MAC, {"tags": None})["tags"], ["主力电脑"])
        finally:
            reopened.close()

    def test_platform_is_independent_of_display_preferences_and_preserves_user_icon(self):
        use_catalog(self)
        self.refresh(router=[{"mac": MAC, "ip": IP, "name": "Redmi-K80-Pro"}])
        device = self.inv.update(
            MAC, {"icon": "smartphone", "custom_name": "Office MacBook", "tags": ["iOS"]}
        )
        self.assertEqual((device["platform"], device["mobile_brand"]), ("Android", "Redmi"))
        self.assertEqual(device["name"], "Office MacBook")
        self.inv.update(MAC, {"icon": "printer"})
        self.assertEqual(self.inv._device(MAC)["icon"], "printer")

    def test_peer_platform_hint_never_merges_devices_or_accepts_ambiguous_names(self):
        self.refresh(router=[{"mac": MAC, "ip": IP, "name": "Studio-Laptop"}])
        self.inv._label(MAC, "NetBIOS", "STUDIO-LAPTOP")
        peer = {"name": "studio-laptop", "ips": ["100.78.9.9"], "online": True, "os": "windows"}
        snapshot = {"state": "ok", "sampled_at": EPOCH, "peers": [peer]}
        self.inv.sync_peers(snapshot)
        lan = self.inv._device(MAC)
        self.assertEqual(lan["platform"], "Windows")
        self.assertTrue(self.inv.payload()["remote_devices"][0]["online"])
        self.assertNotIn(peer["ips"][0], [a["ip"] for a in lan["addresses"]])
        other = {**peer, "ips": ["100.78.9.10"], "os": "darwin"}
        self.inv.sync_peers({**snapshot, "peers": [peer, other]})
        self.assertIsNone(self.inv._device(MAC)["platform"])
        self.assertEqual(self.inv._device("ip:100.78.9.10")["platform"], "macOS")
        self.inv.sync_peers({"state": "unavailable"})
        self.assertIsNone(self.inv._device(MAC)["platform"])

    def test_normalization_oui_and_randomized(self):
        self.assertEqual(normalize_mac("B8-27-EB-01-02-03"), MAC)
        for mac, expected in (
            ("00:11:22:33:44:55", "Example S"),
            ("00:11:22:30:00:00", "Example M"),
            ("00:11:22:00:00:00", "Example L"),
        ):
            self.assertEqual(vendor_for(mac), expected)
        for raw in ["ba:27:eb:01:02:03", "ff:ff:ff:ff:ff:ff", "00:00:00:00:00:00", IP, None]:
            self.assertIsNone(vendor_for(raw))
        self.assertIsNone(normalize_mac("01:12:34:56:78:90"))

    def test_merge_promote_and_persist_alias(self):
        live = [{"ip": IP, "connections": 5, "up": 15, "down": 24, "name": "pi"}]
        (before,) = self.refresh(live=live)
        self.assertEqual(before["device_id"], "ip:" + IP)
        self.inv.update(
            before["device_id"],
            {"custom_name": "客厅服务器", "icon": "server", "note": "电源在电视柜，勿拔。"},
        )
        router = [{"mac": MAC.upper(), "ip": IP, "name": "raspberrypi", "up": 100, "down": None}]
        (after,) = self.refresh(
            EPOCH + 5, router=router, live=live, hints=[{"ip": IP, "mac": MAC, "name": "dns-name"}]
        )
        self.assertEqual(
            (after["name"], after["original_name"], after["icon"]), ("客厅服务器", "raspberrypi", "server")
        )
        self.assertEqual(
            (after["online"], after["connections"], after["up"], after["down"]), (True, 5, 100, 24)
        )
        self.assertEqual(
            (after["first_seen"], after["last_seen"], after["subnet"]), (EPOCH, EPOCH + 5, "10.48.1.0/24")
        )
        with self.assertRaises(KeyError):
            self.inv.update(before["device_id"], {"icon": "tv"})
        persisted = Inventory(self.path)
        try:
            (saved,) = persisted.payload()["devices"]
            self.assertEqual(saved["note"], "电源在电视柜，勿拔。")
            self.assertEqual(saved["name"], after["name"])
            for record, field in [
                ({"ip": IP, "device": "old"}, "device"),
                ({"mac": MAC, "name": "old"}, "name"),
            ]:
                (result,) = persisted.decorate([record], field)
                self.assertEqual(
                    (result[field], result["device_id"], result["icon"]), ("客厅服务器", MAC, "server")
                )
                self.assertEqual(record[field], "old")
        finally:
            persisted.close()

    def test_calendar_totals_overlap_and_archive(self):
        hour = EPOCH // 3600
        self.inv.db.executemany(
            "INSERT INTO traffic VALUES (?,?,?,?,?)",
            [
                (hour - 24 * 32, "device", IP, 1000, 1000),
                (hour - 24 * 20, "device", IP, 30, 30),
                (hour - 24 * 6, "device", IP, 15, 5),
                (hour, "device", IP, 4, 6),
                (hour, "rd16_device", MAC.upper(), 35, 45),
                (hour - 100, "rd16_device", OTHER, 15, 0),
            ],
        )
        active, archived = self.refresh(router=[{"mac": MAC, "ip": IP}])
        self.assertEqual((active["today_bytes"], active["week_bytes"], active["month_bytes"]), (80, 100, 160))
        self.assertEqual(active["first_seen"], (hour - 24 * 20) * 3600)
        self.assertEqual(
            (archived["device_id"], archived["online"], archived["week_bytes"]), (OTHER, False, 15)
        )

    def test_dual_stack_requires_mac_evidence_and_prefers_ipv4(self):
        ipv6 = "fd12:ab::15"
        other_v6 = "fd12:ab::19"
        live = [
            {"ip": IP, "up": 3, "connections": 2},
            {"ip": ipv6, "up": 7, "connections": 4},
            {"ip": other_v6, "up": 1, "connections": 1},
        ]
        self.refresh(live=live)
        self.inv.update("ip:" + ipv6, {"note": "IPv6 临时地址标注"})
        hour = EPOCH // 3600
        self.inv.db.executemany(
            "INSERT INTO traffic VALUES (?,?,?,?,?)",
            [(hour, "device", ipv6, 15, 5), (hour, "device", IP, 12, 3)],
        )
        kernel = [
            {"dst": ipv6, "dev": "lan1", "lladdr": MAC, "state": ["STALE"]},
            {"dst": IP, "dev": "lan1", "lladdr": MAC, "state": ["REACHABLE"]},
            {"dst": other_v6, "dev": "other", "lladdr": MAC, "state": ["REACHABLE"]},
            {"dst": "fe80::2", "dev": "lan1", "lladdr": MAC, "state": ["REACHABLE"]},
            {"dst": "2606:4700::2", "dev": "lan1", "lladdr": MAC, "state": ["REACHABLE"]},
        ]
        with patch("inventory.ip_json", return_value=kernel) as command:
            hints = neighbors()
            self.assertEqual(
                [c.args[0] for c in command.call_args_list], [[f, "neigh", "show"] for f in ("-4", "-6")]
            )
        self.assertEqual(len(hints), 4)
        items = self.refresh(EPOCH + 5, live=live, hints=hints)
        by_id = {r["device_id"]: r for r in items}
        self.assertEqual(set(by_id), {MAC, "ip:" + other_v6})
        row = by_id[MAC]
        self.assertEqual((row["ip"], row["up"], row["connections"], row["today_bytes"]), (IP, 10, 6, 35))
        self.assertEqual({a["kind"] for a in row["addresses"]}, {"IPv4", "ULA", "GUA", "链路本地"})
        self.assertEqual(row["note"], "IPv6 临时地址标注")
        self.assertEqual(self.inv.decorate([{"ip": ipv6}])[0]["device_id"], MAC)
        items = self.refresh(
            EPOCH + 10, live=[{"ip": ipv6}], hints=[next(r for r in hints if r["ip"] == ipv6)]
        )
        self.assertEqual(next(r for r in items if r["device_id"] == MAC)["subnet"], "10.48.1.0/24")

    def test_auto_icon_upgrades_only_unedited_assets(self):
        for name, icon in [
            ("WIN-37", "monitor"),
            ("DESKTOP-a", "monitor"),
            ("Mac", "monitor"),
            ("MacBook-Air", "laptop"),
            ("Alice-iPhone", "smartphone"),
        ]:
            with self.subTest(name=name):
                self.assertEqual(defaults(name)[0], icon)
        (rec,) = self.refresh(router=[{"mac": MAC, "ip": IP}])
        self.assertEqual(rec["icon"], "server")
        (rec,) = self.refresh(router=[{"mac": MAC, "ip": IP, "name": "MacBook-Air"}])
        self.assertEqual(rec["icon"], "laptop")
        self.assertTrue(self.inv.update(MAC, {"note": "Home office"})["auto_icon"])
        self.inv.update(MAC, {"icon": "box", "category": "其他"})
        (rec,) = self.refresh(router=[{"mac": MAC, "ip": IP, "name": "WIN-37"}])
        self.assertEqual((rec["icon"], rec["category"]), ("box", "其他"))
        self.assertFalse(rec["auto_icon"])
        self.inv.update(MAC, {"icon": "auto"})
        reopened = Inventory(self.path)
        self.addCleanup(reopened.close)
        restored = reopened._device(MAC)
        self.assertTrue(restored["auto_icon"])
        self.assertNotEqual(restored["icon"], "box")

    def test_dhcp_change_never_inherits_other_mac_alias(self):
        self.refresh(router=[{"mac": MAC, "ip": IP}])
        self.inv.update(MAC, {"custom_name": "前一台"})
        hour = EPOCH // 3600
        self.inv.db.executemany(
            "INSERT INTO traffic VALUES (?,?,?,?,?)",
            [(hour, "device", IP, 1, 1), (hour + 2, "device", IP, 3, 3), (hour + 3, "device", IP, 5, 5)],
        )
        self.refresh(
            EPOCH + 7200,
            router=[{"mac": OTHER, "ip": IP}],
            hints=[{"mac": MAC, "ip": IP, "seen": EPOCH + 7199}],
        )
        rows = self.refresh(EPOCH + 10800, router=[{"mac": OTHER, "ip": IP}])
        by_id = {r["device_id"]: r for r in rows}
        self.assertEqual((by_id[MAC]["today_bytes"], by_id[MAC]["online"]), (2, False))
        self.assertEqual((by_id[OTHER]["today_bytes"], by_id[OTHER]["custom_name"]), (10, ""))
        # The old IP-only bucket is the honest owner of the ambiguous changeover hour.
        self.assertEqual(by_id["ip:" + IP]["today_bytes"], 6)

    def test_update_whitelist_and_validation(self):
        for invalid in [
            None,
            {},
            [],
            {"last_ip": IP},
            {"note": "a" * 257},
            {"note": None},
            {"category": "错"},
            {"icon": "file"},
            {"note": "https://unit.invalid"},
            {"custom_name": "Bearer sensitive"},
            {"custom_name": "换行\n字符"},
            {"note": "密码：测试"},
            {"note": "stok=unit"},
        ]:
            with self.subTest(invalid=type(invalid)), self.assertRaises(ValueError):
                validate_changes(invalid)
        self.assertEqual(
            validate_changes({"custom_name": "", "note": "  客厅（一楼）  ", "category": "网络路由"}),
            {"custom_name": "", "note": "客厅（一楼）", "category": "网络路由"},
        )

    def test_lease_not_online_and_stale_router_snapshot(self):
        path = self.root / "leases"
        path.write_text(f"0 {MAC.upper()} {IP} living-room id\n1 {OTHER} 10.48.2.20 expired id\n")
        hints = leases(path, epoch=EPOCH)
        self.assertEqual(len(hints), 1)
        self.inv.hints = hints
        self.inv.refresh(
            {"state": "ok", "sampled_at": EPOCH - 90, "devices": [{"ip": IP, "mac": MAC}]}, [], EPOCH
        )
        (item,) = self.inv.payload()["devices"]
        self.assertFalse(item["online"])
        self.assertEqual(item["original_name"], "living-room")
        self.assertIsNone(item["last_seen"])

    def test_neighbor_scope_and_scan_result_lifetime(self):
        raw = [
            {"dst": IP, "dev": "lan1", "lladdr": MAC, "state": ["REACHABLE"]},
            {"dst": "10.48.2.1", "dev": "lan1", "lladdr": OTHER, "state": ["REACHABLE"]},
            {"dst": "10.48.1.19", "dev": "lan1", "lladdr": OTHER, "state": ["FAILED"]},
        ]
        with patch("inventory.ip_json", return_value=raw):
            found = neighbors()
        self.assertEqual(found, [{"ip": IP, "mac": MAC, "subnet": "10.48.1.0/24", "online": True}])
        with patch("inventory.leases", return_value=[]), patch("inventory.neighbors", return_value=[]):
            self.inv._read_hints(found, EPOCH, True)
            hints = self.inv._read_hints([], EPOCH + 55, False)
            (rec,) = self.refresh(EPOCH + 55, hints=hints)
            self.assertTrue(rec["online"])
            self.assertEqual(rec["last_seen"], EPOCH)
            empty = self.inv._read_hints([], EPOCH + 300, True)
            (rec,) = self.refresh(EPOCH + 300, hints=empty)
            self.assertFalse(rec["online"])

    def test_offline_router_records_never_claim_recycled_ip(self):
        dormant = {"mac": MAC, "ip": IP, "name": "old-tablet"}
        self.inv.refresh(
            {"state": "ok", "sampled_at": EPOCH, "offline_devices": [dormant]},
            [{"ip": IP, "connections": 1}],
            EPOCH,
        )
        items = {r["device_id"]: r for r in self.inv.payload()["devices"]}
        self.assertFalse(items[MAC]["online"])
        self.assertIsNone(items[MAC]["last_seen"])
        self.assertTrue(items["ip:" + IP]["online"])
        fresh_ip = "10.48.2.9"
        self.refresh(EPOCH + 5, router=[{"mac": MAC, "ip": fresh_ip}])
        self.inv.refresh(
            {"state": "ok", "sampled_at": EPOCH + 10, "offline_devices": [dormant]}, [], EPOCH + 10
        )
        items = {r["device_id"]: r for r in self.inv.payload()["devices"]}
        self.assertEqual(items[MAC]["ip"], fresh_ip)

    def test_scan_limit_concurrent_and_boundary(self):
        with patch("inventory.time.monotonic", return_value=100):
            results = []
            threads = [threading.Thread(target=lambda: results.append(self.inv.queue())) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(results.count(None), 1)
            self.assertEqual(results.count(30), 7)
            self.assertEqual(self.inv.payload()["scan"]["state"], "queued")
        with patch("inventory.time.monotonic", return_value=129.2):
            self.assertEqual(self.inv.queue(), 1)
        with patch("inventory.time.monotonic", return_value=130):
            self.assertIsNone(self.inv.queue())

    def test_scan_only_configured_onlink_subnets_without_privileges(self):
        addresses = [
            {"ifname": "lan1", "addr_info": [{"local": "10.48.1.3", "prefixlen": 24}]},
            {"ifname": "wifi1", "addr_info": [{"local": "10.48.2.1", "prefixlen": 24}]},
            {"ifname": "other", "addr_info": [{"local": "10.0.0.1", "prefixlen": 24}]},
        ]
        event = MagicMock()
        event.is_set.return_value = event.wait.return_value = False
        with (
            patch("inventory.ip_json", return_value=addresses),
            patch("inventory.shutil.which", return_value=None),
            patch("inventory.socket.socket") as socket,
        ):
            _, available = scan_networks(event)
        self.assertTrue(available)
        udp = socket.return_value.__enter__.return_value
        destinations = [args[0][1] for args in udp.sendto.call_args_list]
        self.assertEqual(len(destinations), 506)
        self.assertTrue(
            all(port == 9 and ip.startswith(("10.48.1.", "10.48.2.")) for ip, port in destinations)
        )
