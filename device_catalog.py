"""Combine reported operating systems, indexed products and registry owners."""

import re
import sqlite3
from contextlib import closing
from typing import NamedTuple

from catalog import families, lookup, model_key, product_for, registered_brand
from lanpulse_config import config

APPLE_OS = {"macOS", "iOS", "iPadOS", "tvOS", "watchOS", "visionOS", "audioOS"}
platform_names = {name.casefold(): name for name in APPLE_OS | {"Android", "Windows", "FreeBSD", "Linux"}}
platform_names.update(darwin="macOS", win32="Windows")


def vendor_brand(vendor):
    return (registered_brand(vendor) or vendor) if vendor else None


class DeviceInfo(NamedTuple):
    platform: str | None
    mobile_brand: str | None
    brand: str | None
    brand_source: str | None
    product_name: str | None
    product_source: str | None


def host_platform(labels, vendor):
    hints = set()
    for source in ("Bonjour", ".local", "DHCP", "路由器", "NetBIOS", "本机", "Tailscale", "hostname"):
        for name in labels.get(source, ()):
            for word in re.findall("[a-z]+", name.casefold()):
                platform = platform_names.get(word) or platform_names.get(families().get(word))
                if platform and (not vendor or platform not in APPLE_OS or vendor_brand(vendor) == "Apple"):
                    hints.add(platform)
            if re.match(r"^(win|desktop)-[a-z0-9]{6,}$", name, re.I):
                hints.add("Windows")
    return next(iter(hints)) if len(hints) == 1 else None


def identify(vendor, labels, icon, reported_os="", peer_hint=None):
    reported = platform_names.get(reported_os.casefold())
    product = product_for(labels)
    # A hostname shared with a product is weaker evidence than a reported OS.
    if product and reported and product.platform and reported != platform_names.get(product.platform):
        product = None
    platform = reported or (platform_names.get(product.platform) if product else None)
    platform = platform or peer_hint or host_platform(labels, vendor)
    if product:
        brand, source = product.brand, "model"
    elif platform in APPLE_OS:
        brand, source = "Apple", "platform"
    elif vendor:
        brand, source = vendor_brand(vendor), "oui"
    else:
        brand, source = None, None
    mobile = platform == "Android" or (not platform and icon in ("smartphone", "tablet"))
    return DeviceInfo(
        platform,
        brand if mobile and (product or (vendor and registered_brand(vendor))) else None,
        brand,
        source,
        product.name if product else None,
        product.source if product else None,
    )


def is_apple(vendor, labels, platform):
    if reported := platform_names.get(platform.casefold()):
        return reported in APPLE_OS
    if product := product_for(labels):
        return product.source == "apple"
    if vendor:
        return vendor_brand(vendor) == "Apple"
    return host_platform(labels, vendor) in APPLE_OS


def product_title(result, labels):
    """Translate an exact model number, preserving all original observations."""
    if result and result[0] in ("型号", "DHCP", "路由器", "hostname"):
        source, name = result
        product = product_for(labels)
        if product and (source == "型号" or product.code):
            if lookup(model_key(name)) == product:
                return source, product.name
    return result


def defaults(name):
    """Map device roles to the UI icon vocabulary, without enumerating manufacturers or SKUs."""
    words = set(re.findall("[a-z]+", name.casefold()))
    if words & {"tablet", "pad", "ipad", "tab"} or "平板" in name:
        return "tablet", "手机平板"
    if words & {"phone", "iphone", "smartphone", "android"} or "手机" in name:
        return "smartphone", "手机平板"
    if any(w.endswith(("book", "laptop")) or w == "thinkpad" for w in words) or "笔记本" in name:
        return "laptop", "主力电脑"
    if words & {"desktop", "pc", "win", "mac", "imac", "monitor"} or "台式" in name:
        return "monitor", "主力电脑"
    if words & {"router", "gateway"} or "路由" in name:
        return "router", "网络路由"
    if words & {"nas", "server", "pi"}:
        return "server", "网络路由"
    if words & {"tv", "cast"} or "电视" in name:
        return "tv", "影音游戏"
    if words & {"speaker", "airplay"} or "音箱" in name:
        return "speaker", "影音游戏"
    if words & {"ipp", "printer"} or "打印机" in name:
        return "printer", "其他"
    if words & {"smb", "ssh"}:
        return "server", "网络路由"
    if "homekit" in words:
        return "cpu", "智能家居"
    if "camera" in words or "摄像" in name:
        return "camera", "智能家居"
    if "plug" in words or "插座" in name:
        return "plug", "智能家居"
    if "light" in words or "灯" in name:
        return "lightbulb", "智能家居"
    return "box", "其他"


def vendor_name(digits):
    uri = config.oui_database.resolve().as_uri() + "?mode=ro&immutable=1"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute(
                "SELECT vendor FROM registry WHERE prefix IN (?,?,?) ORDER BY length(prefix) DESC LIMIT 1",
                (digits[:9], digits[:7], digits[:6]),
            ).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row and row[0].casefold() != "private" else None
