"""Bounded live snapshots of interfaces, proxies, peers and connectivity."""

import http.client
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

import topology
from lanpulse_config import config
from lanpulse_plugins import RouterProvider
from sources import UNRESOLVED, byte_count, hostname, node_label, normalized_ip, read_mihomo

WINDOW = 120
SERVICE_PATTERN = re.compile(r"(?:router|firewall|mihomo|hostap|(?:^|-)ap$|tailscale|dnsmasq)", re.I)
COMMAND_ENV = {**os.environ, "LC_ALL": "C"}
PROBE_INTERVAL = 45
MANUAL_INTERVAL = 30
PEER_PING = re.compile(r" via (.+?) in (\d+(?:\.\d+)?)(µs|us|ms|s)\b")
PROTOCOL = re.compile(r"[A-Za-z][A-Za-z0-9 -]{0,19}")
LOCAL_TYPES = {"compatible", "direct", "pass", "passrule", "reject", "rejectdrop"}


def command(args, timeout):
    result = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=COMMAND_ENV, timeout=timeout, check=True
    )
    return result.stdout.decode("utf-8", errors="replace")


def interface_totals():
    totals = {}
    try:
        with Path("/proc/net/dev").open() as stream:
            for line in stream:
                name, sep, values = line.partition(":")
                name = name.strip()
                if sep and any(i["name"] == name for i in topology.current["interfaces"]):
                    counters = values.split()
                    totals[name] = int(counters[8]), int(counters[0])  # TX, RX
    except (OSError, ValueError, IndexError):
        pass
    return totals


def rates(up, down):
    return {"up": round(up), "down": round(down)}


class LiveTraffic:
    def __init__(self):
        self.points = deque(maxlen=WINDOW + 1)
        self.interfaces = {}
        self.previous = None

    def record(self, epoch, monotonic, mihomo):
        current = interface_totals()
        elapsed = monotonic - self.previous if self.previous is not None else 0
        point = {"at": epoch, "mihomo": mihomo}
        for name in current.keys() | self.interfaces.keys():
            old, new = self.interfaces.get(name), current.get(name)
            point[name] = None
            if old and new and elapsed > 0 and all(b >= a for a, b in zip(old, new)):
                point[name] = rates(*((b - a) / elapsed for a, b in zip(old, new)))
        self.interfaces, self.previous = current, monotonic
        self.points.append((monotonic, point))
        while self.points and monotonic - self.points[0][0] > WINDOW:
            self.points.popleft()
        return [item for _, item in self.points]


def nonnegative(value):
    try:
        return byte_count(value)
    except ValueError:
        return None


def subscription(info):
    if not isinstance(info, dict):
        return None
    up, down, total, expire = (
        nonnegative(info.get(key)) for key in ("Upload", "Download", "Total", "Expire")
    )
    used = up + down if up is not None and down is not None else None
    if not any(value is not None for value in (used, total, expire)):
        return None
    return {
        "used_bytes": used,
        "total_bytes": total or None,
        "remaining_bytes": max(0, total - used) if total and used is not None else None,
        "expires_at": expire if expire and expire < 253402300800 else None,
    }


def protocol(row):
    value = row.get("type")
    return value if isinstance(value, str) and PROTOCOL.fullmatch(value) else UNRESOLVED


