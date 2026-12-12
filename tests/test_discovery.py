"""Regression fixtures for DNS-SD identity, scoped addresses and interval changes."""

import socket
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from discovery import ServiceTarget, announce, description, dns_name, question, records
from discovery import discover as collect
from inventory import Inventory
from monitor import Sampler, Store
from topology import discover


class DiscoveryTests(unittest.TestCase):
    def test_avahi_projects_service_port_and_only_allowed_txt(self):
        ip = "10.4.0.5"
        rows = [{"ip": ip, "mac": "00:11:32:00:11:23"}]
        with (
            patch("discovery.shutil.which", return_value="/usr/bin/avahi-browse"),
            patch("discovery.subprocess.run") as run,
            patch("discovery.topology.lans", return_value=[]),
        ):
            run.return_value.stdout = (
                b'=;eth0;IPv4;Living\\032room;_googlecast._tcp;local;room.local;10.4.0.5;8009;"fn=Living Room TV" "md=Speaker" "private=hidden"\n'
                b"=;eth0;IPv4;Other;_ssh._tcp;local;other.local;10.4.0.8;8888;\n"
                b"=;eth0;IPv4;Bad;_ssh._tcp;local;room.local;10.4.0.5;99999;\n"
            )
            observed = collect(rows, None)
        self.assertEqual({r["ip"] for r in observed}, {ip})
        self.assertNotIn("hidden", str(observed))
        self.assertIn(("Bonjour", "Living Room TV"), [(r["source"], r["name"]) for r in observed])
        self.assertIn(("DNS-SD", "Living room"), [(r["source"], r["name"]) for r in observed])
        self.assertEqual(
            [(r["name"], r["protocol"], r["port"], r["origin"]) for r in observed if "port" in r],
            [("Cast", "tcp", 8009, "mdns")],
        )

    def test_dns_sd_service_instance_without_friendly_name(self):
        observed = []
        announce(
            lambda *args: observed.append(args),
            "10.4.0.5",
            "_airplay._tcp",
            "Desk",
            {"model": "Unknown 2"},
            7345,
        )
        self.assertEqual(
            observed,
            [
                ("10.4.0.5", "DNS-SD", "Desk"),
                ("10.4.0.5", "型号", "Unknown 2"),
                ("10.4.0.5", "service", "AirPlay", "tcp", 7345, "mdns"),
            ],
        )

    def test_invalid_srv_record_size(self):
        header = struct.pack("!6H", 0, 0x8400, 0, 1, 0, 0)
        for raw in (b"\0" * 6, b"\0" * 8):
            packet = header + b"\0" + struct.pack("!HHIH", 33, 1, 120, len(raw)) + raw
            with self.assertRaises(ValueError):
                list(records(packet))

    def test_upnp_reports_description_endpoint_only(self):
        with patch("discovery.http.client.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = (
                b"<root><device><friendlyName>Den</friendlyName><modelName>Radio</modelName></device></root>"
            )
            sender = "10.4.0.5"
            self.assertIsNone(description("http://10.4.0.8:8900/info.xml", sender))
            http.assert_not_called()
            self.assertEqual(description("http://10.4.0.5:8900/info.xml", sender), ("Den", "Radio", 8900))
            self.assertEqual(description("http://10.4.0.5/info.xml", sender), ("Den", "Radio", None))
            response.status = 404
            self.assertIsNone(description("http://10.4.0.5:8900/info.xml", sender))

    def test_compressed_dns_sd_and_txt_projection(self):
        question_wire = question(("desk", "local"), 1)[12:]

        def answer(kind, raw):
            return b"\xc0\x0c" + struct.pack("!HHIH", kind, 1, 120, len(raw)) + raw

        txt = b"\x07fn=Desk\x0cprivate=hide"
        packet = struct.pack("!6H", 0, 0x8400, 1, 3, 0, 0) + question_wire
        packet += (
            answer(1, socket.inet_aton("10.4.0.5"))
            + answer(16, txt)
            + answer(33, struct.pack("!HHH", 0, 0, 7171) + b"\xc0\x0c")
        )
        result = list(records(packet))
        self.assertEqual(
            result,
            [
                (("desk", "local"), 1, "10.4.0.5"),
                (("desk", "local"), 16, {"fn": "Desk"}),
                (("desk", "local"), 33, ServiceTarget(("desk", "local"), 7171)),
            ],
        )
        for value in (b"\xc0\x00", b"\x06short"):
            with self.assertRaises(ValueError):
                dns_name(value, 0)

    def test_zero_ttl_unicast_ptr(self):
        labels = ("5", "0", "4", "10", "in-addr", "arpa")
        target = question(("desk", "lan"), 1)[12:-4]
        packet = (
            struct.pack("!6H", 123, 0x8180, 1, 1, 0, 0)
            + question(labels, 12)[12:]
            + b"\xc0\x0c"
            + struct.pack("!HHIH", 12, 1, 0, len(target))
            + target
        )
        self.assertEqual(list(records(packet, multicast=False)), [(labels, 12, ("desk", "lan"))])
        self.assertEqual(list(records(packet)), [])

    def test_mac_scoped_link_local_and_service_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "traffic.db"
            Store(path).db.close()
            assets = Inventory(path)
            self.addCleanup(assets.close)
            first, second = "00:11:32:00:11:23", "00:11:32:00:11:24"
            assets.hints = [
                {"mac": first, "ip": "fe80::1", "iface": "link1"},
                {"mac": second, "ip": "fe80::1", "iface": "link2"},
                {"mac": first, "ip": "10.22.3.8", "name": "dhcp-name", "source": "DHCP"},
            ]
            assets.discovery = [
                {"mac": first, "ip": "10.22.3.8", "name": "Living Room", "source": "Bonjour"},
                {"mac": first, "ip": "10.22.3.8", "name": "SMB", "source": "service"},
            ]
            assets.refresh({}, [], 3600)
            rows = {r["mac"]: r for r in assets.payload()["devices"]}
            self.assertEqual(rows[first]["name"], "Living Room")
            self.assertEqual(rows[first]["services"], ["SMB"])
            self.assertIn({"ip": "fe80::1", "iface": "link2", "kind": "链路本地"}, rows[second]["addresses"])
            self.assertEqual(rows[first]["names"]["DHCP"], ["dhcp-name"])
            self.assertEqual(assets.update(first, {"custom_name": "Desk"})["name"], "Desk")

    def test_network_renaming_and_roles(self):
        route = [{"gateway": "10.2.0.1", "dev": "office"}]

        def iface(name, ip, flags):
            return dict(ifname=name, flags=flags, addr_info=[dict(local=ip, prefixlen=24)])

        addrs = [iface("office", "10.2.0.5", ["BROADCAST"]), iface("tunnel", "10.4.0.4", ["POINTOPOINT"])]
        with patch("topology.ip_json", side_effect=[route, addrs]):
            result = discover()
        self.assertEqual(result["gateway"], "10.2.0.1")
        self.assertEqual(
            [(i["name"], i["role"]) for i in result["interfaces"]], [("office", "uplink"), ("tunnel", "vpn")]
        )

    def test_byte_conservation_across_change_and_hour(self):
        sample = Sampler()
        for wall, mono, n in [(3598.5, 100, 0), (3601.5, 103, 60), (3602.5, 104, 70)]:
            sample.record(dict(uploadTotal=n, downloadTotal=n * 2, connections=[]), wall, mono)
        self.assertEqual(sample.pending[0, "total", ""], [30, 60])
        self.assertEqual(sample.pending[1, "total", ""], [40, 80])
        self.assertEqual(sample.device_interval, 1)
