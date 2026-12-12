"""Local versioned discovery and router extensions for background workers."""

import importlib.util
import logging
import re
import time
from itertools import islice
from types import MappingProxyType

import discovery
from lanpulse_config import config
from rd16 import Router
from sources import UNRESOLVED, node_label, normalized_ip


def load_module(directory, key):
    path = directory / (key + ".py")
    spec = importlib.util.spec_from_file_location("lanpulse_plugin_" + key, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.API_VERSION != 1:
        raise ValueError("Unsupported plugin API")
    return module


class DiscoveryPlugins:
    def __init__(self, settings=config):
        self.settings = settings
        self.loaded = {}

    def _external(self, key):
        if key not in self.loaded:
            module = load_module(self.settings.plugin_directory, key)
            if not callable(module.collect):
                raise ValueError("Unsupported discovery plugin")
            if node_label(module.SOURCE) in (UNRESOLVED, "service", "型号", "OUI"):
                raise ValueError("Invalid plugin display name")
            self.loaded[key] = module
        return self.loaded[key]

    def collect(self, rows, stopped):
        owners = {r["ip"]: r["mac"] for r in rows if r.get("ip") and r.get("mac")}
        devices = tuple(MappingProxyType({"ip": ip, "mac": mac}) for ip, mac in owners.items())
        found, status = [], {}
        for key in self.settings.providers:
            if stopped.is_set():
                break
            try:
                if key == "discovery":
                    batch = discovery.discover(rows, stopped)
                else:
                    module = self._external(key)
                    sources = {"name": module.SOURCE, "model": "型号", "service": "service"}
                    batch = []
                    results = module.collect(devices, stopped, self.settings.options.get(key, {}))
                    for row in islice(results, 4096):
                        if stopped.is_set():
                            break
                        ip, source, name = row["ip"], sources[row["kind"]], node_label(row["value"])
                        if ip in owners and name != UNRESOLVED:
                            observation = dict(ip=ip, mac=owners[ip], source=source, name=name)
                            if source == "service":
                                observation.update(
                                    protocol=row.get("protocol"), port=row.get("port"), origin="plugin"
                                )
                            batch.append(observation)
                found.extend(batch)
                status[key] = {"state": "ok", "observations": len(batch)}
            except Exception as error:
                # Plugin error messages may contain private device/configuration data.
                logging.warning("Discovery provider %s failed (%s)", key, type(error).__name__)
                status[key] = {"state": "error", "observations": 0}
        return found, status


def counters(row):
    """Forward only documented integer byte counts and byte-per-second gauges."""
    result = {"up": None, "down": None}
    for key in ("up", "down", "upload_bytes", "download_bytes"):
        value = row.get(key)
        if type(value) is int and 0 <= value <= 2**63 - 1:
            result[key] = value
    return result


class RouterProvider:
    def __init__(self, settings=config):
        self.settings = settings
        self.driver = Router(settings.router_credentials) if settings.router == "xiaomi" else None

    def poll(self):
        key = self.settings.router
        if key == "disabled":
            return {"state": "unconfigured"}
        try:
            if key == "xiaomi":
                return self.driver.poll()
            if self.driver is None:
                module = load_module(self.settings.plugin_directory, key)
                self.driver = module.open_router(self.settings.options.get(key, {}))
            raw = self.driver.poll()
            devices = []
            for row in islice(raw.get("devices", []), 4096):
                ip, mac = normalized_ip(row.get("ip")), str(row.get("mac", "")).lower()
                if ip and re.fullmatch(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}", mac):
                    devices.append(dict(ip=ip, mac=mac, name=node_label(row.get("name")), **counters(row)))
            now = time.time()
            return dict(
                state="ok",
                sampled_at=int(now),
                observed_at=now,
                monotonic=time.monotonic(),
                name=node_label(raw.get("name")),
                wan=counters(raw["wan"]),
                devices=devices,
            )
        except Exception as error:
            logging.warning("Router provider %s failed (%s)", key, type(error).__name__)
            return {"state": "unavailable"}