def visible_proxies(proxies, providers):
    groups, nodes, plans = [], [], []
    entries = proxies.get("proxies", {})
    for entry in entries.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("all"), list) or entry.get("hidden"):
            continue
        label = node_label(entry.get("name"))
        if label != UNRESOLVED:
            groups.append(
                {
                    "name": label,
                    "protocol": protocol(entry),
                    "selected": node_label(entry.get("now")),
                    "members": len(entry["all"]),
                }
            )

    seen = set()

    def add_node(entry, provider):
        name = node_label(entry.get("name"))
        key = (provider, name)
        if key in seen:
            return
        seen.add(key)
        history = entry.get("history")
        sample = (
            history[-1] if isinstance(history, list) and history and isinstance(history[-1], dict) else {}
        )
        delay = nonnegative(sample.get("delay"))
        nodes.append(
            {
                "name": name,
                "provider": provider,
                "protocol": protocol(entry),
                "alive": entry["alive"] if type(entry.get("alive")) is bool else None,
                "delay_ms": delay if delay and delay <= 65535 else None,
            }
        )

    def is_node(row):
        return (
            isinstance(row, dict)
            and "all" not in row
            and not row.get("hidden")
            and protocol(row).lower() not in LOCAL_TYPES
        )

    for provider in providers.get("providers", {}).values():
        if not isinstance(provider, dict):
            continue
        name = node_label(provider.get("name"))
        rows = provider.get("proxies")
        rows = [row for row in rows if is_node(row)] if isinstance(rows, list) else []
        plan = subscription(provider.get("subscriptionInfo"))
        if rows or plan:
            plans.append({"name": name, "nodes": len(rows), "subscription": plan})
        for entry in rows:
            add_node(entry, name)
    provided = {row["name"] for row in nodes}
    for entry in entries.values():
        if is_node(entry) and node_label(entry.get("name")) not in provided:
            add_node(entry, None)
    groups.sort(key=lambda row: row["name"].casefold())
    plans.sort(key=lambda row: row["name"].casefold())
    nodes.sort(key=lambda row: (row["name"].casefold(), row["provider"] or ""))
    return {"groups": groups, "providers": plans, "nodes": nodes}


def proxy_snapshot():
    documents = {}
    for endpoint in ("proxies", "providers/proxies"):
        try:
            document = read_mihomo("/" + endpoint)
            key = endpoint.split("/")[0]
            if not isinstance(document.get(key), dict):
                raise ValueError("invalid proxy data")
            documents[endpoint] = document
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return {
        **visible_proxies(documents.get("proxies", {}), documents.get("providers/proxies", {})),
        "state": ("ok" if len(documents) == 2 else "partial" if documents else "unavailable"),
        "sampled_at": int(time.time()),
    }


def service_states():
    configured = os.getenv("LANPULSE_SERVICES", ",".join(config.services)).split(",")
    if configured != [""]:
        candidates = [n.removesuffix(".service") for n in configured if re.fullmatch(r"[\w@.-]+", n)]
    else:
        try:
            listing = command(
                [
                    "systemctl",
                    "list-units",
                    "--all",
                    "--type=service",
                    "--plain",
                    "--no-legend",
                    "--no-pager",
                ],
                3,
            )
        except (OSError, subprocess.SubprocessError):
            listing = ""
        candidates = [
            line.split()[0][:-8]
            for line in listing.splitlines()
            if line.split()
            and line.split()[0].endswith(".service")
            and SERVICE_PATTERN.search(line.split()[0][:-8])
            and "@" not in line.split()[0]
        ]
    states = dict.fromkeys(candidates, "unknown")
    if not states:
        return {}, {}
    try:
        raw = command(
            [
                "systemctl",
                "show",
                "-p",
                "Id",
                "-p",
                "LoadState",
                "-p",
                "ActiveState",
                *(name + ".service" for name in candidates),
            ],
            2,
        )
        for block in raw.strip().split("\n\n"):
            fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            name = fields.get("Id", "").removesuffix(".service")
            if name in states:
                state = fields.get("ActiveState")
                if fields.get("LoadState") == "not-found":
                    states[name] = "not-found"
                elif state in (
                    "active",
                    "inactive",
                    "activating",
                    "deactivating",
                    "failed",
                    "reloading",
                    "maintenance",
                    "refreshing",
                ):
                    states[name] = state
    except (OSError, subprocess.SubprocessError):
        pass
    return states, {name: name for name in states}


