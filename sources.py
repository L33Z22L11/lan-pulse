"""Shared input limits and sanitization for the local monitor."""

import json
import os
import re
import stat
import urllib.request
from ipaddress import ip_address
from zoneinfo import ZoneInfo

from lanpulse_config import config

ACCOUNTING_ZONE = ZoneInfo(os.getenv("LANPULSE_TIMEZONE", config.timezone))
MIHOMO = config.mihomo_url.rstrip("/")
MAX_RESPONSE = 8 * 1024 * 1024
LEASES = config.leases
UNRESOLVED = "unknown"
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
# Node names may be display labels, never copy endpoint URLs or credential-like strings.
UNSAFE_NODE = re.compile(r"[:/@?#&=\\]|[A-Za-z0-9_-]{24,}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, newurl):
        return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def private_text(path):
    """Read only a small private file owned by the current user, never a symlink."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.getuid()
        ):
            raise PermissionError("Private file must be owned by this user with mode 0600")
        data = stream.read(4097)
    if len(data) > 4096:
        raise ValueError("Private file is too large")
    return data.decode("utf-8")


def read_mihomo(endpoint):
    request = urllib.request.Request(MIHOMO + endpoint, headers={"Accept": "application/json"})
    if config.mihomo_secret_file:
        secret = private_text(config.mihomo_secret_file).rstrip("\n\r")
        if not secret or not secret.isascii() or not secret.isprintable():
            raise ValueError("Invalid controller credential file")
        request.add_unredirected_header("Authorization", "Bearer " + secret)
    with OPENER.open(request, timeout=2) as response:
        data = (
            response.readline(MAX_RESPONSE + 1) if endpoint == "/traffic" else response.read(MAX_RESPONSE + 1)
        )
    if len(data) > MAX_RESPONSE:
        raise ValueError("Mihomo response too large")
    return json.loads(data)


def byte_count(value):
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise ValueError("invalid byte counter")
    return value


def normalized_ip(value):
    if not isinstance(value, str) or "%" in value:
        return None
    try:
        return str(ip_address(value))
    except ValueError:
        return None


def hostname(value):
    if not isinstance(value, str):
        return None
    value = value.lower().removesuffix(".")
    if 0 < len(value) <= 253 and all(DNS_LABEL.fullmatch(part) for part in value.split(".")):
        return value
    return None


def node_label(value):
    if not isinstance(value, str):
        return UNRESOLVED
    value = value.strip()
    if (
        not 0 < len(value) <= 80
        or not value.isprintable()
        or UNSAFE_NODE.search(value)
        or re.search(r"(?i)\b(?:bearer|password|passwd|token|stok|secret|api[_-]?key)\s+\S", value)
    ):
        return UNRESOLVED
    return value


def lease_names():
    names = {}
    try:
        with LEASES.open(encoding="utf-8", errors="replace") as leases:
            for line in leases:
                parts = line.split()
                if len(parts) >= 4:
                    ip, name = normalized_ip(parts[2]), hostname(parts[3])
                    if ip and name:
                        names[ip] = name
    except OSError:
        pass
    return names
