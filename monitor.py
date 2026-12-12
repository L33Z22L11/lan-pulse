#!/usr/bin/env python3
"""Serve the LanPulse dashboard and the legacy summary from local telemetry."""

import gc
import json
import re
import signal
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote

import topology
from accounting import Household
from device_names import priority_order
from inventory import NAME_ORDER, Inventory, normalize_mac
from lanpulse_config import config
from sources import ACCOUNTING_ZONE as ZONE
from sources import UNRESOLVED, byte_count, hostname, lease_names, node_label, normalized_ip, read_mihomo
from telemetry import WINDOW, Background, Connectivity, LiveTraffic, host_snapshot, rates
from traffic import RETENTION_DAYS, report

POLL_SECONDS = config.sample_seconds
FLUSH_SECONDS = 30
FRESH_SECONDS = 45
HOUR = 3600
RETENTION_HOURS = RETENTION_DAYS * 24
CPU_TEMP = Path("/sys/class/thermal/thermal_zone0/temp")
DAYS = (1, 7, 30)
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data:; font-src 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'none'; object-src 'none'"
)
STATIC_ASSET = re.compile(r"/assets/[A-Za-z0-9_-]+-[A-Za-z0-9_-]{8,}\.(?:js|css|svg|woff2)")


def static_file(root, path):
    if path in ("/", "/index.html"):
        name = "index.html"
    elif path in ("/favicon.svg", "/THIRD_PARTY_NOTICES.md") or STATIC_ASSET.fullmatch(path):
        name = path[1:]
    else:
        return None
    target = root / name
    if target.resolve() != target or not target.is_file():
        return None
    return target


def health():
    uptime, temperature, ram = None, None, None
    try:
        uptime = int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        pass
    try:
        temperature = int(CPU_TEMP.read_text().strip()) / 1000
    except (OSError, ValueError):
        pass
    try:
        keys = {"MemTotal:", "MemAvailable:"}
        with Path("/proc/meminfo").open() as meminfo:
            values = {
                fields[0]: int(fields[1]) * 1024
                for line in meminfo
                if (fields := line.split()) and fields[0] in keys and len(fields) >= 2
            }
        total, available = values["MemTotal:"], values["MemAvailable:"]
        ram = {"total_bytes": total, "used_bytes": max(0, total - available)}
    except (OSError, ValueError, KeyError):
        pass
    return dict(uptime_seconds=uptime, ram=ram, temperature_celsius=temperature)


class CpuUsage:
    def __init__(self):
        self.previous = None

    def read(self):
        try:
            with Path("/proc/stat").open() as stats:
                values = list(map(int, stats.readline().split()[1:9]))
            total, idle = sum(values), values[3] + values[4]
        except (OSError, ValueError, IndexError):
            return None
        previous, self.previous = self.previous, (total, idle)
        if previous and total > previous[0]:
            return round(max(0, min(100, 100 * (1 - (idle - previous[1]) / (total - previous[0])))), 1)
        return None


class Settings:
    def __init__(self, path):
        self.path = path
        self.changed = threading.Event()
        self.router_changed = threading.Event()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL)"
            )
            db.execute(
                "INSERT OR IGNORE INTO app_settings VALUES ('sample_interval_seconds', ?)", (POLL_SECONDS,)
            )
            self.interval = db.execute(
                "SELECT value FROM app_settings WHERE key='sample_interval_seconds'"
            ).fetchone()[0]

            db.execute(
                "INSERT OR IGNORE INTO app_settings VALUES ('name_priority',?)", (json.dumps(NAME_ORDER),)
            )
            self.priority = priority_order(
                json.loads(
                    db.execute("SELECT value FROM app_settings WHERE key='name_priority'").fetchone()[0]
                )
            )

    def payload(self):
        return {"sample_interval_seconds": self.interval, "name_priority": list(self.priority)}

    def update(self, data):
        if (
            not isinstance(data, dict)
            or not data
            or data.keys() - {"sample_interval_seconds", "name_priority"}
        ):
            raise ValueError("invalid settings")
        value = data.get("sample_interval_seconds", self.interval)
        priority = data.get("name_priority", list(self.priority))
        if type(value) is not int or value not in (1, 2, 3, 5, 10):
            raise ValueError("invalid interval")
        priority = priority_order(priority)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE app_settings SET value=? WHERE key='sample_interval_seconds'", (value,))
            db.execute("UPDATE app_settings SET value=? WHERE key='name_priority'", (json.dumps(priority),))
        self.priority = tuple(priority)
        if self.interval != value:
            self.interval = value
            self.changed.set()
            self.router_changed.set()
        return self.payload()