def host_snapshot(health, services, directory, service_units=None):
    try:
        load = list(os.getloadavg())
    except OSError:
        load = None
    try:
        disk = shutil.disk_usage(directory)
        disk = {"used_bytes": disk.used, "total_bytes": disk.total}
    except OSError:
        disk = None
    try:
        match = re.search(r"^VmRSS:\s+(\d+) kB", Path("/proc/self/status").read_text(), re.M)
        rss = int(match[1]) * 1024 if match else None
    except OSError:
        rss = None
    return {
        **health,
        "rss_bytes": rss,
        "load_averages": load,
        "disk": disk,
        "services": services,
        "service_units": service_units or {},
    }


def ping_peer(ip):
    try:
        text = command(["tailscale", "ping", "--c=1", "--timeout=1s", "--until-direct=false", ip], 2)
    except (OSError, subprocess.SubprocessError):
        return None
    match = PEER_PING.search(text)
    if not match:
        return None
    path, value, unit = match.groups()
    lower = path.lower()
    if lower.startswith("derp"):
        mode = "relay"
    elif "peer-relay" in lower or "peer relay" in lower:
        mode = "peer-relay"
    elif normalized_ip(path.rsplit(":", 1)[0].strip("[]")):
        mode = "direct"
    else:
        mode = "unknown"
    region = re.fullmatch(r"derp\(([a-z0-9-]+)\)", lower)
    return (
        mode,
        round(float(value) * {"µs": 0.001, "us": 0.001, "ms": 1, "s": 1000}[unit], 3),
        region[1] if region else None,
    )


class Tailnet:
    def __init__(self):
        self.attempts = {}

    @staticmethod
    def peer(item):
        if not isinstance(item, dict):
            return None
        ips = [ip for raw in item.get("TailscaleIPs") or [] if (ip := normalized_ip(raw))]
        if not ips:
            return None
        name = hostname(item.get("HostName")) or hostname(item.get("DNSName"))
        online = item.get("Online") is True
        mode = "idle" if online else "offline"
        if online and item.get("Active"):
            mode = (
                "peer-relay"
                if item.get("PeerRelay")
                else "direct"
                if item.get("CurAddr")
                else "relay"
                if item.get("Relay")
                else "idle"
            )
        return dict(
            name=name.split(".")[0] if name else ips[0],
            ips=ips,
            online=online,
            mode=mode,
            upload_bytes=nonnegative(item.get("TxBytes")),
            download_bytes=nonnegative(item.get("RxBytes")),
            os=node_label(item.get("OS")),
            exit_node=bool(item.get("ExitNode")),
            exit_node_option=bool(item.get("ExitNodeOption")),
            latency_ms=None,
            latency_at=None,
            derp=hostname(item.get("Relay")) if mode == "relay" else None,
        )

    def poll(self):
        try:
            data = json.loads(command(["tailscale", "status", "--json"], 3))
            raw_peers = data.get("Peer") or {}
            if not isinstance(raw_peers, dict):
                raise ValueError("invalid peers")
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            return {"state": "unavailable", "peers": []}

        peers = [peer for row in raw_peers.values() if (peer := self.peer(row))]
        online = [peer for peer in peers if peer["online"]]

        def measure(peer):
            result = ping_peer(peer["ips"][0])
            peer["latency_at"] = int(time.time())
            if result:
                mode, peer["latency_ms"], region = result
                if mode != "unknown":
                    peer["mode"] = mode
                    peer["derp"] = (region or peer["derp"]) if mode == "relay" else None

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(measure, online))
        self.attempts = {p["ips"][0]: p["latency_at"] or self.attempts.get(p["ips"][0]) for p in peers}
        for peer in peers:
            peer["latency_at"] = self.attempts[peer["ips"][0]]
        peers.sort(key=lambda row: (not row["online"], row["name"].casefold(), row["ips"][0]))
        return {
            "state": "ok",
            "sampled_at": int(time.time()),
            "self": self.peer(data.get("Self")),
            "peers": peers,
            "summary": tailnet_probe(peers),
        }


