"""Household asset identity, local discovery and annotations. All times are Unix seconds."""

import json
import math
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from ipaddress import ip_address, ip_network
from itertools import groupby

import topology
from device_catalog import (
    defaults,
    identify,
    is_apple,
    platform_names,
    product_title,
    vendor_brand,
    vendor_name,
)
from device_names import FALLBACKS, NAME_ORDER, candidates, preferred, valid_name
from lanpulse_plugins import DiscoveryPlugins
from sources import ACCOUNTING_ZONE as ZONE
from sources import LEASES, UNRESOLVED, hostname, node_label, normalized_ip
from topology import ip_json
from traffic import add, volume

ULA = ip_network("fc00::/7")
ICONS = frozenset(
    "laptop smartphone tablet router server tv gamepad-2 headset speaker cpu lightbulb plug "
    "hard-drive wifi printer watch camera shield globe box monitor headphones".split()
)
CATEGORIES = ("主力电脑", "手机平板", "网络路由", "影音游戏", "智能家居", "其他")
FIELDS = {"custom_name": 64, "icon": 24, "category": 16, "note": 256}

PRIVATE_TEXT = re.compile(
    r"(?i)://|www\.|[?&=]|(?:[\w.-]+\.)+[a-z]{2,}/|"
    r"(?:passwd|password|secret|bearer|token|stok|apikey|api[_ -]?key|密码|口令|密钥|令牌|订阅链接)\s*[:：=\s]|"
    r"[a-z0-9_+/=-]{28,}|-----BEGIN|[\x00-\x1f\x7f]"
)


def normalize_mac(value):
    if not isinstance(value, str):
        return None
    raw = value.lower().replace("-", ":")
    if not re.fullmatch(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}", raw):
        return None
    return raw if int(raw[:2], 16) & 1 == 0 and raw != "00:00:00:00:00:00" else None


@lru_cache(maxsize=512)
def vendor_for(mac):
    key = normalize_mac(mac)
    if not key or int(key[:2], 16) & 2:
        return None
    return vendor_name(key.replace(":", "").upper())


def asset_ip(raw):
    ip = normalized_ip(raw)
    if not ip:
        return None
    addr = ip_address(ip)
    if addr.is_loopback or addr.is_multicast or addr.is_unspecified:
        return None
    if addr.version == 6:
        return ip if addr in ULA or addr.is_global or addr.is_link_local else None
    return (
        ip
        if not addr.is_global
        or ip in topology.tail_addresses
        or any(addr in n for _, _, n in topology.lans())
        else None
    )


def subnet_for(ip):
    if not ip:
        return ""
    addr = ip_address(ip)
    for _, _, network in topology.lans():
        if addr in network:
            return str(network)
    if ip in topology.tail_addresses:
        return "Tailscale"
    for iface in topology.current["interfaces"]:
        for a in iface["addresses"]:
            if addr in ip_network(a["network"]):
                return a["network"]
    return "其他"


def safe_name(value):
    label = node_label(value)
    return label if label != UNRESOLVED and not PRIVATE_TEXT.search(label) else ""


def validate_tags(tags):
    if not isinstance(tags, list) or len(tags) > 12:
        raise ValueError("invalid_tags")
    result = []
    for tag in tags:
        if not isinstance(tag, str) or not tag.isprintable() or PRIVATE_TEXT.search(tag):
            raise ValueError("invalid_tag")
        tag = tag.strip()
        if not tag or len(tag) > 32:
            raise ValueError("invalid_tag")
        if tag not in result:
            result.append(tag)
    return result


def validate_changes(changes):
    if not isinstance(changes, dict) or not changes or not changes.keys() <= FIELDS.keys():
        raise ValueError("invalid_fields")
    validated = {}
    for field, value in changes.items():
        if (
            not isinstance(value, str)
            or len(value) > FIELDS[field]
            or (value and not value.isprintable())
            or PRIVATE_TEXT.search(value)
        ):
            raise ValueError("invalid_value")
        value = value.strip()
        if (
            field == "icon"
            and value != "auto"
            and value not in ICONS
            or field == "category"
            and value not in CATEGORIES
        ):
            raise ValueError("invalid_value")
        validated[field] = value
    return validated


def leases(path=LEASES, epoch=None):
    epoch = time.time() if epoch is None else epoch
    result = []
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                fields = line.split()
                if len(fields) < 4 or not fields[0].isdecimal():
                    continue
                expiry = int(fields[0]) if len(fields[0]) < 14 else -1
                mac, ip = normalize_mac(fields[1]), asset_ip(fields[2])
                if ip and mac and (expiry == 0 or expiry > epoch):
                    result.append(
                        {"ip": ip, "mac": mac, "source": "DHCP", "name": safe_name(hostname(fields[3]))}
                    )
    except OSError:
        pass
    return result


def neighbors():
    found = []
    lans = {i["name"]: i for i in topology.current["interfaces"] if i["lan"]}
    for family in ("-4", "-6"):
        for item in ip_json([family, "neigh", "show"]):
            iface = lans.get(item.get("dev"))
            ip, mac = asset_ip(item.get("dst")), normalize_mac(item.get("lladdr"))
            if not iface or not ip or not mac:
                continue
            addr = ip_address(ip)
            if family != "-" + str(addr.version):
                continue
            networks = [ip_network(a["network"]) for a in iface["addresses"]]
            if addr.version == 4 and not any(addr in net for net in networks):
                continue
            states = set(item.get("state") or ())
            if states.intersection({"FAILED", "INCOMPLETE", "NOARP"}):
                continue
            subnet = next((str(n) for n in networks if n.version == 4), subnet_for(ip))
            row = dict(ip=ip, mac=mac, subnet=subnet, online="REACHABLE" in states)
            if addr.is_link_local:
                row["iface"] = iface["name"]
            found.append(row)
    return found


