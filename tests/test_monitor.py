"""Regression tests for the legacy API, dashboard collectors, and safe HTTP routes."""

import hashlib
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import monitor
import rd16
import telemetry


def connection(identifier, up, down, ip="10.48.2.10"):
    return {
        "id": identifier,
        "upload": up,
        "download": down,
        "metadata": {"sourceIP": ip, "host": "example.org"},
        "chains": ["Example Node"],
    }


class TrafficTests(unittest.TestCase):
    def test_connection_deltas_and_legacy_aggregation(self):
        sample = monitor.Sampler()
        sample.record(
            {"uploadTotal": 100, "downloadTotal": 200, "connections": [connection("a", 30, 40)]}, 3601, 10
        )
        self.assertEqual(sample.pending, {})
        self.assertIsNone(sample.live_devices({})[0]["up"])
        sample.record(
            {
                "uploadTotal": 180,
                "downloadTotal": 300,
                "connections": [
                    connection("a", 50, 80),
                    connection("a", 70, 80),
                    connection("b", 5, 10),
                    connection("c", "bad", 200),
                ],
            },
            3606,
            15,
        )
        self.assertEqual(sample.pending[1, "total", ""], [80, 100])
        self.assertEqual(sample.pending[1, "domain", "example.org"], [25, 50])
        self.assertEqual(
            sample.live_devices({"10.48.2.10": "laptop"}),
            [
                {"ip": "10.48.2.10", "name": "laptop", "connections": 2, "up": 5, "down": 10},
            ],
        )
        sample.record({"uploadTotal": 7, "downloadTotal": 8, "connections": None}, 3611, 20)
        self.assertEqual(sample.pending[1, "total", ""], [87, 108])
        self.assertEqual(sample.live_devices({}), [])

    def test_interface_reset_and_time_bounded_window(self):
        live = telemetry.LiveTraffic()
        with patch(
            "telemetry.interface_totals",
            side_effect=[
                {"lan1": (1000, 2000)},
                {"lan1": (1200, 2500)},
                {"lan1": (3, 2600)},
                {},
            ],
        ):
            self.assertIsNone(live.record(100, 0, None)[0]["lan1"])
            second = live.record(105, 5, {"up": 12, "down": 34})[-1]
            self.assertEqual(second["lan1"], {"up": 40, "down": 100})
            self.assertEqual(second["mihomo"], {"up": 12, "down": 34})
            self.assertIsNone(live.record(110, 10, None)[-1]["lan1"])
            remaining = live.record(229, 129, None)
            self.assertEqual([point["at"] for point in remaining], [110, 229])
            self.assertIsNone(remaining[-1]["lan1"])

    def test_wal_history_calendar_boundaries_and_rankings(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "traffic.sqlite3"
            store = monitor.Store(path)
            self.addCleanup(store.db.close)
            now = int(datetime(2026, 11, 28, 0, 12, tzinfo=monitor.ZONE).timestamp())
            end = now // 3600
            pending = {
                (end, "total", ""): [11, 18],
                (end - 1, "total", ""): [5, 9],
                (end - 24 * 8, "total", ""): [7, 8],
                (end - 24 * 31, "total", ""): [900, 900],
                (end, "device", "10.48.2.10"): [12, 15],
                (end - 1, "device", "unknown"): [3, 30],
                (end, "domain", "example.org"): [6, 15],
                (end, "node", "Example Node"): [3, 8],
            }
            store.flush(pending, now)
            with sqlite3.connect(path) as reader:
                self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone(), ("wal",))
            history = store.history(now, {"10.48.2.10": "laptop"})
            self.assertEqual(
                history[1]["daily"],
                [
                    {"date": "2026-11-28", "recorded": True, "upload_bytes": 11, "download_bytes": 18},
                ],
            )
            self.assertEqual(history[7]["daily"][-2]["download_bytes"], 9)
            self.assertEqual(sum(day["recorded"] for day in history[30]["daily"]), 3)
            self.assertEqual(history[1]["top_devices"][0]["device"], "laptop")
            self.assertIsNone(history[7]["top_devices"][0]["ip"])
            self.assertEqual(history[30]["top_domains"][0]["domain"], "example.org")
            self.assertEqual(history[30]["top_nodes"][0]["node"], "Example Node")