def https_probe(url, proxy=False):
    if not url:
        return {"ok": None, "latency_ms": None, "http_status": None, "disabled": True}
    target = urlsplit(url)
    host, path = target.hostname, target.path or "/"
    # Only local administrator settings can select the destination.
    conn = http.client.HTTPSConnection(
        "127.0.0.1" if proxy else host, config.proxy_port if proxy else 443, timeout=3
    )
    if proxy:
        conn.set_tunnel(host, port=443)
    started = time.monotonic()
    try:
        conn.request("GET", path, headers={"User-Agent": "LanPulse/3"})
        with conn.getresponse() as response:
            ok = response.status == 204 if path == "/generate_204" else 200 <= response.status < 400
            return {
                "ok": ok,
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
                "http_status": response.status,
            }
    except (OSError, http.client.HTTPException, ValueError):
        return {"ok": False, "latency_ms": None, "http_status": None}
    finally:
        conn.close()


def gateway_probe():
    # The systemd sandbox leaves the service without raw ICMP privileges.
    gateway = normalized_ip(topology.current["gateway"])
    if not gateway:
        return {"ok": None, "latency_ms": None, "http_status": None}
    conn = http.client.HTTPConnection(gateway, 80, timeout=2)
    started = time.monotonic()
    try:
        conn.request("GET", "/")
        with conn.getresponse() as response:
            return {
                "ok": True,
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
                "http_status": response.status,
            }
    except (OSError, http.client.HTTPException, ValueError):
        return {"ok": False, "latency_ms": None, "http_status": None}
    finally:
        conn.close()


def tailnet_probe(peers):
    online = [p for p in peers if p["online"]]
    delays = [p["latency_ms"] for p in online if p["latency_ms"] is not None]
    return {
        "ok": bool(delays) if online else None,
        "latency_ms": median(delays) if delays else None,
        "online": len(online),
        "total": len(peers),
        "measured": len(delays),
        "direct": sum(p["mode"] == "direct" for p in online),
        "relay": sum(p["mode"] in ("relay", "peer-relay") for p in online),
    }


class Connectivity:
    def __init__(self):
        self.snapshot = {}
        self.refresh = threading.Event()
        self.last_manual = None
        self.tailnet = {"state": "pending", "peers": []}

    def queue(self):
        # Only the single HTTP server thread calls this method.
        now = time.monotonic()
        if self.last_manual is not None and now - self.last_manual < MANUAL_INTERVAL:
            return max(1, MANUAL_INTERVAL - int(now - self.last_manual))
        self.last_manual = now
        self.refresh.set()
        return None

    def run(self, stopped):
        collector = Tailnet()
        while not stopped.is_set():
            self.refresh.clear()
            self.tailnet = collector.poll()
            peers = self.tailnet["peers"]
            if self.tailnet["state"] == "ok":
                members = [*peers, self.tailnet.get("self") or {}]
                topology.tail_addresses = frozenset(ip for member in members for ip in member.get("ips", ()))
            self.snapshot = {
                "tailnet": tailnet_probe(peers),
                "direct_cn": https_probe(config.direct_url),
                "proxy_global": https_probe(config.proxy_url, proxy=True),
                "rd16_gateway": gateway_probe(),
                "sampled_at": int(time.time()),
            }
            self.refresh.wait(PROBE_INTERVAL)


class Background:
    def __init__(self):
        self.proxies = {"state": "pending", "groups": [], "nodes": [], "providers": []}

        self.services = {}
        self.service_units = {}
        self.rd16 = {"state": "pending"}

    def run(self, stopped):
        while not stopped.is_set():
            topology.refresh()
            self.proxies = proxy_snapshot()
            self.services, self.service_units = service_states()
            stopped.wait(30)

    def run_router(self, stopped):
        router = RouterProvider()
        while not stopped.is_set():
            started = time.monotonic()
            self.rd16 = router.poll()
            while not stopped.is_set():
                self.settings.router_changed.clear()
                remaining = started + self.settings.interval - time.monotonic()
                if remaining <= 0:
                    break
                self.settings.router_changed.wait(min(1, remaining))
