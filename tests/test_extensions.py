import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import sources
import telemetry
from inventory import Inventory
from lanpulse_config import BASE, Config, load
from lanpulse_plugins import DiscoveryPlugins, RouterProvider
from monitor import Store
from tests.support import use_catalog
from tools.import_oui import build


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.file = self.root / "config.toml"
        self.ip = "192.0.2.12"
        self.mac = "00:11:32:00:11:23"

    def test_toml_paths_defaults_and_validation(self):
        self.file.write_text(
            '[server]\nport=12345\ndatabase="ledger.db"\n[plugins]\nproviders=[]\nplugin_directory="addons"'
        )
        c = load(self.file)
        self.assertEqual(
            (c.port, c.database, c.providers, c.plugin_directory),
            (12345, self.root / "ledger.db", (), self.root / "addons"),
        )
        self.assertEqual(load(BASE / "config.example.toml").providers, Config().providers)
        for bad in [
            "[server]\nport=true",
            "[server]\nport=0",
            '[plugins]\nproviders=["../x"]',
            "[server]\nunknown=2",
            '[network]\nnetworks=["broken"]',
            '[probes]\nproxy_url="http://example.org/"',
            '[probes]\ndirect_url="https://example.org/?q=1"',
            '[sources]\nmihomo_url="http://192.0.2.2"\nmihomo_secret_file="private"',
        ]:
            self.file.write_text(bad)
            with self.assertRaises(ValueError):
                load(self.file)

    def test_optional_controller_authentication_stays_in_request_header(self):
        self.file.write_text('[sources]\nmihomo_secret_file="private"')
        cfg = load(self.file)
        key = cfg.mihomo_secret_file
        key.write_text("test-only\n")
        with patch.object(sources, "config", cfg), patch.object(sources.OPENER, "open") as read:
            key.chmod(0o644)
            with self.assertRaises(PermissionError):
                sources.read_mihomo("/connections")
            read.assert_not_called()
            key.chmod(0o600)
            read.return_value.__enter__.return_value.read.return_value = b"{}"
            self.assertEqual(sources.read_mihomo("/connections"), {})
            request = read.call_args.args[0]
            self.assertNotIn("test-only", request.full_url)
            self.assertEqual(request.unredirected_hdrs.get("Authorization"), "Bearer test-only")

    def test_optional_https_probes(self):
        with patch("telemetry.http.client.HTTPSConnection") as connection:
            self.assertTrue(telemetry.https_probe("")["disabled"])
            connection.assert_not_called()
            conn = connection.return_value
            conn.getresponse.return_value.__enter__.return_value.status = 204
            self.assertTrue(telemetry.https_probe("https://example.org/generate_204", proxy=True)["ok"])
            conn.set_tunnel.assert_called_once_with("example.org", port=443)

    def test_external_discovery_reaches_the_editable_inventory(self):
        cfg = replace(
            Config(),
            providers=("missing", "site_labels"),
            plugin_directory=BASE / "examples/plugins",
            options={"site_labels": {"names": {self.ip: "Studio", "192.0.2.99": "Unknown"}}},
        )
        rows = [dict(ip=self.ip, mac=self.mac)]
        with self.assertLogs(level="WARNING"):
            found, status = DiscoveryPlugins(cfg).collect(rows, Event())
        self.assertEqual(status["missing"]["state"], "error")
        self.assertEqual(status["site_labels"]["observations"], 1)
        path = self.root / "ledger.db"
        Store(path).db.close()
        inv = Inventory(path)
        self.addCleanup(inv.close)
        inv.discovery = found
        inv.refresh({}, [], 3600)
        candidate = {"source": "站点目录", "value": "Studio"}
        self.assertIn(candidate, inv.payload()["devices"][0]["name_options"])
        self.assertEqual(inv.update(self.mac, {"name_choice": candidate})["name_source"], candidate["source"])
        with patch("discovery.discover") as builtin:
            self.assertEqual(DiscoveryPlugins(replace(cfg, providers=())).collect(rows, Event()), ([], {}))
            builtin.assert_not_called()

    def test_router_driver_projection_and_failure(self):
        (self.root / "demo.py").write_text(
            'API_VERSION=1\nclass Driver:\n def poll(self):\n  return {"wan":{"up":17,"down":29,"hidden":9},"name":"Demo","devices":[]}\n'
            "def open_router(options): return Driver()"
        )
        cfg = replace(Config(), router="demo", plugin_directory=self.root)
        event = RouterProvider(cfg).poll()
        self.assertEqual(event["wan"], dict(up=17, down=29))
        self.assertEqual((event["state"], event["name"]), ("ok", "Demo"))
        self.assertEqual(RouterProvider(replace(cfg, router="disabled")).poll()["state"], "unconfigured")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(RouterProvider(replace(cfg, router="missing")).poll()["state"], "unavailable")

    def test_vendor_import_failure_preserves_old_database(self):
        source, db = self.root / "oui.csv", self.root / "oui.db"
        source.write_text("Assignment,Organization Name\n001122,Example\n001122334,Subsidiary\n")
        build(db, [source])
        original = db.read_bytes()
        source.write_text("Assignment,Organization Name\ninvalid,Test\n")
        with self.assertRaises(ValueError):
            build(db, [source])
        self.assertEqual(db.read_bytes(), original)
        with sqlite3.connect(db) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM registry").fetchone()[0], 2)

    def test_apple_automatic_names_and_explicit_remark(self):
        use_catalog(self)
        path = self.root / "apple.db"
        Store(path).db.close()
        inv = Inventory(path)
        self.addCleanup(inv.close)
        inv.priority = tuple(["router", *(k for k in inv.priority if k != "router")])
        key = "02:00:00:00:00:12"
        inv.refresh(
            {"state": "ok", "sampled_at": 3600, "devices": [{"mac": key, "ip": self.ip, "name": "Desk"}]},
            [],
            3600,
        )
        with inv.db:
            inv._label(key, "Bonjour", "Studio")
            inv._label(key, "service", "AirPlay")
        self.assertEqual(inv.identity(key), ("路由器", "Desk"))
        with inv.db:
            inv._label(key, "型号", "MacBookPro18,1")
        self.assertEqual(inv.identity(key), ("Bonjour", "Studio"))
        choice = {"source": "路由器", "value": "Desk"}
        inv.update(key, {"name_choice": choice, "custom_name": "书房"})
        self.assertEqual(inv.identity(key), ("备注名", "书房"))
        self.assertEqual(inv.update(key, {"custom_name": ""})["name"], "Desk")
        self.assertEqual(inv.update(key, {"name_choice": None})["name"], "Studio")

    def test_apple_oui_platform_and_private_address_hints(self):
        from device_catalog import is_apple

        use_catalog(self)
        self.assertTrue(is_apple("Apple, Inc.", {}, ""))
        self.assertTrue(is_apple(None, {}, "macOS"))
        self.assertTrue(is_apple(None, {".local": {"客厅的iPad.local"}}, ""))
        self.assertFalse(is_apple("Third-party", {".local": {"iPad-speaker.local"}}, ""))
        self.assertFalse(is_apple(None, {"service": {"AirPlay", "HomeKit"}}, ""))

    def test_platform_evidence_and_phone_brand(self):
        from device_catalog import identify

        use_catalog(self)
        for vendor, labels, icon, reported, expected in (
            (None, {"型号": {"MacBookPro18,1"}}, "laptop", "", ("macOS", None)),
            (None, {"型号": {"Mac14,12"}}, "monitor", "", ("macOS", None)),
            (None, {".local": {"客厅的iPad.local"}}, "tablet", "", ("iPadOS", None)),
            (None, {"Bonjour": {"iPhone"}}, "smartphone", "", ("iOS", None)),
            ("vivo Mobile Communication Co.", {}, "smartphone", "android", ("Android", "vivo")),
            ("Xiaomi", {"UPnP": {"Xiaomi Router"}}, "router", "", (None, None)),
            (None, {"路由器": {"win-12345678"}}, "monitor", "", ("Windows", None)),
            (None, {"service": {"AirPlay", "SMB"}, "NetBIOS": {"TV"}}, "tv", "", (None, None)),
            (None, {"DHCP": {"iPhone"}}, "laptop", "windows", ("Windows", None)),
            (None, {"DHCP": {"Pixel-9"}}, "smartphone", "android", ("Android", "Google")),
            (None, {"Tailscale": {"mystery"}}, "box", "unknown", (None, None)),
        ):
            with self.subTest(labels=labels):
                info = identify(vendor, labels, icon, reported)
                self.assertEqual((info.platform, info.mobile_brand), expected)
