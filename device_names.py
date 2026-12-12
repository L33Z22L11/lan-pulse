"""Select device names from observations, independent of the spelling of service IDs."""

import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

from sources import UNRESOLVED, normalized_ip

SOURCE_GROUPS = {
    "custom_name": (),
    "bonjour": ("Bonjour", "bonjour", "DNS-SD", ".local"),
    "router": ("路由器", "router"),
    "dhcp": ("DHCP", "dhcp"),
    "hostname": ("本机", "Tailscale", "hostname", "连接"),
    "netbios": ("NetBIOS", "netbios"),
    "upnp": ("UPnP", "upnp"),
    "ptr": ("PTR", "ptr"),
    "model": ("型号",),
    "oui": (),
    "ip": (),
    "mac": (),
}
NAME_ORDER = tuple(SOURCE_GROUPS)
GROUPS = {source: group for group, sources in SOURCE_GROUPS.items() for source in sources}
FALLBACKS = {"oui", "ip", "mac"}
DNS_SOURCES = {"PTR", "ptr", ".local"}


def priority_order(values):
    """Upgrade old settings in memory, preserving the user's relative order."""
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("invalid priority")
    values = list(values)
    if "model" not in values and "oui" in values:
        values.insert(values.index("oui"), "model")
    if len(values) != len(NAME_ORDER) or set(values) != set(NAME_ORDER):
        raise ValueError("invalid priority")
    return tuple(values)


@lru_cache(maxsize=512)
def valid_name(value):
    # These are wire/data types, not a list of vendor-specific hostnames.
    return bool(
        value
        and value.casefold() != UNRESOLVED
        and value.rstrip(".").casefold().rsplit(".", 1)[-1] != "localhost"
        and any(c.isalnum() for c in value)
        and not normalized_ip(value)
        and not re.fullmatch(r"(?:[0-9a-f]{2}[:-]?){6}", value, re.I)
    )


def usable(source, value):
    if source in ("备注名", "IP", "MAC"):
        return bool(value)
    if source == "型号" and re.fullmatch(r"[0-9](?:,[0-9])+", value):
        return False
    return valid_name(value)


def candidates(labels, priority, fields):
    """Include original observations for explicit choices and the detail view."""
    for group in priority:
        if group in fields:
            source, value = fields[group]
            if usable(source, value):
                yield group, source, value
            continue
        sources = SOURCE_GROUPS[group]
        if group == "hostname":
            sources += tuple(sorted(labels.keys() - GROUPS.keys() - {"service", "OUI"}))
        for source in sources:
            for value in sorted(labels.get(source, ()), key=lambda v: (len(v), v)):
                if usable(source, value):
                    yield group, source, value


def host_part(source, name):
    return name.partition(".")[0] if source in DNS_SOURCES else name


@lru_cache(maxsize=512)
def signature(source, value):
    """Compare host labels only. Never use this key to merge addresses or devices."""
    text = unicodedata.normalize("NFKC", host_part(source, value)).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def preferred(observations, apple=False):
    """Choose a title by provenance, agreement and the configured source order."""
    votes = defaultdict(set)
    hosts = set()
    instances = set()
    for group, source, name in observations:
        key = signature(source, name)
        if source == "DNS-SD":
            instances.add(key)
        # A connection label is copied from a lease or peer. It cannot cast another vote.
        if group == "model" or source in ("连接", "DNS-SD"):
            continue
        if source not in ("Bonjour", "bonjour"):
            hosts.add(key)
        votes[key].add(group if source in GROUPS else source)

    eligible = []
    for index, (group, source, name) in enumerate(observations):
        key = signature(source, name)
        if not key:
            continue
        # Legacy databases stored some DNS-SD instance labels as Bonjour friendly names.
        instance = source == "DNS-SD" or (source == "Bonjour" and key in instances)
        if instance and key not in hosts:
            continue
        corroborated = len(votes[key]) > 1
        # A friendly name and a matching mDNS hostname support one another, but
        # multiple services on the same host never amount to independent votes.
        if group == "bonjour" and key in hosts and source != ".local":
            corroborated = True
        rank = (not (apple and group == "bonjour"), not corroborated, index)
        eligible.append((rank, source, name))
    if not eligible:
        return None
    _, source, raw = min(eligible)
    value = host_part(source, raw)
    if source in ("DHCP", "dhcp", "连接") and len(signature(source, raw).split()) >= 3:
        # Use case from a matching DNS record when a lease only preserved lowercase.
        for _, other, name in observations:
            if other in DNS_SOURCES and signature(source, raw) == signature(other, name):
                spelling = host_part(other, name)
                if value.islower() and not spelling.islower():
                    value = re.sub(r"[-_]+", " ", spelling)
                    break
    return source, value
