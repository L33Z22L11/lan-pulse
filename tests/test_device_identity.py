"""Regression checks for name evidence, vendor provenance and peer presence."""

import json
import unittest
from unittest.mock import patch

import catalog
from device_catalog import defaults, identify, product_title, vendor_brand
from device_names import NAME_ORDER, candidates, preferred, priority_order
from inventory import Inventory
from monitor import Settings
from tests.support import InventoryCase, use_catalog
from tools.build_catalog import build, current


class Names(unittest.TestCase):
    @staticmethod
    def select(labels, apple=False):
        fields = {k: ("IP", None) for k in ("custom_name", "oui", "ip", "mac")}
        return preferred(list(candidates(labels, NAME_ORDER, fields)), apple)

    def test_instance_is_not_a_device_name_regardless_of_spelling(self):
        for name in ("Conference Display", "Service-423", "短名称", "q9"):
            with self.subTest(instance=name):
                labels = {"DNS-SD": {name}, "型号": {"Panel 2"}}
                self.assertEqual(self.select(labels), ("型号", "Panel 2"))
                labels["Bonjour"] = {name}
                self.assertEqual(self.select(labels), ("型号", "Panel 2"))
                labels[".local"] = {name.replace(" ", "-") + ".local"}
                self.assertEqual(self.select(labels), ("Bonjour", name))

    def test_independent_observations_and_case(self):
        labels = {
            "Bonjour": {"Other-service"},
            ".local": {"Other.local"},
            "DHCP": {"maple-pad-5-pro"},
            "连接": {"maple-pad-5-pro"},
            "PTR": {"Maple-Pad-5-Pro.lan."},
        }
        self.assertEqual(self.select(labels), ("DHCP", "Maple Pad 5 Pro"))
        self.assertEqual(self.select(labels, apple=True), ("Bonjour", "Other-service"))
        del labels["PTR"]
        self.assertEqual(self.select(labels), ("Bonjour", "Other-service"))

    def test_catalog_uses_only_supported_unambiguous_identifiers(self):
        use_catalog(self)
        for source, text in (
            ("Tailscale", "Pad-5-Pro"),
            ("服务", "Mac14,12"),
            ("备注名", "Pixel 9"),
            ("型号", "Sample 3"),
            ("型号", "Mac1,412"),
            ("DNS-SD", "XM222"),
        ):
            with self.subTest(source=source, value=text):
                self.assertIsNone(catalog.product_for({source: {text}}))
        labels = {"型号": {"Mac14,12"}, "DHCP": {"pixel-9"}}
        self.assertEqual(product_title(("型号", "Mac14,12"), labels), ("型号", "Mac mini"))
        self.assertEqual(identify(None, labels, "box").product_source, "apple")
        self.assertIsNone(identify(None, {"DHCP": {"Pixel-9"}}, "box", "windows").product_name)
        self.assertEqual(catalog.product_for({"DHCP": {"Xiaomi_Pad_5_Pro"}}).brand, "Xiaomi")
        self.assertIsNone(catalog.registered_brand("Xiaomi Intel"))

    def test_catalog_bad_digest_preserves_previous_index(self):
        root, sources = use_catalog(self)
        self.assertTrue(current(catalog.DATABASE, sources))
        original = catalog.DATABASE.read_bytes()
        sources["apple"]["sha256"] = "0" * 64
        self.assertFalse(current(catalog.DATABASE, sources))
        with self.assertRaises(ValueError):
            build(catalog.DATABASE, sources, root)
        self.assertEqual(catalog.DATABASE.read_bytes(), original)

    def test_host_or_friendly_name_is_not_rejected_by_a_string_filter(self):
        self.assertEqual(self.select({"Bonjour": {"lab-c7e0812a"}}), ("Bonjour", "lab-c7e0812a"))
        self.assertEqual(self.select({"DHCP": {"Android"}}), ("DHCP", "Android"))
        self.assertIsNone(self.select({"PTR": {"localhost.", "127.0.0.1", "a2:11:32:00:11:23"}}))

    def test_identification_preserves_vendor_scope(self):
        use_catalog(self)
        network = identify("Beijing Xiaomi Mobile Software Co., Ltd", {}, "router")
        self.assertEqual((network.brand, network.brand_source), ("Xiaomi", "oui"))
        self.assertIsNone(network.mobile_brand)
        notebook = identify("Intel Corporate", {}, "laptop", "windows")
        self.assertEqual(
            (notebook.platform, notebook.brand, notebook.brand_source), ("Windows", "Intel", "oui")
        )
        apple = identify(None, {"型号": {"MacBookPro18,1"}}, "laptop")
        self.assertEqual((apple.platform, apple.brand), ("macOS", "Apple"))
        self.assertIsNone(identify(None, {}, "smartphone", "android").brand)
        self.assertEqual(vendor_brand("Sample Vendor Inc."), "Sample Vendor Inc.")
        self.assertEqual(identify("Apple, Inc.", {}, "box").brand, "Apple")
        self.assertEqual(defaults("Redmi Pad 4")[0], "tablet")
        self.assertEqual(defaults("ThinkPad")[0], "laptop")

    def test_legacy_settings_order(self):
        legacy = ["router", *(v for v in NAME_ORDER if v not in ("router", "model"))]
        self.assertEqual([k for k in priority_order(legacy) if k != "model"], legacy)
        for invalid in (legacy + ["ptr"], legacy[:-2], ["custom_name", []], {"mac": 1}):
            with self.assertRaises(ValueError):
                priority_order(invalid)


