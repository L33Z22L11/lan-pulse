"""Read-only Linux network topology, refreshed by the telemetry worker."""

import json
import os
import re
import socket
import subprocess
from ipaddress import ip_interface, ip_network
from pathlib import Path

from lanpulse_config import config


def ip_json(args):
    try:
        result = subprocess.run(["ip", "-j", *args], capture_output=True, timeout=3, check=True)
        rows = json.loads(result.stdout)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def discover():
    routes = sorted(ip_json(["-4", "route", "show", "default"]), key=lambda r: r.get("metric", 0))
    default = next((r for r in routes if r.get("gateway")), {})
    allowed = set(os.environ.get("LANPULSE_INTERFACES", ",".join(config.interfaces)).split(","))
    interfaces = []
    for row in ip_json(["-d", "addr", "show", "up"]):
        name, flags = row.get("ifname", ""), row.get("flags", [])
        if (
            "LOOPBACK" in flags
            or not re.fullmatch(r"[\w.-]{1,15}", name)
            or (allowed != {""} and name not in allowed)
        ):
            continue
        addresses = []
        for a in row.get("addr_info", []):
            try:
                addr = ip_interface(f"{a['local']}/{a['prefixlen']}")
                addresses.append({"ip": str(addr.ip), "network": str(addr.network)})
            except (KeyError, ValueError):
                continue
        vpn = "POINTOPOINT" in flags or row.get("linkinfo", {}).get("info_kind") in ("tun", "wireguard")
        wireless = (
            Path("/sys/class/net", name, "phy80211").exists()
            or Path("/sys/class/net", name, "wireless").exists()
        )
        role = "vpn" if vpn else "uplink" if name == default.get("dev") else "wireless" if wireless else "lan"
        if addresses:
            interfaces.append(
                dict(
                    name=name,
                    role=role,
                    mac=row.get("address"),
                    addresses=addresses,
                    lan=not vpn and "BROADCAST" in flags,
                )
            )
    return dict(
        hostname=socket.gethostname(),
        gateway=os.getenv("LANPULSE_GATEWAY") or config.gateway or default.get("gateway"),
        uplink=default.get("dev"),
        interfaces=interfaces,
    )


current = discover()
tail_addresses = frozenset()


def refresh():
    global current
    current = discover()


def lans():
    selected = set(os.environ.get("LANPULSE_NETWORKS", ",".join(config.networks)).split(","))
    return [
        (i["name"], a["ip"], ip_network(a["network"]))
        for i in current["interfaces"]
        if i["lan"]
        for a in i["addresses"]
        if ":" not in a["ip"] and (selected == {""} or a["network"] in selected)
    ]