class SourceTests(unittest.TestCase):
    def test_tailnet_all_online_each_round(self):
        items = {str(n): dict(TailscaleIPs=[f"100.64.0.{n}"], Online=n != 6, OS="linux") for n in range(1, 7)}
        raw = json.dumps({"Peer": items, "Self": {"HostName": "local", "TailscaleIPs": ["100.64.0.7"]}})

        def reply(ip):
            n = int(ip.split(".")[-1])
            return None if n == 5 else ("relay" if n == 4 else "direct", n, "hkg" if n == 4 else None)

        with (
            patch("telemetry.command", return_value=raw),
            patch("telemetry.ping_peer", side_effect=reply) as ping,
        ):
            result = telemetry.Tailnet().poll()
        self.assertEqual(ping.call_count, 5)
        self.assertEqual(result["self"]["name"], "local")
        self.assertEqual(
            result["summary"], dict(ok=True, latency_ms=2.5, online=5, total=6, measured=4, direct=3, relay=1)
        )
        self.assertEqual(result["peers"][4]["mode"], "idle")
        self.assertIsNotNone(result["peers"][4]["latency_at"])
        self.assertIsNone(telemetry.tailnet_probe([])["ok"])

    def test_dynamic_service_and_gateway(self):
        units = "Id=office-ap.service\nLoadState=loaded\nActiveState=active\n"
        with patch("telemetry.command", side_effect=["office-ap.service enabled enabled", units]):
            states, names = telemetry.service_states()
        self.assertEqual(states, {"office-ap": "active"})
        with (
            patch.dict("topology.current", gateway="10.22.3.1"),
            patch("telemetry.http.client.HTTPConnection") as factory,
        ):
            conn = factory.return_value
            conn.getresponse.return_value.__enter__.return_value.status = 302
            result = telemetry.gateway_probe()
        factory.assert_called_once_with("10.22.3.1", 80, timeout=2)
        self.assertTrue(result["ok"])

    def test_proxies_project_only_public_fields(self):
        private_url = "https://example.org/config?token=private-value"
        good = {
            "name": "Tokyo",
            "type": "Vless",
            "alive": True,
            "url": private_url,
            "history": [{"delay": 97, "url": private_url}],
        }
        bad = {"name": private_url, "type": private_url, "alive": "yes", "history": [{"delay": 0}]}
        provider = {
            "name": "Provider A",
            "url": private_url,
            "proxies": [good, bad],
            "subscriptionInfo": {
                "Upload": 5,
                "Download": 25,
                "Total": 100,
                "Expire": 1950000000,
                "url": private_url,
                "secret": "private-value",
            },
        }
        result = telemetry.visible_proxies(
            {
                "proxies": {
                    "Group": {"name": "Group", "type": "Selector", "all": ["Tokyo"], "now": "Tokyo"},
                    "Hidden": {"name": "Hidden", "hidden": True, "all": [], "now": private_url},
                    "DIRECT": {"name": "DIRECT", "type": "Direct", "alive": True},
                }
            },
            {"providers": {"provider": provider}},
        )
        self.assertEqual(
            result["groups"], [{"name": "Group", "protocol": "Selector", "selected": "Tokyo", "members": 1}]
        )
        self.assertEqual(
            result["providers"][0]["subscription"],
            {
                "used_bytes": 30,
                "total_bytes": 100,
                "remaining_bytes": 70,
                "expires_at": 1950000000,
            },
        )
        self.assertEqual(result["nodes"][0]["delay_ms"], 97)
        self.assertIsNone(result["nodes"][1]["delay_ms"])
        self.assertEqual(len(result["nodes"]), 2)
        self.assertNotIn("private-value", json.dumps(result))

    def test_subscription_with_no_quota_and_overage(self):
        self.assertIsNone(telemetry.subscription({}))
        self.assertEqual(
            telemetry.subscription({"Upload": 1, "Download": 7, "Total": 6})["remaining_bytes"], 0
        )
        self.assertIsNone(telemetry.subscription({"Upload": 1, "Download": 7, "Total": 0})["remaining_bytes"])

    def test_tailnet_latency_and_path_parsing(self):
        for output, expected in [
            ("pong from host (100.78.9.9) via DERP(hkg) in 42ms", ("relay", 42, "hkg")),
            ("pong via 192.168.1.2:41641 in 0.4ms", ("direct", 0.4, None)),
            ("pong via [fd00::2]:41641 in 750µs", ("direct", 0.75, None)),
            ("pong via peer-relay(host) in 1.03s", ("peer-relay", 1030, None)),
        ]:
            with self.subTest(output=output), patch("telemetry.command", return_value=output):
                self.assertEqual(telemetry.ping_peer("100.78.9.9"), expected)
        status = {
            "Peer": {
                "private-key": {
                    "HostName": "machine",
                    "TailscaleIPs": ["100.78.9.9", "fd00::2"],
                    "Online": True,
                    "Active": True,
                    "CurAddr": "192.168.1.2:41641",
                    "Relay": "hkg",
                    "PeerAPIURL": ["http://private-address"],
                }
            }
        }
        with (
            patch("telemetry.command", return_value=json.dumps(status)),
            patch("telemetry.ping_peer", return_value=("direct", 0.4, None)),
        ):
            result = telemetry.Tailnet().poll()
        self.assertEqual(result["peers"][0]["latency_ms"], 0.4)
        self.assertEqual(result["peers"][0]["mode"], "direct")
        self.assertNotIn("private-", json.dumps(result))

    def test_rd16_file_permissions_literal_value_and_session(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "rd16.env"
            with (
                patch("rd16.read_router", return_value={"hardware": "Test GW"}),
                patch.dict("topology.current", gateway="10.99.0.1"),
            ):
                self.assertEqual(rd16.Router(path).poll(), {"state": "unconfigured", "name": "Test GW"})
            path.write_text("RD16_PASSWORD=literal #$ data\n")
            path.chmod(0o644)
            with patch("rd16.read_router", return_value={}):
                self.assertEqual(rd16.Router(path).poll(), {"state": "config_permissions"})
            path.chmod(0o600)
            self.assertEqual(rd16.read_config(path), ("configured", "literal #$ data", None))
            link = path.with_name("link")
            link.symlink_to(path)
            self.assertNotEqual(rd16.read_config(link)[0], "configured")
            fake_token = "internal-test-session"

            def backend(gateway, endpoint, form=None):
                if endpoint.endswith("init_info"):
                    return {"newEncryptMode": 1}
                if endpoint.endswith("login"):
                    inner = hashlib.sha256(("literal #$ data" + rd16.LOGIN_SALT).encode()).hexdigest()
                    self.assertEqual(
                        form["password"], hashlib.sha256((form["nonce"] + inner).encode()).hexdigest()
                    )
                    return {"code": 0, "token": fake_token}
                self.assertIn("/;stok=" + fake_token + "/api/misystem/", endpoint)
                if endpoint.endswith("/status"):
                    return {
                        "code": 0,
                        "wan": {"upspeed": "234", "downspeed": 500},
                        "dev": [
                            {"mac": "aa:bb:cc:dd:ee:ff", "devname": "old", "upspeed": 18, "downspeed": "56"}
                        ],
                    }
                return {
                    "code": 0,
                    "list": [
                        {
                            "mac": "AA:BB:CC:DD:EE:FF",
                            "name": "Living room",
                            "online": 1,
                            "ip": [{"ip": "10.48.1.9", "active": 1}],
                        }
                    ],
                }

            client = rd16.Router(path)
            with patch("rd16.read_router", side_effect=backend) as api:
                first = client.poll()
                client.poll()
            self.assertEqual(api.call_count, 6)
            self.assertEqual(first["wan"], {"down": 500, "up": 234})
            self.assertEqual(
                first["devices"],
                [
                    {
                        "name": "Living room",
                        "ip": "10.48.1.9",
                        "mac": "aa:bb:cc:dd:ee:ff",
                        "up": 18,
                        "down": 56,
                    }
                ],
            )
            self.assertNotIn(fake_token, json.dumps(first))
            self.assertNotIn("literal", json.dumps(first))

    def test_rd16_offline_list_keeps_online_contract(self):
        result = rd16.parse_telemetry(
            {},
            {
                "list": [
                    {
                        "mac": "10:11:12:13:14:15",
                        "online": 0,
                        "name": "tablet",
                        "ip": [{"ip": "10.48.1.99", "active": 0}],
                    }
                ]
            },
        )
        self.assertEqual(result["devices"], [])
        self.assertEqual(
            result["offline_devices"], [{"mac": "10:11:12:13:14:15", "name": "tablet", "ip": "10.48.1.99"}]
        )

    def test_rd16_backoff_when_login_rejected(self):
        with (
            patch("rd16.read_config", return_value=("configured", "test-password", None)),
            patch(
                "rd16.read_router",
                side_effect=[
                    {"newEncryptMode": 1},
                    {"code": 401, "msg": "do not surface"},
                ],
            ) as api,
        ):
            client = rd16.Router()
            self.assertEqual(client.poll(), {"state": "auth_failed"})
            self.assertEqual(client.poll(), {"state": "auth_failed"})
            self.assertEqual(api.call_count, 2)


class RoutesTests(unittest.TestCase):
    def setUp(self):
        self.server = monitor.SummaryServer(("127.0.0.1", 0), monitor.SummaryHandler)
        self.server.connectivity = telemetry.Connectivity()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.server.static_root = Path(self.temp.name).resolve()
        (self.server.static_root / "index.html").write_bytes(b"test page")
        dbpath = self.server.static_root / "traffic.sqlite3"
        monitor.Store(dbpath).db.close()
        self.server.settings = monitor.Settings(dbpath)
        inventory = self.server.inventory = monitor.Inventory(dbpath)
        self.addCleanup(inventory.close)
        inventory.refresh({}, [{"ip": "10.48.2.12", "name": "lamp", "connections": 1}], int(time.time()))
        self.server.history = {days: {"days": days} for days in monitor.DAYS}
        self.server.dashboard = {"timeline": []}
        sample = monitor.Sampler()
        sample.sampled_at = int(time.time())
        sample.rate = {"upload_bytes_per_second": 1, "download_bytes_per_second": 2}
        store = monitor.Store(":memory:")
        self.server.summary = store.summary(sample, sample.sampled_at)
        store.db.close()
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, method="GET", headers=None, data=None):
        url = f"http://127.0.0.1:{self.server.server_port}" + path
        try:
            response = urlopen(Request(url, method=method, headers=headers or {}, data=data), timeout=3)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read()

    def get_json(self, path):
        status, _, body = self.request(path)
        self.assertEqual(status, 200, path)
        return json.loads(body)

    def test_calendar_and_events_without_query_string(self):
        for path, field in [("/api/events", "events"), ("/api/traffic", "buckets")]:
            for url in (path, path + "?"):
                self.assertIn(field, self.get_json(url))

    def test_settings_persistence_whitelist_and_origin(self):
        path = "/api/settings"
        headers = {"Content-Type": "application/json"}
        self.assertEqual(self.get_json(path)["sample_interval_seconds"], 5)
        for interval in (1, 2, 3, 5, 10):
            data = json.dumps({"sample_interval_seconds": interval}).encode()
            self.assertEqual(self.request(path, "PUT", headers, data)[0], 200)
            reopened = monitor.Settings(self.server.settings.path)
            self.assertEqual(reopened.interval, interval)
        for invalid in [True, 1.0, "2", 4, [], {}]:
            data = json.dumps({"sample_interval_seconds": invalid}).encode()
            self.assertEqual(self.request(path, "PUT", headers, data)[0], 400)
        self.assertEqual(self.request(path, "PUT", headers, b'{"other":1}')[0], 400)
        self.assertEqual(self.request(path, "PUT", {**headers, "Origin": "null"}, b"{}")[0], 403)

    def test_summary_compatibility_and_stale_sample(self):
        code, headers, raw = self.request("/api/summary")
        result = json.loads(raw)
        self.assertEqual(code, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(
            set(result),
            {
                "today",
                "top_devices",
                "top_domains",
                "top_nodes",
                "sampled_at",
                "traffic_rate",
                "uptime_seconds",
                "ram",
                "temperature_celsius",
                "collector_ok",
            },
        )
        self.assertEqual(set(result["today"]), {"date", "upload_bytes", "download_bytes"})
        self.assertTrue(result["collector_ok"])
        self.assertEqual(result["traffic_rate"]["download_bytes_per_second"], 2)
        self.server.summary["sampled_at"] -= 50
        stale = self.get_json("/api/summary")
        self.assertFalse(stale["collector_ok"])
        self.assertIsNone(stale["traffic_rate"])
        self.assertEqual(self.request("/api/summary", method="HEAD")[2], b"")

    def test_dashboard_and_history_routes(self):
        code, headers, payload = self.request("/")
        self.assertEqual((code, payload), (200, b"test page"))
        self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(self.get_json("/api/dashboard"), {"timeline": [], "connectivity": {}})
        for days in monitor.DAYS:
            self.assertEqual(self.get_json(f"/api/history?days={days}"), {"days": days})
        self.assertEqual(self.get_json("/api/history"), {"days": 30})
        self.assertEqual(self.request("/api/history?days=2")[0], 400)

    def test_static_boundaries(self):
        root = self.server.static_root
        assets = root / "assets"
        assets.mkdir()
        chunk = assets / "index-abcdefgh.js"
        chunk.write_bytes(b"export {}")
        (assets / "bad-abcdefgh.js").symlink_to(root / "traffic.sqlite3")
        status, headers, body = self.request("/assets/" + chunk.name)
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        self.assertIn("immutable", headers["Cache-Control"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.request("/")[1]["Cache-Control"], "no-cache")
        for path in (
            "/../monitor.py",
            "/assets/%2e%2e/traffic.sqlite3",
            "/assets/bad-abcdefgh.js",
            "/traffic.sqlite3",
            "/.env",
            "/assets//index-abcdefgh.js",
            "/dashboard.js",
            "/assets/index-abcdefgh.js.map",
            "/%2fetc/passwd",
            "//assets/../../settings",
        ):
            self.assertEqual(self.request(path)[0], 404, path)

    def test_device_updates_propagate_to_rankings(self):
        key = "ip:10.48.2.12"
        path = "/api/devices/ip%3A10.48.2.12"
        headers = {
            "Content-Type": "application/json",
            "Origin": f"http://127.0.0.1:{self.server.server_port}",
        }
        row = {"ip": "10.48.2.12", "device": "lamp", "upload_bytes": 1, "download_bytes": 2}
        self.server.history[1]["top_devices"] = [row]
        self.server.dashboard.update(periods=self.server.history, devices=[{"ip": row["ip"], "name": "lamp"}])
        for invalid_patch in (
            {"mac": "abc"},
            {"icon": "missing"},
            {"category": "invalid"},
            {"note": "x" * 257},
            [],
            {},
            {"custom_name": "https://private.invalid/path"},
        ):
            self.assertEqual(self.request(path, "PUT", headers, json.dumps(invalid_patch).encode())[0], 400)
        self.assertEqual(self.request(path, "PUT", {"Content-Type": "text/plain"}, b"{}")[0], 415)
        self.assertEqual(self.request(path, "PUT", headers, b"x" * 4097)[0], 413)
        self.assertEqual(self.request(path, "PUT", {**headers, "Sec-Fetch-Site": "same-site"}, b"{}")[0], 403)
        self.assertEqual(self.request("/api/devices/absent", "PUT", headers, b'{"icon":"tv"}')[0], 404)
        patch = json.dumps({"icon": "lightbulb", "custom_name": "客厅灯"}).encode()
        self.assertEqual(self.request(path, "PUT", headers, patch)[0], 200)
        device = self.get_json("/api/devices")["devices"][0]
        self.assertEqual((device["device_id"], device["custom_name"]), (key, "客厅灯"))
        dashboard = self.get_json("/api/dashboard")
        self.assertEqual(dashboard["devices"][0]["name"], "客厅灯")
        for period in (dashboard["periods"]["1"], self.get_json("/api/history?days=1")):
            self.assertEqual(period["top_devices"][0]["icon"], "lightbulb")
            self.assertEqual(period["top_devices"][0]["device"], "客厅灯")

    def test_manual_probe_scope_and_global_rate_limit(self):
        self.assertEqual(self.request("/api/summary", "POST")[0], 405)
        for path, target in (("/api/scan", "scan"), ("/api/test-delay", "connectivity")):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 405)
                self.assertEqual(self.request(path, "POST", {"Origin": "http://external.invalid"})[0], 403)
                self.assertEqual(self.request(path, "POST", data=b'{"target":"other"}')[0], 400)
                code, _, body = self.request(path, "POST")
                self.assertEqual((code, json.loads(body)), (202, {"status": "queued", "target": target}))
                code, headers, body = self.request(path, "POST")
                self.assertEqual(code, 429)
                self.assertEqual(int(headers["Retry-After"]), json.loads(body)["retry_after_seconds"])
        self.assertTrue(self.server.connectivity.refresh.is_set())
        self.assertTrue(self.server.inventory.signal.is_set())