class IdentityHistory(InventoryCase):
    at = 1781558000
    ip = "10.0.1.25"
    mac = "02:16:20:01:12:34"

    def test_restore_legacy_settings(self):
        Settings(self.path)
        old = [k for k in NAME_ORDER if k != "model"]
        with self.inv.db:
            self.inv.db.execute(
                "UPDATE app_settings SET value=? WHERE key='name_priority'", (json.dumps(old),)
            )
        self.assertEqual(Settings(self.path).priority, NAME_ORDER)
        Settings(self.path).update({"name_priority": old})
        self.assertEqual(Settings(self.path).payload()["name_priority"], list(NAME_ORDER))

    def test_custom_name_still_wins_and_original_labels_remain(self):
        self.inv.hints = [dict(mac=self.mac, ip=self.ip, source="DHCP", name="Office")]
        self.inv.discovery = [
            dict(mac=self.mac, ip=self.ip, source=src, name=name)
            for src, name in [("Bonjour", "Accessory"), ("PTR", "office.lan"), ("DNS-SD", "Accessory")]
        ]
        self.inv.refresh({}, [], self.at)
        dev = self.inv._device(self.mac)
        self.assertEqual(dev["name"], "Office")
        self.assertEqual(dev["names"]["DNS-SD"], ["Accessory"])
        self.assertEqual(self.inv.update(self.mac, {"custom_name": "Desk"})["name"], "Desk")
        self.assertEqual(self.inv.update(self.mac, {"custom_name": ""})["name"], "Office")
        self.assertIsNone(dev["vendor"])
        self.assertIsNone(dev["brand"])

    def test_oui_fallback_and_raw_registry_owner(self):
        self.use_registry()
        mac = "b8:27:eb:01:02:03"
        self.inv.hints = [dict(mac=mac, ip=self.ip)]
        self.inv.refresh({}, [], self.at)
        item = self.inv._device(mac)
        self.assertEqual(item["vendor"], "Raspberry Pi Foundation")
        self.assertEqual((item["brand_source"], item["brand"]), ("oui", item["vendor"]))
        self.assertEqual(item["name"], "Raspberry Pi Foundation · 25")
        self.assertEqual(item["names"]["OUI"], ["Raspberry Pi Foundation"])

    def test_existing_tunnel_flow_without_current_traffic_follows_peer(self):
        # The same IP can arrive first via history or via Tailscale.
        ip = "100.64.9.12"
        key = "ip:" + ip
        peer = dict(name="Host", ips=[ip], online=True, os="windows", mode="direct")
        with patch("topology.tail_addresses", {ip}):
            self.inv.refresh({}, [dict(ip=ip, name="Host")], self.at)
            self.inv.refresh({}, [], self.at + 100)
            self.assertFalse(self.inv._device(key)["online"])
            self.inv.sync_peers(dict(state="ok", sampled_at=self.at + 110, peers=[peer]))
            self.inv.refresh({}, [], self.at + 190)
            device = self.inv._device(key)
            self.assertTrue(device["online"])
            self.assertEqual(device["last_seen"], self.at + 110)
            self.assertEqual(device["subnet"], "Tailscale")
            self.assertEqual(self.inv.decorate([peer], "name")[0]["device_id"], key)
            self.inv.sync_peers(
                dict(state="ok", sampled_at=self.at + 200, peers=[dict(peer, online=False, mode="offline")])
            )
            self.assertFalse(self.inv._device(key)["online"])
            self.assertEqual(self.inv._device(key)["last_seen"], self.at + 110)
            self.assertEqual(self.inv.events({"device_id": key})["events"][0]["kind"], "offline")

    def test_peer_first_then_mixed_traffic_and_no_flows(self):
        ip = "100.64.9.13"
        peer = dict(name="Remote", ips=[ip], online=True, mode="relay")
        with patch("topology.tail_addresses", {ip}):
            self.inv.sync_peers(dict(state="ok", sampled_at=self.at, peers=[peer]))
            self.inv.refresh({}, [dict(ip=ip, name="Remote")], self.at + 1)
            self.inv.refresh({}, [], self.at + 90)
            data = self.inv.payload()
            self.assertEqual(len(data["devices"]), 1)
            self.assertTrue(data["devices"][0]["online"])
            self.assertFalse(data["remote_devices"])

    def service(self, port, **values):
        return (
            dict(
                ip=self.ip,
                mac=self.mac,
                name="Example",
                source="service",
                protocol="tcp",
                origin="mdns",
                port=port,
            )
            | values
        )

    def test_service_snapshot_retains_multiple_ports_and_announcement_time(self):
        self.inv.hints = [dict(mac=self.mac, ip=self.ip)]
        self.inv.discovery = [
            self.service(990),
            self.service(991),
            self.service(990),
            self.service(990, protocol="udp"),
        ]
        self.inv.refresh({}, [], self.at)
        self.inv.refresh({}, [], self.at + 20)
        device = self.inv._device(self.mac)
        self.assertEqual(device["services"], ["Example"])
        self.assertEqual(
            {(p["protocol"], p["port"]) for p in device["service_ports"]},
            {("tcp", 990), ("tcp", 991), ("udp", 990)},
        )
        self.assertEqual({p["seen_at"] for p in device["service_ports"]}, {self.at})
        self.inv.discovery = []
        self.inv.refresh({}, [], self.at + 70)
        self.assertEqual(self.inv._device(self.mac)["service_ports"], device["service_ports"])
        self.inv.discovery = [self.service(1234), self.service(1235, origin="plugin")]
        self.inv.refresh({}, [], self.at + 150)
        other = Inventory(self.path)
        self.addCleanup(other.close)
        values = other._device(self.mac)["service_ports"]
        self.assertEqual(
            [(p["port"], p["origin"], p["seen_at"]) for p in values],
            [(1234, "mdns", self.at + 150), (1235, "plugin", self.at + 150)],
        )

    def test_ports_must_be_valid_and_have_the_right_mac(self):
        self.inv.hints = [dict(mac=self.mac, ip=self.ip)]
        self.inv.discovery = [self.service(p) for p in (None, "900", True, 0, -1, 65536)] + [
            self.service(1324, protocol="invalid"),
            self.service(2222, origin="invalid"),
            self.service(312, mac="00:16:20:11:22:44"),
        ]
        self.inv.refresh({}, [], self.at)
        self.assertEqual(self.inv._device(self.mac)["service_ports"], [])
        self.assertFalse(any(self.inv.ports.values()))