def scan_networks(stopped):
    """Ask only on-link clients for ARP. UDP fallback merely triggers kernel resolution."""
    hits, available = [], False
    arp_scan = shutil.which("arp-scan")
    for name, source, network in topology.lans():
        if stopped.is_set() or network.num_addresses > 1024:
            continue
        if arp_scan:
            try:
                result = subprocess.run(
                    [arp_scan, "--interface", name, "--retry=1", "--timeout=250", str(network)],
                    timeout=8,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    check=True,
                    text=True,
                )
                for line in result.stdout.splitlines():
                    fields = line.split()
                    if len(fields) >= 2 and asset_ip(fields[0]) and normalize_mac(fields[1]):
                        if ip_address(fields[0]) in network:
                            hits.append({"ip": fields[0], "mac": normalize_mac(fields[1]), "online": True})
                available = True
                continue
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind((source, 0))
                probe.setblocking(False)
                sent = False
                for offset, host in enumerate(network.hosts()):
                    if offset % 16 == 0 and stopped.wait(0.05):
                        return [], False
                    if str(host) != source:
                        try:
                            probe.sendto(b"", (str(host), 9))
                            sent = True
                        except OSError:
                            continue
                available = available or sent
        except OSError:
            continue
    if available:
        # Linux may take five seconds to transition an existing STALE neighbor through DELAY.
        stopped.wait(7)
    return hits, available


SCHEMA = """
CREATE TABLE IF NOT EXISTS device_tags (device_id TEXT PRIMARY KEY, tags TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_name_choice (
    device_id TEXT PRIMARY KEY, source TEXT NOT NULL, value TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS remote_devices (device_id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_events (
    id INTEGER PRIMARY KEY, device_id TEXT NOT NULL, kind TEXT NOT NULL,
    at INTEGER NOT NULL, old_ip TEXT, new_ip TEXT
);
CREATE INDEX IF NOT EXISTS device_event_history ON device_events(device_id,at DESC,id DESC);
CREATE INDEX IF NOT EXISTS device_event_time ON device_events(at DESC,id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS device_first_event ON device_events(device_id) WHERE kind='first_seen';
CREATE TABLE IF NOT EXISTS device_presence (
    device_id TEXT PRIMARY KEY, online INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_meta (
    device_id TEXT PRIMARY KEY, custom_name TEXT NOT NULL DEFAULT '', icon TEXT NOT NULL,
    category TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', vendor TEXT, last_ip TEXT,
    subnet TEXT NOT NULL DEFAULT '', first_seen INTEGER NOT NULL, last_seen INTEGER,
    updated_at INTEGER, original_name TEXT NOT NULL DEFAULT ''
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_names (
    device_id TEXT NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(device_id,source,name)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_service_ports (
    device_id TEXT NOT NULL, service TEXT NOT NULL, protocol TEXT NOT NULL,
    port INTEGER NOT NULL CHECK (port BETWEEN 1 AND 65535), origin TEXT NOT NULL, seen_at INTEGER NOT NULL,
    PRIMARY KEY(device_id, service, origin, protocol, port)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_link_local (
    mac TEXT NOT NULL, ip TEXT NOT NULL, iface TEXT NOT NULL, PRIMARY KEY(mac,ip,iface)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_icon_choice (device_id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS device_ip_owner (
    ip TEXT NOT NULL, at INTEGER NOT NULL, mac TEXT NOT NULL, PRIMARY KEY (ip, at)
) WITHOUT ROWID;
"""


