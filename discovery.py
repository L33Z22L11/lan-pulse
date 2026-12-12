"""Link-local discovery. Project only device names, service labels and announced ports."""

import http.client
import os
import re
import select
import shlex
import shutil
import socket
import struct
import subprocess
import time
from collections import defaultdict
from ipaddress import ip_address
from typing import NamedTuple
from urllib.parse import urlsplit
from xml.etree import ElementTree

import topology
from sources import UNRESOLVED, node_label

# DNS-SD service types subscribed to by both Avahi and the UDP implementation.
SERVICES = {
    "_airplay._tcp": "AirPlay",
    "_raop._tcp": "AirPlay",
    "_ssh._tcp": "SSH",
    "_smb._tcp": "SMB",
    "_http._tcp": "HTTP",
    "_https._tcp": "HTTPS",
    "_hap._tcp": "HomeKit",
    "_googlecast._tcp": "Cast",
    "_companion-link._tcp": "Companion",
    "_ipp._tcp": "IPP",
    "_workstation._tcp": "Workstation",
}
MDNS = ("224.0.0.251", 5353)
SSDP = ("239.255.255.250", 1900)
SEARCH = (
    b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\n'
    b"MX: 1\r\nST: ssdp:all\r\n\r\n"
)


def dns_name(packet, offset):
    labels, visited, end = [], set(), None
    while offset < len(packet) and len(visited) < 128 and offset not in visited:
        visited.add(offset)
        size = packet[offset]
        offset += 1
        if size == 0:
            return tuple(labels), end or offset
        if size & 192 == 192:
            if end is None:
                end = offset + 1
            offset = ((size & 63) << 8) + packet[offset]
        elif size <= 63 and offset + size <= len(packet):
            labels.append(packet[offset : offset + size].decode())
            offset += size
        else:
            break
    raise ValueError("invalid DNS name")


def question(labels, kind, ident=0, recursive=False):
    encoded = [s.encode() for s in labels]
    if any(not 0 < len(s) <= 63 for s in encoded):
        raise ValueError("invalid label")
    name = b"".join(bytes([len(s)]) + s for s in encoded) + b"\0"
    return struct.pack("!6H", ident, 256 if recursive else 0, 1, 0, 0, 0) + name + struct.pack("!HH", kind, 1)


class ServiceTarget(NamedTuple):
    host: tuple[str, ...]
    port: int


def records(packet, multicast=True):
    _, flags, questions, answers, auth, extra = struct.unpack_from("!6H", packet)
    if not flags & 0x8000 or questions + answers + auth + extra > 512:
        return
    offset = 12
    for _ in range(questions):
        _, offset = dns_name(packet, offset)
        offset += 4
    for _ in range(answers + auth + extra):
        name, offset = dns_name(packet, offset)
        kind, cls, ttl, size = struct.unpack_from("!HHIH", packet, offset)
        start = offset + 10
        offset = start + size
        if offset > len(packet):
            raise ValueError("short record")
        if cls & 0x7FFF != 1 or (multicast and ttl == 0):
            continue
        data = packet[start:offset]
        if kind in (12, 33):
            if kind == 33 and size < 7:
                raise ValueError("short SRV record")
            target, end = dns_name(packet, start + (6 if kind == 33 else 0))
            if end != offset:
                raise ValueError("invalid DNS target")
            data = (
                ServiceTarget(target, struct.unpack_from("!H", packet, start + 4)[0])
                if kind == 33
                else target
            )
        elif kind in (1, 28):
            data = str(ip_address(data))
        # Only public display fields survive DNS-SD TXT projection.
        elif kind == 16:
            fields = {}
            offset_in_txt = 0
            while offset_in_txt < len(data):
                size = data[offset_in_txt]
                offset_in_txt += 1
                field = data[offset_in_txt : offset_in_txt + size]
                offset_in_txt += size
                k, _, v = field.partition(b"=")
                if k in (b"fn", b"model", b"am", b"md") and v:
                    label = node_label(v.decode(errors="replace"))
                    if label != UNRESOLVED:
                        fields[k.decode()] = label
            data = fields
        yield name, kind, data