class Sampler:
    def __init__(self):
        self.total = None
        self.connections = {}
        self.pending = defaultdict(lambda: [0, 0])
        self.sampled_at = None
        self.rate = None
        self.devices = {}
        self.last_sample = None
        self.device_interval = 0
        self.wall_time = None
        self.previous_hour_fraction = 0.0

    def record(self, document, epoch, started=None):
        total = byte_count(document["uploadTotal"]), byte_count(document["downloadTotal"])
        entries = document["connections"]
        if entries is None:
            entries = []
        if not isinstance(entries, list):
            raise ValueError("invalid connections list")
        hour = int(epoch // HOUR)
        self.previous_hour_fraction = 0.0
        if self.wall_time is not None and 0 < epoch - self.wall_time <= HOUR and self.wall_time < hour * HOUR:
            self.previous_hour_fraction = (hour * HOUR - self.wall_time) / (epoch - self.wall_time)
        self.wall_time = epoch
        first = self.total is None
        if not first:
            # Counters start over when Mihomo restarts. A connection's ID keeps its own baseline.
            self.add(
                hour, "total", "", *(new - old if new >= old else new for new, old in zip(total, self.total))
            )
        current = {}
        devices = defaultdict(lambda: [0, 0, 0])
        for entry in entries:
            try:
                key = entry["id"]
                if not isinstance(key, str) or not key or key in current:
                    continue
                up, down = byte_count(entry["upload"]), byte_count(entry["download"])
            except (TypeError, ValueError, KeyError):
                continue
            current[key] = up, down
            metadata = entry.get("metadata")
            if not isinstance(metadata, dict):
                metadata = {}
            ip = normalized_ip(metadata.get("sourceIP"))
            last_up, last_down = (up, down) if first else self.connections.get(key, (0, 0))
            up, down = max(0, up - last_up), max(0, down - last_down)
            device = devices[ip]
            device[0] += up
            device[1] += down
            device[2] += 1
            if not (up or down):
                continue
            domain = hostname(metadata.get("host")) or hostname(metadata.get("sniffHost"))
            chains = entry.get("chains")
            node = node_label(chains[0]) if isinstance(chains, list) and chains else UNRESOLVED
            self.add(hour, "device", ip or UNRESOLVED, up, down)
            self.add(hour, "domain", domain if domain and not normalized_ip(domain) else UNRESOLVED, up, down)
            self.add(hour, "node", node, up, down)
        self.total, self.connections = total, current
        self.sampled_at = int(epoch)
        self.device_interval = (
            started - self.last_sample if started is not None and self.last_sample is not None else 0
        )
        self.last_sample = started
        self.devices = devices

    def live_devices(self, names):
        elapsed = self.device_interval
        ordered = sorted(self.devices.items(), key=lambda item: (-(item[1][0] + item[1][1]), item[0] or ""))
        return [
            {
                "ip": ip,
                "name": names.get(ip),
                "connections": count,
                **(rates(up / elapsed, down / elapsed) if elapsed > 0 else {"up": None, "down": None}),
            }
            for ip, (up, down, count) in ordered[:256]
        ]

    def add(self, hour, kind, key, up, down):
        if up or down or kind == "total":
            if self.previous_hour_fraction:
                before_up = int(up * self.previous_hour_fraction)
                before_down = int(down * self.previous_hour_fraction)
                previous = self.pending[hour - 1, kind, key]
                previous[0] += before_up
                previous[1] += before_down
                up, down = up - before_up, down - before_down
            counters = self.pending[hour, kind, key]
            counters[0] += up
            counters[1] += down


def byte_totals(up, down):
    return {"upload_bytes": up, "download_bytes": down}


def day_at(epoch):
    return datetime.fromtimestamp(epoch, ZONE).date().isoformat()


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA cache_size=-384")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS traffic (
                hour INTEGER NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
                up INTEGER NOT NULL, down INTEGER NOT NULL,
                PRIMARY KEY (hour, kind, label)
            ) WITHOUT ROWID
        """)
        self.db.execute("CREATE INDEX IF NOT EXISTS traffic_kind_hour ON traffic(kind,hour)")
        self.last_pruned_hour = None

    def flush(self, pending, epoch):
        hour = epoch // HOUR
        prune = hour != self.last_pruned_hour
        if not (pending or prune):
            return
        with self.db:
            self.db.executemany(
                """
                INSERT INTO traffic VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(hour, kind, label) DO UPDATE
                SET up = traffic.up + excluded.up, down = traffic.down + excluded.down
            """,
                ((*key, *counters) for key, counters in pending.items()),
            )
            if prune:
                self.db.execute("DELETE FROM traffic WHERE hour <= ?", (hour - RETENTION_HOURS,))
        pending.clear()
        self.last_pruned_hour = hour

    def top(self, kind, start, end):
        return self.db.execute(
            """
            SELECT label, SUM(up), SUM(down) FROM traffic
            WHERE hour BETWEEN ? AND ? AND kind = ? GROUP BY label
            ORDER BY SUM(up) + SUM(down) DESC, label LIMIT 10
        """,
            (start, end, kind),
        ).fetchall()

    def summary(self, sample, epoch):
        midnight = datetime.fromtimestamp(epoch, ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        start, end = int(midnight.timestamp()) // HOUR, epoch // HOUR
        totals = self.top("total", start, end)
        up, down = totals[0][1:] if totals else (0, 0)
        names = lease_names()
        return {
            "today": {"date": midnight.date().isoformat(), **byte_totals(up, down)},
            "top_devices": [
                {"ip": normalized_ip(ip), "device": names.get(ip), **byte_totals(up, down)}
                for ip, up, down in self.top("device", start, end)
            ],
            "top_domains": [
                {"domain": hostname(label) or UNRESOLVED, **byte_totals(up, down)}
                for label, up, down in self.top("domain", start, end)
            ],
            "top_nodes": [
                {"node": node_label(label), **byte_totals(up, down)}
                for label, up, down in self.top("node", start, end)
            ],
            "sampled_at": sample.sampled_at,
            "traffic_rate": sample.rate,
            **health(),
        }

    def history(self, epoch, names, router_names=None):
        midnight = datetime.fromtimestamp(epoch, ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        end = epoch // HOUR
        earliest = midnight - timedelta(days=max(DAYS) - 1)
        first = int(earliest.timestamp()) // HOUR
        dates = defaultdict(lambda: [0, 0])
        for hour, up, down in self.db.execute(
            "SELECT hour, up, down FROM traffic WHERE hour BETWEEN ? AND ? AND kind = 'total'", (first, end)
        ):
            day = dates[day_at(hour * HOUR)]
            day[0] += up
            day[1] += down
        daily = []
        for offset in range(max(DAYS)):
            date = (earliest + timedelta(days=offset)).date().isoformat()
            daily.append({"date": date, "recorded": date in dates, **byte_totals(*dates[date])})

        volumes = defaultdict(dict)
        kinds = {
            "rd16_wan",
            "total",
            "paired_wan",
            "paired_proxy",
            *("iface_" + i["name"] for i in topology.current["interfaces"]),
        }
        for hour, kind, up, down in self.db.execute(
            "SELECT hour,kind,up,down FROM traffic WHERE hour BETWEEN ? AND ? AND label = ''", (first, end)
        ):
            if kind.startswith("iface_"):
                kinds.add(kind)
            if kind in kinds:
                day = day_at(hour * HOUR)
                bucket = volumes[day].setdefault(kind, [0, 0])
                bucket[0] += up
                bucket[1] += down
        result = {}
        for days in DAYS:
            start = int((midnight - timedelta(days=days - 1)).timestamp()) // HOUR
            window = daily[-days:]
            totals = {}
            for kind in kinds:
                values = [volumes[d["date"]][kind] for d in window if kind in volumes[d["date"]]]
                totals[kind] = byte_totals(*map(sum, zip(*values))) if values else None
            paired = sum((totals["paired_wan"] or {}).values())
            totals["proxy_percent"] = (
                100 * sum(totals["paired_proxy"].values()) / paired
                if paired and totals["paired_proxy"]
                else None
            )
            result[days] = {
                "totals": totals,
                "scope": "WAN 为路由器出口，网卡按接口分别统计。代理占比仅使用 WAN 与 Mihomo 同期采样。",
                "wan_daily": [
                    {
                        "date": d["date"],
                        "recorded": "rd16_wan" in volumes[d["date"]],
                        **byte_totals(*volumes[d["date"]].get("rd16_wan", (0, 0))),
                    }
                    for d in window
                ],
                "top_rd16_devices": [
                    {
                        "mac": normalize_mac(mac),
                        "device": (router_names or {}).get(mac),
                        **byte_totals(up, down),
                    }
                    for mac, up, down in self.top("rd16_device", start, end)
                ],
                "days": days,
                "timezone": ZONE.key,
                "as_of": epoch,
                "daily": daily[-days:],
                "top_devices": [
                    {"ip": normalized_ip(ip), "device": names.get(ip), **byte_totals(up, down)}
                    for ip, up, down in self.top("device", start, end)
                ],
                "top_domains": [
                    {"domain": hostname(name) or UNRESOLVED, **byte_totals(up, down)}
                    for name, up, down in self.top("domain", start, end)
                ],
                "top_nodes": [
                    {"node": node_label(name), **byte_totals(up, down)}
                    for name, up, down in self.top("node", start, end)
                ],
            }
        return result


class SummaryHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Request lines and headers never go to the journal.

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPRequestHandler otherwise reflects arbitrary request text in HTML.
        self.send_json({"error": "invalid_request"}, code, body=self.command != "HEAD")

    def do_GET(self):
        self.reply(body=True)

    def do_HEAD(self):
        self.reply(body=False)

    def method_not_allowed(self, allow="GET, HEAD"):
        self.send_response(405)
        self.send_header("Allow", allow)
        self.end_headers()

    do_PATCH = do_DELETE = do_OPTIONS = method_not_allowed

    def same_origin(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if (origin is not None and origin != "http://" + host) or self.headers.get("Sec-Fetch-Site") not in (
            None,
            "same-origin",
            "none",
        ):
            self.send_json({"error": "same_origin_required"}, 403)
            return False
        return True

    def do_PUT(self):
        match = re.fullmatch(r"/api/devices/([^/?#]+)", self.path)
        if not match and self.path != "/api/settings":
            self.method_not_allowed()
            return
        if not self.same_origin():
            return
        length = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not re.fullmatch("[0-9]{1,8}", length):
            self.send_json({"error": "invalid_body"}, 400)
            return
        if int(length) > 4096:
            self.send_json({"error": "body_too_large"}, 413)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json({"error": "json_required"}, 415)
            return
        try:
            payload = json.loads(self.rfile.read(int(length)).decode("utf-8"))
            row = (
                self.server.inventory.update(unquote(match[1]), payload)
                if match
                else self.server.settings.update(payload)
            )
        except KeyError:
            self.send_json({"error": "device_not_found"}, 404)
        except (ValueError, RecursionError):
            self.send_json({"error": "invalid_fields"}, 400)
        else:
            if not match:
                self.server.inventory.priority = self.server.settings.priority
            self.send_json(row)

    def do_POST(self):
        if self.path not in ("/api/test-delay", "/api/scan"):
            self.method_not_allowed()
            return
        if not self.same_origin():
            return
        if self.headers.get("Content-Length", "0") != "0" or self.headers.get("Transfer-Encoding"):
            self.send_json({"error": "unexpected_body"}, 400)
            return
        is_scan = self.path == "/api/scan"
        worker = self.server.inventory if is_scan else self.server.connectivity
        retry = worker.queue()
        if retry is not None:
            self.send_json({"error": "rate_limited", "retry_after_seconds": retry}, 429, retry=retry)
        else:
            self.send_json({"status": "queued", "target": "scan" if is_scan else "connectivity"}, 202)

    def reply(self, body):
        if self.path != "/api/summary":
            self.dashboard_reply(body)
            return
        data = self.server.summary.copy()
        epoch = int(time.time())
        today = day_at(epoch)
        if today != data["today"]["date"]:
            data["today"] = {"date": today, **byte_totals(0, 0)}
            data["top_devices"], data["top_domains"], data["top_nodes"] = [], [], []
        at = data["sampled_at"]
        data["collector_ok"] = at is not None and 0 <= epoch - at <= FRESH_SECONDS and today == day_at(at)
        if not data["collector_ok"]:
            data["traffic_rate"] = None
        data["top_devices"] = self.server.inventory.decorate(data["top_devices"])
        self.send_json(data, body=body)

    def send_json(self, data, status=200, body=True, retry=None, *, ascii_only=False):
        content = json.dumps(data, ensure_ascii=ascii_only, allow_nan=False, separators=(",", ":")).encode()
        self.send_content(content, "application/json; charset=utf-8", status, body, retry)

    def send_content(self, content, mime, status, body, retry=None, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(content)))
        if retry is not None:
            self.send_header("Retry-After", str(retry))
        self.end_headers()
        if body:
            self.wfile.write(content)

    def dashboard_reply(self, body):
        path, _, query = self.path.partition("?")
        asset = static_file(self.server.static_root, path)
        if asset:
            try:
                data = asset.read_bytes()
            except OSError:
                self.send_json({"error": "not_found"}, 404, body)
                return
            cache = "public, max-age=31536000, immutable" if path.startswith("/assets/") else "no-cache"
            self.send_content(data, STATIC_TYPES[asset.suffix], 200, body, cache=cache)
        elif path in ("/api/traffic", "/api/events"):
            try:
                pairs = (
                    parse_qsl(query, strict_parsing=True, keep_blank_values=True, max_num_fields=6)
                    if query
                    else []
                )
                params = dict(pairs)
                if len(pairs) != len(params):
                    raise ValueError("duplicate fields")
                inventory = self.server.inventory
                data = (
                    report(
                        inventory,
                        params,
                        int(time.time()),
                        [i["name"] for i in topology.current["interfaces"]],
                    )
                    if path == "/api/traffic"
                    else inventory.events(params)
                )
            except (OverflowError, ValueError):
                self.send_json({"error": "invalid_range_or_filter"}, 400, body)
            else:
                # One emoji in a device name would otherwise widen the entire domain report.
                self.send_json(data, body=body, ascii_only=path == "/api/traffic")
        elif path == "/api/settings" and not query:
            self.send_json(self.server.settings.payload(), body=body)
        elif path == "/api/devices" and not query:
            self.send_json(self.server.inventory.payload(), body=body)
        elif path == "/api/dashboard" and not query:
            dashboard = self.server.dashboard.copy()
            inventory = self.server.inventory
            if "devices" in dashboard:
                dashboard["devices"] = inventory.decorate(dashboard["devices"], "name")
            if "rd16" in dashboard and "devices" in dashboard["rd16"]:
                router = dashboard["rd16"]
                dashboard["rd16"] = {**router, "devices": inventory.decorate(router["devices"], "name")}
            if "tailnet" in dashboard:
                tailnet = dashboard["tailnet"]
                dashboard["tailnet"] = {
                    **tailnet,
                    "peers": inventory.decorate(tailnet.get("peers", []), "name"),
                }
                if tailnet.get("self"):
                    dashboard["tailnet"]["self"] = inventory.decorate([tailnet["self"]], "name")[0]
            if "periods" in dashboard:
                dashboard["periods"] = {days: self.period(row) for days, row in dashboard["periods"].items()}
            self.send_json({**dashboard, "connectivity": self.server.connectivity.snapshot}, body=body)
        elif path == "/api/history":
            ranges = {f"days={days}": days for days in DAYS}
            days = ranges.get(query, 30 if not query else None)
            if days is None:
                self.send_json({"error": "days_must_be_1_7_or_30"}, 400, body)
            else:
                self.send_json(self.period(self.server.history[days]), body=body)
        elif path in ("/api/test-delay", "/api/scan"):
            self.method_not_allowed("POST")
        else:
            self.send_json({"error": "not_found"}, 404, body)

    def period(self, row):
        result = row.copy()
        for key in ("top_rd16_devices", "top_devices"):
            if key in row:
                result[key] = self.server.inventory.decorate(row[key])
        return result


class SummaryServer(HTTPServer):
    request_queue_size = 32

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(2)
        return conn, address

    def handle_error(self, request, client_address):
        pass


def main():
    stopped = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.set())
    directory = Path(__file__).resolve().parent
    store = Store(config.database)
    sample = Sampler()
    household = Household()
    live, background, connectivity = LiveTraffic(), Background(), Connectivity()
    epoch = int(time.time())
    store.flush(sample.pending, epoch)
    with SummaryServer((config.listen, config.port), SummaryHandler) as server:
        settings = server.settings = background.settings = Settings(config.database)
        server.static_root = directory / "web" / "dist"
        inventory = server.inventory = Inventory(config.database)

        inventory.priority = settings.priority
        server.connectivity = connectivity
        server.dashboard = {
            "sampled_at": epoch,
            "poll_seconds": settings.interval,
            "window_seconds": WINDOW,
            "network": topology.current,
            "speed_unit": "bytes_per_second",
            "timeline": [],
            "connections_ok": False,
            "devices": [],
            "host": host_snapshot(health(), background.services, directory, background.service_units),
            "proxies": background.proxies,
            "tailnet": connectivity.tailnet,
            "rd16": background.rd16,
        }
        server.summary = store.summary(sample, epoch)
        server.history = store.history(epoch, lease_names())
        server.dashboard["periods"] = server.history
        for worker in (background.run, background.run_router, connectivity.run, inventory.run):
            threading.Thread(target=worker, args=(stopped,), daemon=True).start()
        http = threading.Thread(target=server.serve_forever, daemon=True)
        http.start()
        next_flush, available = 0, None
        cpu = CpuUsage()
        while not stopped.is_set():
            started = time.monotonic()
            epoch = int(time.time())
            try:
                previous_total = sample.total
                sample.record(read_mihomo("/connections"), time.time(), time.monotonic())
                ok = True
            except (OSError, ValueError, KeyError, TypeError):
                ok = False
            if ok != available:
                print("Mihomo connections available" if ok else "Mihomo connections unavailable", flush=True)
                available = ok
            traffic = None
            if ok and previous_total and sample.device_interval > 0:
                delta = [new - old if new >= old else new for new, old in zip(sample.total, previous_total)]
                traffic = rates(*(n / sample.device_interval for n in delta))
            observed = time.monotonic()
            wall_time = time.time()
            timeline = live.record(wall_time, observed, traffic)
            router = background.rd16
            household.record_interfaces(sample.pending, live.interfaces, wall_time, observed)
            household.record_router(sample.pending, router, sample.total if ok else None)
            timeline[-1]["rd16_wan"] = router.get("wan") if epoch - router.get("sampled_at", 0) < 45 else None
            tailnet = connectivity.tailnet
            names = {ip: peer["name"] for peer in tailnet["peers"] for ip in peer["ips"]}
            names.update(lease_names())
            if started >= next_flush:
                sample.rate = (
                    {"upload_bytes_per_second": traffic["up"], "download_bytes_per_second": traffic["down"]}
                    if traffic is not None
                    else None
                )
                flushed_at = int(time.time())
                store.flush(sample.pending, flushed_at)
                server.summary = store.summary(sample, flushed_at)
                server.history = store.history(
                    flushed_at, names, {d["mac"]: d["name"] for d in router.get("devices", [])}
                )
                # Reclaim cycles from completed HTTP and database operations between flushes.
                gc.collect()
                next_flush = started + FLUSH_SECONDS
            current_devices = sample.live_devices(names) if ok else []
            inventory.refresh(router, current_devices, epoch)
            inventory.sync_peers(tailnet)
            server.dashboard = {
                "sampled_at": epoch,
                "poll_seconds": settings.interval,
                "window_seconds": WINDOW,
                "network": topology.current,
                "speed_unit": "bytes_per_second",
                "timeline": timeline,
                "connections_ok": ok,
                "devices": current_devices,
                "host": {
                    **host_snapshot(health(), background.services, directory, background.service_units),
                    "cpu_percent": cpu.read(),
                    "active_connections": len(sample.connections) if ok else None,
                },
                "proxies": background.proxies,
                "tailnet": tailnet,
                "rd16": {k: v for k, v in router.items() if k not in ("monotonic", "offline_devices")},
                "periods": server.history,
            }
            while not stopped.is_set():
                settings.changed.clear()
                remaining = started + settings.interval - time.monotonic()
                if remaining <= 0:
                    break
                settings.changed.wait(min(1, remaining))
        store.flush(sample.pending, int(time.time()))
        connectivity.refresh.set()
        server.shutdown()
        inventory.close()
    store.db.close()


if __name__ == "__main__":
    main()