class Inventory:
    def __init__(self, path):
        self.plugins = DiscoveryPlugins()
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA cache_size=-256")
        self.db.executescript(SCHEMA)
        self.tags = {key: json.loads(value) for key, value in self.db.execute("SELECT * FROM device_tags")}
        self.name_choices = {
            key: (source, value) for key, source, value in self.db.execute("SELECT * FROM device_name_choice")
        }
        self.remote_only = {r[0] for r in self.db.execute("SELECT device_id FROM remote_devices")}
        self.peer_rows = {}
        self.peer_platforms = {}
        self.last_tailnet = None
        self.priority = NAME_ORDER
        with self.db:
            self.db.execute("""INSERT OR IGNORE INTO device_events(device_id,kind,at,new_ip)
                             SELECT device_id,'first_seen',first_seen,NULL FROM device_meta""")
        self.presence = dict(self.db.execute("SELECT device_id,online FROM device_presence"))
        self.started_at = None
        self.meta = {r["device_id"]: dict(r) for r in self.db.execute("SELECT * FROM device_meta")}
        self.labels = defaultdict(lambda: defaultdict(set))
        for key, source, name in self.db.execute("SELECT * FROM device_names"):
            self.labels[key][source].add(name)
        self.link_local = defaultdict(set)
        for mac, ip, iface in self.db.execute("SELECT * FROM device_link_local"):
            self.link_local[mac].add((ip, iface))
        self.icon_choices = {r[0] for r in self.db.execute("SELECT device_id FROM device_icon_choice")}
        with self.db:
            for key, row in self.meta.items():
                if not row["vendor"] and (vendor := vendor_for(key)):
                    row["vendor"] = vendor
                    self.db.execute("UPDATE device_meta SET vendor=? WHERE device_id=?", (vendor, key))
        self.owners = defaultdict(list)
        for r in self.db.execute("SELECT ip,at,mac FROM device_ip_owner ORDER BY ip,at"):
            self.owners[r["ip"]].append((r["at"], r["mac"]))
        self.live = {}
        self.totals = {}
        self.history_at = None
        self.hints = []
        self.discovery = []
        self._port_snapshot = None
        self.ports = defaultdict(dict)
        for key, service, protocol, port, origin, at in self.db.execute(
            "SELECT device_id,service,protocol,port,origin,seen_at FROM device_service_ports"
        ):
            self.ports[key].setdefault((service, origin), []).append((protocol, port, at))
        self.confirmed = {}
        self.latest = ({}, [], 0)
        self.signal = threading.Event()
        self.last_request = None
        self.scan = {"state": "idle", "started_at": None, "finished_at": None, "found": 0}
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            self.signal.set()
            self.db.close()

    def _bind(self, ip, mac, at):
        history = self.owners[ip]
        if history and history[-1][1] == mac:
            return
        # Skip superseded observations following a clock correction.
        if history and at < history[-1][0]:
            return
        if history and at == history[-1][0]:
            history.pop()
        self.db.execute("INSERT OR REPLACE INTO device_ip_owner VALUES (?,?,?)", (ip, at, mac))
        history.append((at, mac))
        self.history_at = None

    def _remember(self, key, ip, name, first, seen, subnet=None):
        old = self.meta.get(key)
        name = safe_name(name) if name != ip else ""
        if old:
            row = {
                **old,
                "original_name": name or old["original_name"],
                "last_seen": max(old["last_seen"] or 0, seen or 0) or None,
                "first_seen": min(old["first_seen"], first),
            }
            if ip:
                row.update(last_ip=ip, subnet=subnet or subnet_for(ip))
            if not old["updated_at"] and old["icon"] == "box" and old["category"] == "其他":
                row["icon"], row["category"] = defaults(row["original_name"])
        else:
            icon, category = defaults(name)
            row = dict(
                device_id=key,
                custom_name="",
                icon=icon,
                category=category,
                note="",
                vendor=vendor_for(key),
                last_ip=ip,
                subnet=subnet or subnet_for(ip),
                first_seen=first,
                last_seen=seen,
                updated_at=None,
                original_name=name,
            )
        if row != old:
            self._save(row)
            if not old:
                self.event(key, "first_seen", first, None, ip)
            elif old["last_ip"] and ip and old["last_ip"] != ip:
                self.event(key, "ip_changed", seen or first, old["last_ip"], ip)
            if old and row["first_seen"] < old["first_seen"]:
                self.db.execute(
                    "UPDATE device_events SET at=? WHERE device_id=? AND kind='first_seen'",
                    (row["first_seen"], key),
                )
        return row

    def _save(self, row):
        self.db.execute(
            """
            INSERT INTO device_meta (device_id,custom_name,icon,category,note,vendor,last_ip,
                subnet,first_seen,last_seen,updated_at,original_name)
            VALUES (:device_id,:custom_name,:icon,:category,:note,:vendor,:last_ip,
                :subnet,:first_seen,:last_seen,:updated_at,:original_name)
            ON CONFLICT(device_id) DO UPDATE SET custom_name=excluded.custom_name,icon=excluded.icon,
                category=excluded.category,note=excluded.note,last_ip=excluded.last_ip,subnet=excluded.subnet,
                first_seen=excluded.first_seen,last_seen=excluded.last_seen,updated_at=excluded.updated_at,
                original_name=excluded.original_name
        """,
            row,
        )
        self.meta[row["device_id"]] = row

    def _promote(self, ip, mac):
        temporary = self.meta.get("ip:" + ip)
        if not temporary:
            return
        target = self.meta[mac]
        changed = {
            **target,
            "first_seen": min(temporary["first_seen"], target["first_seen"]),
            "last_seen": max(temporary["last_seen"] or 0, target["last_seen"] or 0) or None,
            "original_name": target["original_name"] or temporary["original_name"],
        }
        if (temporary["updated_at"] or 0) > (target["updated_at"] or 0):
            changed.update({k: temporary[k] for k in (*FIELDS, "updated_at")})
        if temporary["device_id"] in self.icon_choices and temporary["updated_at"] == changed["updated_at"]:
            self.db.execute("INSERT OR IGNORE INTO device_icon_choice VALUES (?)", (mac,))
            self.icon_choices.add(mac)
        self._save(changed)
        self.db.execute("DELETE FROM device_meta WHERE device_id=?", (temporary["device_id"],))
        old_key = temporary["device_id"]
        if old_key in self.tags:
            if mac not in self.tags or (temporary["updated_at"] or 0) > (target["updated_at"] or 0):
                self._set_tags(mac, self.tags[old_key])
            self._set_tags(old_key, None)
        if old_key in self.name_choices and (
            mac not in self.name_choices or (temporary["updated_at"] or 0) > (target["updated_at"] or 0)
        ):
            self._set_choice(mac, self.name_choices[old_key])
        self._set_choice(old_key, None)
        self._local_asset(old_key)
        for source, names in self.labels.pop(old_key, {}).items():
            for name in names:
                self._label(mac, source, name)
        self.db.execute("DELETE FROM device_names WHERE device_id=?", (old_key,))
        self.db.execute("DELETE FROM device_icon_choice WHERE device_id=?", (old_key,))
        self.icon_choices.discard(old_key)
        self.db.execute("DELETE FROM device_events WHERE device_id=? AND kind='first_seen'", (old_key,))
        self.db.execute("UPDATE device_events SET device_id=? WHERE device_id=?", (mac, old_key))
        self.db.execute(
            "UPDATE device_events SET at=? WHERE device_id=? AND kind='first_seen'",
            (changed["first_seen"], mac),
        )
        self.db.execute("DELETE FROM device_presence WHERE device_id=?", (old_key,))
        if self.presence.pop(old_key, False) and mac not in self.presence:
            self.presence[mac] = True
            self.db.execute("INSERT INTO device_presence VALUES (?,1)", (mac,))
        del self.meta[old_key]
        self.history_at = None

    def refresh(self, router, live_devices, epoch):
        with self.lock:
            self.latest = (router, live_devices, epoch)
            self._merge(epoch)

    def _save_ports(self, announcements, epoch):
        # A sweep replaces the ports for each service that announced an endpoint.
        # Silence retains the last observation and its original timestamp.
        for (key, service, origin), endpoints in announcements.items():
            if service not in self.labels[key].get("service", ()):
                continue
            values = [(proto, port, epoch) for proto, port in sorted(endpoints)]
            self.db.execute(
                "DELETE FROM device_service_ports WHERE device_id=? AND service=? AND origin=?",
                (key, service, origin),
            )
            self.db.executemany(
                "INSERT INTO device_service_ports VALUES (?,?,?,?,?,?)",
                ((key, service, proto, port, origin, at) for proto, port, at in values),
            )
            self.ports[key][service, origin] = values

    def _merge(self, epoch):
        router, proxies, sampled = self.latest
        new_scan = self._port_snapshot is not self.discovery
        announcements = defaultdict(set)
        observations = []
        if abs(epoch - sampled) <= 45:
            observations.extend(
                {**row, "seen": sampled, "proxy": True} for row in proxies if asset_ip(row.get("ip"))
            )
        observations.extend({**r, "discovered": True} for r in self.discovery)
        observations.extend(self.hints)
        router_at = router.get("sampled_at", 0)
        if router.get("state") == "ok" and abs(epoch - router_at) <= 45:
            for row in router.get("devices", []):
                observations.extend({"ip": ip, "mac": row["mac"]} for ip in row.get("other_addresses", []))
                observations.append({**row, "seen": router_at, "source": "路由器"})
        # Later and stronger sources win an IP conflict. Never merge two physical MACs.
        bindings = {}
        scoped = set()
        for row in observations:
            ip, mac = asset_ip(row.get("ip")), normalize_mac(row.get("mac"))
            if ip and ":" in ip and ip_address(ip).is_link_local and mac:
                if row.get("iface"):
                    scoped.add((mac, ip, row["iface"]))
            elif ip and mac and not row.get("discovered"):
                bindings[ip] = mac
        merged = {}
        for row in observations:
            ip, mac = asset_ip(row.get("ip")), normalize_mac(row.get("mac"))
            if not ip and not mac:
                continue
            if ip and not mac:
                mac = bindings.get(ip) or (self.owners[ip][-1][1] if self.owners[ip] else None)
            key = mac or "ip:" + ip
            record = merged.setdefault(
                key, {"name": "", "ip": None, "seen": None, "up": None, "down": None, "connections": 0}
            )
            if ip and mac and not ip_address(ip).is_link_local and mac != bindings.get(ip, mac):
                continue
            # Keep all address bindings, but prefer the current IPv4 for display.
            if ip and (not record["ip"] or ":" in record["ip"] or ":" not in ip):
                record["ip"] = ip
                record["subnet"] = row.get("subnet") or subnet_for(ip)
            name = safe_name(row.get("name"))
            if name and name != ip:
                src = row.get("source", "连接")
                record.setdefault("labels", set()).add((src, name))
                if new_scan and mac and src == "service" and row.get("discovered"):
                    protocol, port, origin = row.get("protocol"), row.get("port"), row.get("origin")
                    if (
                        type(port) is int
                        and 1 <= port <= 65535
                        and protocol in ("tcp", "udp")
                        and origin in ("mdns", "ssdp", "plugin")
                    ):
                        endpoints = announcements[key, name, origin]
                        if len(endpoints) < 32:
                            endpoints.add((protocol, port))
                if src not in ("service", "DNS-SD"):
                    record["name"] = name
            if row.get("seen") and 0 <= epoch - row["seen"] <= row.get("ttl", 60):
                record["seen"] = max(record["seen"] or 0, row["seen"])
                for field in ("up", "down", "connections"):
                    if row.get(field) is not None:
                        if row.get("proxy"):
                            record[field] = (record[field] or 0) + row[field]
                        else:
                            record[field] = row[field]
        with self.db:
            for mac, ip, iface in scoped:
                if (ip, iface) not in self.link_local[mac]:
                    self.link_local[mac].add((ip, iface))
                    self.db.execute(
                        "INSERT OR IGNORE INTO device_link_local VALUES (?,?,?)", (mac, ip, iface)
                    )
            # RD16 retains old DHCP clients. Seed their inventory records without
            # claiming IP ownership, moving an established asset, or marking it online.
            for row in router.get("offline_devices", []):
                key = normalize_mac(row.get("mac"))
                name = safe_name(row.get("name"))
                if key and name and name != row.get("ip"):
                    self._label(key, "路由器", name)
                if key and key not in self.meta and key not in merged:
                    self._remember(key, asset_ip(row.get("ip")), row.get("name"), epoch, None)
            for key, rec in merged.items():
                self._local_asset(key)
                for source, name in rec.get("labels", ()):
                    self._label(key, source, name)
                preferred = self._preferred(key) or rec["name"]
                self._remember(
                    key, rec["ip"], preferred, rec["seen"] or epoch, rec["seen"], rec.get("subnet")
                )
            if new_scan:
                self._save_ports(announcements, epoch)
                self._port_snapshot = self.discovery
            for ip, mac in bindings.items():
                first_owner = not self.owners[ip]
                self._bind(ip, mac, epoch)
                if first_owner or len(self.owners[ip]) == 1:
                    self._promote(ip, mac)
            if self.history_at is None or not 0 <= epoch - self.history_at < 30:
                self._read_totals(epoch)
            if self.started_at is None:
                self.started_at = epoch
            for key, meta in self.meta.items():
                if key in self.remote_only:
                    continue
                # Traffic history can make a peer visible in the device inventory.
                # Its exact tunnel IP follows the peer, even when there are no flows.
                if key.startswith("ip:") and key in self.peer_rows:
                    self._presence(key, bool(self.peer_rows[key]["online"]), epoch)
                    continue
                online = bool(merged.get(key, {}).get("seen"))
                previous = self.presence.get(key)
                if not online and previous and epoch - max(meta["last_seen"] or 0, self.started_at) < 60:
                    continue
                self._presence(key, online, epoch)
        self.live = merged

    def _presence(self, key, online, epoch):
        previous = self.presence.get(key)
        if online != previous:
            if online or previous:
                self.event(key, "online" if online else "offline", epoch, None, self.meta[key]["last_ip"])
            self.presence[key] = online
            self.db.execute("INSERT OR REPLACE INTO device_presence VALUES (?,?)", (key, online))

    def event(self, key, kind, at, old_ip, new_ip):
        self.db.execute(
            "INSERT INTO device_events(device_id,kind,at,old_ip,new_ip) VALUES (?,?,?,?,?)",
            (key, kind, at, old_ip, new_ip),
        )

    def events(self, params):
        conditions, args = [], []
        if params.keys() - {"device_id", "kind"}:
            raise ValueError("invalid filter")
        for field, value in params.items():
            if field == "kind" and value not in ("first_seen", "online", "offline", "ip_changed"):
                raise ValueError("invalid kind")
            conditions.append(field + "=?")
            args.append(value)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM device_events" + where + " ORDER BY at DESC,id DESC LIMIT 100", args
            )
            return {"events": [{**dict(r), "name": self.display_name(r["device_id"])} for r in rows]}

    @staticmethod
    def _hour_owner(owners, ip, hour):
        bindings = owners.get(ip)
        if not bindings:
            return "ip:" + ip
        start = hour * 3600
        i = bisect_right(bindings, (start, "\uffff"))
        # Older legacy IP buckets have no identity record. A first known owner is
        # the best available match; never assign a changeover hour to either MAC.
        following = max(i, 1)
        if following < len(bindings) and bindings[following][0] < start + 3600:
            return "ip:" + ip
        return bindings[max(0, i - 1)][1]

    def device_hours(self, db, owners, first, last):
        """Prefer the router observation for each MAC/hour, retaining proxy-only assets."""
        identifiers = {}
        rows = db.execute(
            """SELECT hour,kind,label,up,down FROM traffic WHERE hour BETWEEN ? AND ?
                           AND kind IN ('device','rd16_device') ORDER BY hour""",
            (first, last),
        )
        for hour, batch in groupby(rows, key=lambda row: row[0]):
            router, proxy = {}, {}
            for _, kind, label, up, down in batch:
                slot = kind, label
                if slot not in identifiers:
                    identifiers[slot] = normalize_mac(label) if kind == "rd16_device" else asset_ip(label)
                identifier = identifiers[slot]
                if identifier:
                    if kind == "rd16_device":
                        add(router, identifier, up, down)
                    else:
                        add(proxy, self._hour_owner(owners, identifier, hour), up, down)
            yield hour, router, proxy

    def _read_totals(self, epoch):
        midnight = datetime.fromtimestamp(epoch, ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        starts = [int((midnight - timedelta(days=n)).timestamp()) // 3600 for n in (0, 6, 29)]
        totals = defaultdict(lambda: [[0, 0] for _ in starts])
        evidence = {}
        for hour, router, proxy in self.device_hours(self.db, self.owners, starts[-1], epoch // 3600):
            for key, (up, down) in {**proxy, **router}.items():
                evidence.setdefault(key, [hour * 3600, hour * 3600])[1] = hour * 3600
                for i, start in enumerate(starts):
                    if hour >= start:
                        totals[key][i][0] += up
                        totals[key][i][1] += down
        for key, (first, last) in evidence.items():
            old = self.meta.get(key)
            if old is None or first < old["first_seen"] or last > (old["last_seen"] or 0):
                self._remember(key, key[3:] if key.startswith("ip:") else None, "", first, last)
        self.totals, self.history_at = totals, epoch

    def _label(self, key, source, name):
        labels = self.labels[key][source]
        if name not in labels and len(labels) < 32:
            self.db.execute("INSERT OR IGNORE INTO device_names VALUES (?,?,?)", (key, source, name))
            labels.add(name)

    def _candidates(self, key, meta):
        fields = {
            "custom_name": ("备注名", meta.get("custom_name")),
            "oui": ("OUI", meta.get("vendor")),
            "ip": ("IP", meta.get("last_ip")),
            "mac": ("MAC", normalize_mac(key)),
        }
        labels = self.labels[key]
        if not labels and valid_name(meta.get("original_name")):
            labels = {"主机名": {meta["original_name"]}}
        return candidates(labels, self.priority, fields)

    def _name_options(self, key, meta):
        for _, source, name in self._candidates(key, meta):
            yield source, name

    def _is_apple(self, key, meta):
        return is_apple(meta.get("vendor"), self.labels[key], self.peer_rows.get(key, {}).get("os") or "")

    def _preferred(self, key):
        meta = self.meta.get(key, {})
        names = [c for c in self._candidates(key, meta) if c[0] not in FALLBACKS and c[0] != "custom_name"]
        result = product_title(preferred(names, self._is_apple(key, meta)), self.labels[key])
        return result[1] if result else ""

    def identity(self, key):
        meta = self.meta.get(key, {})
        if meta.get("custom_name"):
            return "备注名", meta["custom_name"]
        choice = self.name_choices.get(key)
        if choice and choice in self._name_options(key, meta):
            return choice
        names = []
        fallback = None
        apple = self._is_apple(key, meta)
        for group, source, value in self._candidates(key, meta):
            if group in FALLBACKS:
                if not fallback:
                    fallback = (source, value)
            elif not fallback or (apple and group == "bonjour"):
                names.append((group, source, value))
        result = product_title(preferred(names, apple), self.labels[key])
        if result:
            return result
        source, value = fallback or ("标识", key.removeprefix("ip:"))
        if source == "OUI":
            address = meta["last_ip"] or key
            value = vendor_brand(value) + " · " + address.rsplit(".", 1)[-1].rsplit(":", 1)[-1]
        return source, value

    def display_name(self, key):
        return self.identity(key)[1]

    def _set_choice(self, key, choice):
        if choice:
            self.db.execute("INSERT OR REPLACE INTO device_name_choice VALUES (?,?,?)", (key, *choice))
            self.name_choices[key] = choice
        else:
            self.db.execute("DELETE FROM device_name_choice WHERE device_id=?", (key,))
            self.name_choices.pop(key, None)

    def _local_asset(self, key):
        if key in self.remote_only:
            self.db.execute("DELETE FROM remote_devices WHERE device_id=?", (key,))
            self.remote_only.remove(key)

    def sync_peers(self, snapshot):
        if snapshot is self.last_tailnet:
            return
        with self.lock, self.db:
            self.last_tailnet = snapshot
            self.peer_rows = {}
            self.peer_platforms = {}
            if snapshot.get("state") != "ok":
                return
            at = snapshot["sampled_at"]
            for peer in [*snapshot["peers"], snapshot.get("self")]:
                if not peer or not peer.get("ips"):
                    continue
                ip = peer["ips"][0]
                owners = self.owners.get(ip)
                key = owners[-1][1] if owners else "ip:" + ip
                if peer is snapshot.get("self"):
                    local = next(
                        (i.get("mac") for i in topology.current["interfaces"] if i["role"] == "uplink"), None
                    )
                    if local in self.meta:
                        key = local
                self.peer_rows[key] = peer
                if key not in self.meta:
                    self.remote_only.add(key)
                    self.db.execute("INSERT OR IGNORE INTO remote_devices VALUES (?)", (key,))
                if key in self.remote_only or key == "ip:" + ip:
                    self._remember(key, ip, peer["name"], at, at if peer["online"] else None, "Tailscale")
                    if key not in self.remote_only:
                        self._presence(key, bool(peer["online"]), at)
                name = safe_name(peer["name"])
                if name and name != ip:
                    self._label(key, "Tailscale", name)
                    host = name.casefold().removesuffix(".local")
                    if host in self.peer_platforms:
                        self.peer_platforms[host] = None
                    elif len(host) >= 5:
                        self.peer_platforms[host] = platform_names.get((peer.get("os") or "").casefold())

    def _platform_hint(self, names):
        # Matching hostnames may suggest an OS, but never join identities or traffic.
        matches = {
            platform
            for source in ("NetBIOS", ".local", "DHCP")
            for name in names.get(source, ())
            if (platform := self.peer_platforms.get(name.casefold().removesuffix(".local")))
        }
        return next(iter(matches)) if len(matches) == 1 else None

    def _auto_icon(self, key):
        meta = self.meta[key]
        return key not in self.icon_choices and not (meta["updated_at"] and meta["icon"] != "box")

    def _appearance(self, key):
        meta = self.meta[key]
        names = self.labels[key]
        peer = self.peer_rows.get(key, {})
        original = self._preferred(key) or meta["original_name"]
        services = names.get("service", ())
        icon = meta["icon"]
        automatic = self._auto_icon(key)
        if automatic:
            icon, _ = defaults(" ".join(filter(None, [original, *names.get("型号", ())])))
            if icon == "box" and meta["last_ip"] == topology.current["gateway"]:
                icon = "router"
            elif icon == "box" and any(
                meta["last_ip"] == a["ip"] for i in topology.current["interfaces"] for a in i["addresses"]
            ):
                icon = "server"
        reported_os = peer.get("os") or (sys.platform if names.get("本机") else "")
        info = identify(
            meta["vendor"], names, icon, reported_os, None if reported_os else self._platform_hint(names)
        )
        platform = info.platform
        if automatic and info.product_name:
            inferred, _ = defaults(info.product_name)
            if inferred != "box":
                icon = inferred
        if automatic and icon == "box":
            icon = {
                "Android": "smartphone",
                "iOS": "smartphone",
                "iPadOS": "tablet",
                "watchOS": "watch",
                "tvOS": "tv",
                "audioOS": "speaker",
                "macOS": "monitor",
                "Windows": "monitor",
            }.get(platform, "box")
            if icon == "box":
                icon, _ = defaults(" ".join(filter(None, [*services, meta["vendor"]])))
            if icon == "box" and (platform == "Linux" or "NetBIOS" in names):
                icon = "monitor"
        return original, icon, info

    def _device(self, key):
        meta = self.meta[key]
        rec = self.live.get(key, {})
        today, week, month = self.totals.get(key, ((0, 0),) * 3)
        names = dict(self.labels[key])
        if meta["vendor"]:
            names["OUI"] = {meta["vendor"]}
        if "型号" in names:
            names["型号"] = {n for n in names["型号"] if not re.fullmatch(r"[0-9](?:,[0-9])+", n)}
        services = sorted(names.get("service", ()))
        original, icon, info = self._appearance(key)
        addresses = [ip for ip, history in self.owners.items() if history and history[-1][1] == key]
        scoped = self.link_local[key]
        addresses = [ip for ip in addresses if not (scoped and ip_address(ip).is_link_local)]
        if not addresses and not scoped and meta["last_ip"]:
            addresses = [meta["last_ip"]]
        peer = self.peer_rows.get(key, {})
        addresses = list(dict.fromkeys([*addresses, *peer.get("ips", ())]))

        def scope(ip):
            addr = ip_address(ip)
            return (
                "IPv4"
                if addr.version == 4
                else "链路本地"
                if addr.is_link_local
                else "ULA"
                if addr in ULA
                else "GUA"
            )

        suffix = (meta["last_ip"] or key).rsplit(".", 1)[-1].rsplit(":", 1)[-1]
        fallback = (vendor_brand(meta["vendor"]) or "设备") + " · " + suffix
        name_source, name = self.identity(key)
        choice = self.name_choices.get(key)
        return {
            **meta,
            **info._asdict(),
            "tags": self.tags.get(key, [meta["category"]] if meta["category"] != "其他" else []),
            "name_source": name_source,
            "auto_name_policy": "apple_bonjour" if self._is_apple(key, meta) else "global",
            "name_choice": {"source": choice[0], "value": choice[1]} if choice else None,
            "name_options": [{"source": s, "value": v} for s, v in self._name_options(key, meta)],
            "icon": icon,
            "auto_icon": self._auto_icon(key),
            "original_name": original,
            "fallback_name": fallback,
            "subnet": "Tailscale" if meta["last_ip"] in topology.tail_addresses else meta["subnet"],
            "names": {src: sorted(values) for src, values in names.items() if src != "service" and values},
            "addresses": [{"ip": ip, "kind": scope(ip)} for ip in sorted(addresses)]
            + [{"ip": ip, "kind": "链路本地", "iface": iface} for ip, iface in sorted(scoped)],
            "access": next(
                (
                    i["name"]
                    for i in topology.current["interfaces"]
                    if any(a["network"] == meta["subnet"] for a in i["addresses"])
                ),
                "Tailscale"
                if meta["last_ip"] in topology.tail_addresses or meta["subnet"] == "Tailscale"
                else "其他",
            ),
            "services": services,
            "service_ports": [
                dict(service=service, protocol=protocol, port=port, origin=origin, seen_at=at)
                for (service, origin), endpoints in sorted(self.ports.get(key, {}).items())
                for protocol, port, at in endpoints
            ],
            "mac": normalize_mac(key),
            "ip": meta["last_ip"],
            "name": name,
            "online": bool(peer.get("online"))
            if key in self.remote_only or (peer and key.startswith("ip:"))
            else bool(self.presence.get(key)),
            "up": rec.get("up"),
            "down": rec.get("down"),
            "connections": rec.get("connections", 0),
            "today_bytes": sum(today),
            "today_traffic": volume(today),
            "week_traffic": volume(week),
            "month_traffic": volume(month),
            "week_bytes": sum(week),
            "month_bytes": sum(month),
        }

    def payload(self):
        with self.lock:
            rows = [self._device(key) for key in self.meta if key not in self.remote_only]
            rows.sort(key=lambda d: (not d["online"], -((d["up"] or 0) + (d["down"] or 0)), d["name"]))
            return {
                "devices": rows,
                "remote_devices": [self._device(k) for k in sorted(self.remote_only)],
                "scan": {**self.scan, "retry_after_seconds": self._cooldown()},
            }

    def _set_tags(self, key, tags):
        if tags is None:
            self.db.execute("DELETE FROM device_tags WHERE device_id=?", (key,))
            self.tags.pop(key, None)
        else:
            self.db.execute("INSERT OR REPLACE INTO device_tags VALUES (?,?)", (key, json.dumps(tags)))
            self.tags[key] = tags

    def update(self, key, changes):
        if not isinstance(changes, dict) or not changes:
            raise ValueError("invalid_fields")
        changes = dict(changes)
        edit_tags = "tags" in changes
        tags = changes.pop("tags", None)
        if edit_tags and tags is not None:
            tags = validate_tags(tags)
        choose = "name_choice" in changes
        selection = changes.pop("name_choice", None)
        changes = validate_changes(changes) if changes else {}
        with self.lock, self.db:
            if key not in self.meta:
                raise KeyError("unknown_device")
            if choose:
                choice = None
                if selection is not None:
                    if not isinstance(selection, dict) or set(selection) != {"source", "value"}:
                        raise ValueError("invalid name choice")
                    choice = (selection["source"], selection["value"])
                    if choice not in self._name_options(key, {**self.meta[key], **changes}):
                        raise ValueError("unknown name choice")
                self._set_choice(key, choice)
            elif "custom_name" in changes and self.name_choices.get(key, (None,))[0] == "备注名":
                value = changes["custom_name"]
                self._set_choice(key, ("备注名", value) if valid_name(value) else None)
            if edit_tags:
                self._set_tags(key, tags)
            if changes.get("icon") == "auto":
                self.icon_choices.discard(key)
                self.db.execute("DELETE FROM device_icon_choice WHERE device_id=?", (key,))
                changes["icon"] = "box"
            elif "icon" in changes:
                self.icon_choices.add(key)
                self.db.execute("INSERT OR IGNORE INTO device_icon_choice VALUES (?)", (key,))
            elif self._auto_icon(key):
                # An annotation must not freeze the previously inferred icon.
                changes["icon"] = "box"
            self._save({**self.meta[key], **changes, "updated_at": int(time.time())})
            return self._device(key)

    def decorate(self, rows, name_key="device"):
        result = []
        with self.lock:
            for row in rows:
                ip = asset_ip(row.get("ip") or next(iter(row.get("ips", ())), None))
                key = normalize_mac(row.get("mac"))
                if not key and ip:
                    owners = self.owners.get(ip)
                    key = owners[-1][1] if owners else "ip:" + ip
                if row.get("ips"):
                    key = next((k for k, p in self.peer_rows.items() if p["ips"][0] == row["ips"][0]), key)
                meta = self.meta.get(key)
                if meta:
                    name_source, name = self.identity(key)
                    _, icon, _ = self._appearance(key)
                    result.append(
                        {
                            **row,
                            "device_id": key,
                            "icon": icon,
                            "custom_name": meta["custom_name"],
                            "name_source": name_source,
                            name_key: name,
                        }
                    )
                else:
                    result.append(dict(row))
        return result

    def _cooldown(self):
        if self.last_request is None:
            return 0
        return max(0, math.ceil(30 - (time.monotonic() - self.last_request)))

    def queue(self):
        with self.lock:
            retry = self._cooldown()
            if retry:
                return retry
            self.last_request = time.monotonic()
            if self.scan["state"] != "running":
                self.scan["state"] = "queued"
                self.signal.set()
            return None

    def _read_hints(self, hits, epoch, completed):
        lease_rows, kernel = leases(epoch=epoch), neighbors()
        current = {r["ip"]: r["mac"] for r in lease_rows}
        current.update({r["ip"]: r["mac"] for r in kernel if r.get("online")})
        if completed:
            self.confirmed.clear()
        else:
            self.confirmed = {
                ip: r
                for ip, r in self.confirmed.items()
                if 0 <= epoch - r["seen"] <= 330 and current.get(ip, r["mac"]) == r["mac"]
            }
        for row in [*kernel, *hits]:
            if row.get("online"):
                self.confirmed[row["ip"]] = {**row, "seen": epoch, "ttl": 330}
        local = []
        for iface in topology.current["interfaces"]:
            mac = normalize_mac(iface.get("mac"))
            if mac and iface["lan"]:
                primary = next((a["network"] for a in iface["addresses"] if ":" not in a["ip"]), None)
                for a in iface["addresses"]:
                    local.append(
                        dict(
                            ip=a["ip"],
                            mac=mac,
                            iface=iface["name"],
                            subnet=primary or a["network"],
                            source="本机",
                            name=topology.current["hostname"],
                            seen=epoch,
                        )
                    )
        return [*kernel, *lease_rows, *self.confirmed.values(), *local]

    def run(self, stopped):
        next_scan = 0
        # Passive lease and kernel updates continue between five-minute sweeps.
        while not stopped.is_set():
            with self.lock:
                if self.closed:
                    return
                scan = time.monotonic() >= next_scan or self.signal.is_set()
                self.signal.clear()
                if scan:
                    self.scan.update(state="running", started_at=int(time.time()))
            hits, available = scan_networks(stopped) if scan else ([], False)
            epoch = int(time.time())
            hints = self._read_hints(hits, epoch, available)
            if scan:
                router = self.latest[0]
                identified, provider_status = self.plugins.collect(
                    [*router.get("devices", []), *hints], stopped
                )
            with self.lock:
                if scan:
                    self.discovery = identified
                    self.scan["providers"] = provider_status
                if stopped.is_set() or self.closed:
                    return
                self.hints = hints
                self._merge(epoch)
                if scan:
                    found = len({r["mac"] for r in hints if r.get("seen")})
                    self.scan.update(
                        state="done" if available else "unavailable", finished_at=epoch, found=found
                    )
                    next_scan = time.monotonic() + 300
            self.signal.wait(15)