def announce(add, ip, service_type, instance, fields, port):
    """DNS-SD instance IDs are not self-declared friendly names."""
    label = SERVICES.get(service_type)
    if label == "AirPlay":
        instance = instance.split("@")[-1]
    if instance and instance != fields.get("fn"):
        add(ip, "DNS-SD", instance)
    if fields.get("fn"):
        add(ip, "Bonjour", fields["fn"])
    for key in ("md", "model") if label == "Cast" else ("model", "am"):
        if fields.get(key):
            add(ip, "型号", fields[key])
    if label:
        protocol = service_type.rsplit("._", 1)[-1]
        add(ip, "service", label, protocol, port, "mdns")


def avahi(known, add):
    exe = shutil.which("avahi-browse")
    if not exe:
        return False
    try:
        result = subprocess.run([exe, "-artp"], timeout=6, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        return False
    found = False
    for line in result.stdout.decode(errors="replace").splitlines():
        f = line.split(";", 9)
        if len(f) >= 9 and f[0] == "=" and f[7] in known:
            label = re.sub(rb"\\(\d{3})", lambda m: bytes([min(255, int(m[1]))]), f[3].encode()).decode(
                errors="replace"
            )
            add(f[7], ".local", f[6])
            fields = {}
            try:
                for entry in shlex.split(f[9] if len(f) > 9 else ""):
                    key, _, value = entry.partition("=")
                    if key in ("fn", "model", "am", "md") and value:
                        fields[key] = value
            except ValueError:
                pass
            port = int(f[8]) if re.fullmatch("[0-9]{1,5}", f[8]) else None
            announce(add, f[7], f[4].lower(), label, fields, port)
            found = True
    return found


def description(location, sender):
    """Only read a bounded UPnP description from its advertising neighbor."""
    try:
        url = urlsplit(location)
        if (
            url.scheme != "http"
            or url.hostname != sender
            or url.username
            or url.password
            or url.query
            or url.fragment
            or not url.path.startswith("/")
            or url.path.startswith("//")
        ):
            return None
        conn = http.client.HTTPConnection(sender, url.port or 80, timeout=0.4)
        try:
            conn.request("GET", url.path)
            with conn.getresponse() as response:
                raw = response.read(65537) if response.status == 200 else b""
        finally:
            conn.close()
        if len(raw) > 65536 or b"<!DOCTYPE" in raw.upper():
            return None
        root = ElementTree.fromstring(raw)
        device = root.find("{*}device")
        if device is not None:
            return device.findtext("{*}friendlyName"), device.findtext("{*}modelName"), url.port
    except (OSError, ValueError, http.client.HTTPException, ElementTree.ParseError):
        return None


def on_link(source, network, known, add, stopped, use_mdns):
    """Send discovery requests on one local interface and correlate replies within this sweep."""
    known = {ip for ip in known if ip_address(ip).version == 6 or ip_address(ip) in network}
    reverse = {tuple(ip_address(ip).reverse_pointer.split(".")): ip for ip in known}
    pending, asked, hosts, targets, locations = {}, set(), defaultdict(set), {}, {}
    instance_info = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((source, 0))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(source))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)

        def send(data, dest):
            try:
                sock.sendto(data, dest)
            except OSError:
                pass

        def mdns(labels, kind):
            key = (labels, kind)
            if key not in asked and len(asked) < 1024:
                asked.add(key)
                send(question(labels, kind), MDNS)

        if use_mdns:
            mdns(("_services", "_dns-sd", "_udp", "local"), 12)
            for service in SERVICES:
                mdns((*service.split("."), "local"), 12)
        send(SEARCH, SSDP)
        for labels, ip in reverse.items():
            if use_mdns:
                mdns(labels, 12)
            for dns in {source, "127.0.0.1", topology.current.get("gateway")} - {None}:
                ident = int.from_bytes(os.urandom(2), "big")
                pending[ident, dns, 53] = (ip, labels)
                send(question(labels, 12, ident, True), (dns, 53))
            if ":" not in ip:
                ident = int.from_bytes(os.urandom(2), "big")
                pending[ident, ip, 137] = (ip, None)
                send(question(("CK" + "A" * 30,), 33, ident), (ip, 137))
        end = time.monotonic() + 2
        while not stopped.is_set() and time.monotonic() < end:
            if not select.select([sock], [], [], max(0, end - time.monotonic()))[0]:
                break
            packet, (sender, port) = sock.recvfrom(9000)
            if (
                ip_address(sender) not in network
                and sender != "127.0.0.1"
                and sender != topology.current["gateway"]
            ):
                continue
            try:
                if packet.startswith(b"HTTP/1.") and sender in known:
                    headers = dict(
                        (k.strip().lower(), v.strip())
                        for line in packet.decode("latin1").splitlines()[1:]
                        if ":" in line
                        for k, v in [line.split(":", 1)]
                    )
                    add(sender, "service", "UPnP")
                    if "location" in headers:
                        locations[sender] = headers["location"]
                    continue
                ident = struct.unpack_from("!H", packet)[0]
                request = pending.get((ident, sender, port))
                if port == 137 and request:
                    # RFC 1002 NBSTAT uniquely registered workstation names.
                    _, pos = dns_name(packet, 12)
                    kind, _, _, length = struct.unpack_from("!HHIH", packet, pos)
                    data = packet[pos + 10 : pos + 10 + length]
                    if kind == 33 and data:
                        for i in range(data[0]):
                            name, suffix, flags = struct.unpack_from("!15sBH", data, 1 + i * 18)
                            if suffix == 0 and not flags & 0x8000:
                                add(sender, "NetBIOS", name.decode("ascii").strip())
                    continue
                if not (port == 5353 or request):
                    continue
                for owner, kind, value in records(packet, multicast=port == 5353):
                    key = tuple(s.lower() for s in owner)
                    if request and port == 53:
                        if kind == 12 and key == request[1]:
                            add(request[0], "PTR", ".".join(value))
                    elif port == 5353:
                        if kind == 12 and key in reverse:
                            add(reverse[key], ".local", ".".join(value))
                        elif kind == 12 and len(value) >= 3 and value[-1].lower() == "local":
                            if key[:2] == ("_services", "_dns-sd"):
                                mdns(value, 12)
                            else:
                                mdns(value, 33)
                                mdns(value, 16)
                        elif (
                            kind == 33
                            and len(owner) >= 4
                            and key[-1] == "local"
                            and value.host
                            and value.host[-1].lower() == "local"
                        ):
                            targets[owner] = ServiceTarget(tuple(s.lower() for s in value.host), value.port)
                            mdns(value.host, 1)
                            mdns(value.host, 28)
                        elif kind == 16 and len(owner) >= 4 and key[-1] == "local":
                            instance_info[key] = value
                        elif kind in (1, 28) and value in known and key[-1:] == ("local",):
                            hosts[key].add(value)
                            add(value, ".local", ".".join(owner))
            except (IndexError, UnicodeError, ValueError, struct.error):
                continue
        for instance, target in targets.items():
            for ip in hosts.get(target.host, ()):
                fields = instance_info.get(tuple(s.lower() for s in instance), {})
                announce(add, ip, ".".join(instance[-3:-1]).lower(), instance[0], fields, target.port)
        for ip, url in locations.items():
            info = description(url, ip)
            if info:
                friendly, model, port = info
                add(ip, "UPnP", friendly)
                add(ip, "型号", model)
                if port:
                    add(ip, "service", "UPnP", "tcp", port, "ssdp")


def discover(rows, stopped):
    owners = {r["ip"]: r["mac"] for r in rows if r.get("ip") and r.get("mac")}
    result = set()

    def add(ip, source, value, protocol="", port=None, origin=""):
        label = node_label(value)
        if ip in owners and label != UNRESOLVED:
            result.add((ip, owners[ip], source, label, protocol, port or 0, origin))

    have_avahi = avahi(owners, add)
    for _, src, network in topology.lans():
        try:
            on_link(src, network, owners, add, stopped, not have_avahi)
        except (OSError, ValueError):
            continue
    observations = []
    for ip, mac, source, name, protocol, port, origin in sorted(result):
        row = dict(ip=ip, mac=mac, source=source, name=name)
        if protocol in ("tcp", "udp") and 1 <= port <= 65535:
            row.update(protocol=protocol, port=port, origin=origin)
        observations.append(row)
    return observations
