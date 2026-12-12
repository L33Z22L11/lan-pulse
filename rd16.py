"""Optional Xiaomi RD16 telemetry. The password and session stay in this client."""

import hashlib
import json
import re
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

import topology
from lanpulse_config import config
from sources import OPENER, UNRESOLVED, node_label, normalized_ip, private_text

CONFIG = config.router_credentials
# Public firmware challenge salt, also shipped in the router's login page.
LOGIN_SALT = "a2ffa5c9be07488bbb04a3a47d3c5f6a"
MAC = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", re.I)


def read_config(path):
    try:
        data = private_text(path)
    except FileNotFoundError:
        return "unconfigured", "", None
    except PermissionError:
        return "config_permissions", "", None
    except (OSError, ValueError):
        return "config_error", "", None
    password, host = "", None
    for line in data.splitlines():
        key, _, value = line.partition("=")
        if key == "RD16_PASSWORD" and value:
            password = value
        if key == "RD16_HOST":
            host = normalized_ip(value.strip())
            if not host:
                return "config_error", "", None
    return ("configured" if password else "unconfigured"), password, host


def read_router(gateway, path, form=None):
    if not gateway:
        raise ValueError("no gateway")
    authority = f"[{gateway}]" if ":" in gateway else gateway
    request = Request(
        f"http://{authority}/cgi-bin/luci" + path,
        data=urlencode(form).encode() if form else None,
        headers={"Accept": "application/json"},
    )
    with OPENER.open(request, timeout=3) as response:
        raw = response.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise ValueError("RD16 response too large")
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("invalid RD16 response")
    return document


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def speed(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value < 2**53 else None


def measurements(*rows):
    result = {}
    for field, source in (
        ("up", "upspeed"),
        ("down", "downspeed"),
        ("upload_bytes", "upload"),
        ("download_bytes", "download"),
    ):
        for row in rows:
            value = row.get(source)
            if field.endswith("_bytes"):
                if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
                    value = int(value)
                value = value if type(value) is int and 0 <= value < 2**63 else None
            else:
                value = speed(value)
            if value is not None:
                result[field] = value
                break
    return {"up": None, "down": None, **result}


def uptime_seconds(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}(?:[.][0-9]{1,6})?", value):
        return int(float(value))
    return speed(value)


def parse_telemetry(status, devicelist):
    live = {}
    for entry in status.get("dev") or []:
        row = object_or_empty(entry)
        mac = row.get("mac")
        if isinstance(mac, str) and MAC.fullmatch(mac):
            live[mac.lower()] = row

    devices, offline_devices = [], []
    matched = set()
    for entry in devicelist.get("list") or []:
        row = object_or_empty(entry)
        mac = row.get("mac")
        if not isinstance(mac, str) or not MAC.fullmatch(mac) or mac.lower() in matched:
            continue
        matched.add(mac.lower())
        current = live.get(mac.lower(), {})
        ips = row.get("ip")
        ips = (
            [item for item in ips if isinstance(item, dict) and normalized_ip(item.get("ip"))]
            if isinstance(ips, list)
            else []
        )
        address = next((item for item in ips if str(item.get("active")) == "1"), ips[0] if ips else {})
        active = (
            str(row.get("online")) == "1"
            or bool(current)
            or bool(address and str(address.get("active")) == "1")
        )
        ip = (
            normalized_ip(address.get("ip"))
            or normalized_ip(current.get("ip"))
            or normalized_ip(row.get("ip"))
        )
        label = node_label(row.get("name") or row.get("oname") or current.get("devname"))
        if not active:
            offline_devices.append(
                {"name": label if label != UNRESOLVED else ip, "ip": ip, "mac": mac.lower()}
            )
            continue
        devices.append(
            {
                "name": label if label != UNRESOLVED else ip,
                "ip": ip,
                "mac": mac.lower(),
                **measurements(current, address, object_or_empty(row.get("statistics")), row),
            }
        )

        other = sorted({item["ip"] for item in ips if str(item.get("active")) == "1" and item["ip"] != ip})
        if other:
            devices[-1]["other_addresses"] = other

    for mac, row in live.items():
        if mac not in matched:
            ip = normalized_ip(row.get("ip"))
            label = node_label(row.get("devname"))
            devices.append(
                {"name": label if label != UNRESOLVED else ip, "ip": ip, "mac": mac, **measurements(row)}
            )

    devices.sort(key=lambda row: -((row["up"] or 0) + (row["down"] or 0)))
    return dict(
        state="ok",
        sampled_at=int(time.time()),
        wan=measurements(object_or_empty(status.get("wan"))),
        observed_at=time.time(),
        monotonic=time.monotonic(),
        uptime=uptime_seconds(status.get("upTime")),
        devices=devices,
        offline_devices=offline_devices,
    )


class Router:
    def __init__(self, path=CONFIG):
        self.path = path
        self.password = ""
        self.session = None
        self.retry_at = 0
        self.gateway = topology.current["gateway"]
        self.name = None
        self.info_due = 0

    def login(self):
        info = read_router(self.gateway, "/api/xqsystem/init_info")
        label = node_label(info.get("routername") or info.get("hardware"))
        self.name = label if label != UNRESOLVED else self.gateway
        digest = hashlib.sha256 if str(info.get("newEncryptMode")) == "1" else hashlib.sha1
        nonce = f"0_00:00:00:00:00:00_{int(time.time())}_{1000 + secrets.randbelow(9000)}"
        inner = digest((self.password + LOGIN_SALT).encode()).hexdigest()
        response = read_router(
            self.gateway,
            "/api/xqsystem/login",
            {
                "username": "admin",
                "password": digest((nonce + inner).encode()).hexdigest(),
                "logtype": "2",
                "nonce": nonce,
            },
        )
        token = response.get("token")
        if (
            str(response.get("code")) != "0"
            or not isinstance(token, str)
            or not re.fullmatch(r"[A-Za-z0-9._~-]{8,128}", token)
        ):
            self.retry_at = time.monotonic() + 120
            return False
        self.session = token
        return True

    def fetch(self, endpoint):
        try:
            result = read_router(self.gateway, f"/;stok={self.session}/api/misystem/{endpoint}")
        except HTTPError as error:
            if error.code in (301, 302, 303, 307, 308, 401, 403):
                self.session = None
            raise
        except (ValueError, UnicodeError):
            # Some firmware serves the login HTML with status 200 after expiry.
            self.session = None
            raise
        if str(result.get("code")) in ("401", "403"):
            self.session = None
        if str(result.get("code")) != "0":
            raise ValueError("RD16 rejected read")
        return result

    def poll(self):
        state, password, host = read_config(self.path)
        gateway = host or normalized_ip(topology.current["gateway"])
        if password != self.password or gateway != self.gateway:
            self.gateway, self.name, self.info_due = gateway, None, 0
            self.password, self.session, self.retry_at = password, None, 0
        if not password:
            if self.gateway and time.monotonic() >= self.info_due:
                self.info_due = time.monotonic() + 300
                try:
                    info = read_router(self.gateway, "/api/xqsystem/init_info")
                    label = node_label(info.get("routername") or info.get("hardware"))
                    self.name = label if label != UNRESOLVED else None
                except (OSError, ValueError, TypeError):
                    pass
            return {"state": state, **({"name": self.name} if self.name else {})}
        if time.monotonic() < self.retry_at:
            return {"state": "auth_failed"}
        try:
            if not self.session and not self.login():
                return {"state": "auth_failed"}
            return {**parse_telemetry(self.fetch("status"), self.fetch("devicelist")), "name": self.name}
        except (OSError, ValueError, TypeError):
            return {"state": "unavailable"}
