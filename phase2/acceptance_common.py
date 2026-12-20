"""Shared, fail-closed helpers for hosted macOS/Android acceptance.

Raw subscription payloads, node names, UI text, and network traces stay in
memory. Evidence contains only fixed labels, counts, bounds, country codes,
and image metrics. This module is tested on GitHub-hosted runners only.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import urllib.request

URL_RE = re.compile(r"(?i)(?:https?|ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic)://")
RAW_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:root|home|Users|tmp|var|private|data)/)")
COUNTRY_RE = re.compile(r"^[A-Za-z]{2}$")
FIXED_LABELS = {
    "dashboard", "proxies", "proxy", "profiles", "profile", "settings", "search",
    "add", "add profile", "link", "url", "submit", "confirm", "import", "import from link",
    "cancel", "ok", "allow", "retry", "start", "stop", "running", "not running", "remote",
    "仪表盘", "代理", "配置", "配置文件", "设置", "搜索", "添加", "添加配置", "链接", "订阅链接",
    "提交", "确定", "导入", "从链接导入", "取消", "允许", "重试", "启动", "暂停", "停止",
    "运行中", "未运行", "远程",
}


def reject_sensitive_text(value):
    """Raise a fixed error before a URL/path-like value can be persisted."""
    if not isinstance(value, str):
        return
    if URL_RE.search(value) or RAW_PATH_RE.search(value):
        raise RuntimeError("URL-like or path-like value withheld")


def fixed_label(value):
    if not isinstance(value, str):
        return None
    reject_sensitive_text(value)
    label = value.strip()
    return label if label.lower() in FIXED_LABELS else None


def path_digest(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def subscription_payload_info(payload):
    import yaml
    data = yaml.safe_load(payload.decode("utf-8-sig") if isinstance(payload, bytes) else payload) or {}
    if not isinstance(data, dict):
        raise RuntimeError("subscription payload is not a mapping")
    proxies = data.get("proxies")
    groups = data.get("proxy-groups")
    rules = data.get("rules")
    if not isinstance(proxies, list) or not isinstance(groups, list) or not isinstance(rules, list):
        raise RuntimeError("subscription payload lacks proxy configuration")
    return data, {
        "format": "clash-yaml",
        "proxy_entries": len(proxies),
        "policy_group_entries": len(groups),
        "rule_entries": len(rules),
        "has_mixed_port": isinstance(data.get("mixed-port", data.get("port")), int),
        "keys": sorted(str(k) for k in data.keys() if str(k) in {
            "mixed-port", "port", "allow-lan", "dns", "proxies", "proxy-groups", "rules"
        }),
    }


def fetch_subscription(url):
    """Fetch and classify in memory; never include the URL in errors/evidence."""
    request = urllib.request.Request(url, headers={"User-Agent": "WONDERX-hosted-acceptance/1"})
    with urllib.request.urlopen(request, timeout=35) as response:
        status = int(response.status)
        payload = response.read(16 * 1024 * 1024 + 1)
        content_type = str(response.headers.get("Content-Type") or "").split(";")[0].lower()
    if status != 200 or len(payload) > 16 * 1024 * 1024:
        raise RuntimeError("subscription diagnostic did not obtain an importable HTTP 200 payload")
    try:
        data, info = subscription_payload_info(payload)
    except Exception:
        raise RuntimeError("subscription diagnostic did not obtain an importable HTTP 200 payload") from None
    info.update({"http_status": status, "bytes": len(payload), "content_type": content_type, "usable": True})
    return data, info


def routable_node_selection(data, n, base_index=None):
    """Select a Chinese node through MATCH without retaining names in metadata."""
    proxies = {p.get("name"): p for p in (data.get("proxies") or [])
               if isinstance(p, dict) and p.get("name")}
    groups = [g for g in (data.get("proxy-groups") or []) if isinstance(g, dict) and g.get("name")]
    match_target = None
    for rule in reversed(data.get("rules") or []):
        parts = [part.strip() for part in str(rule).split(",")]
        if len(parts) >= 2 and parts[0].upper() == "MATCH":
            match_target = parts[1]
            break
    group = next((g for g in groups if g.get("name") == match_target), None)
    if group is None:
        raise RuntimeError("MATCH rule does not identify a proxy group")
    group_type = str(group.get("type") or "").lower()
    if group_type not in ("select", "selector"):
        raise RuntimeError("MATCH group is not manually selectable")
    names = list(dict.fromkeys(
        name for name in (group.get("proxies") or [])
        if name in proxies and re.search(r"[\u3400-\u9fff]", str(name))
    ))
    if not names:
        raise RuntimeError("MATCH group has no Chinese proxy nodes")
    if base_index is not None:
        if isinstance(base_index, bool) or not isinstance(base_index, int) or not 0 <= base_index < len(names):
            raise RuntimeError("round base index is outside Chinese proxy candidates")
        index = base_index
    elif len(names) <= 4:
        index = (n - 1) % len(names)
    else:
        index = ((n - 1) * (len(names) - 1)) // 3
        if n > 4:
            index = (n - 1) % len(names)
    metadata = {"round": n, "candidate_count": len(names), "node_index": index,
                "group_type": group_type, "status": "parsed", "chinese_name_required": True}
    return {"node": str(names[index]), "group": str(group["name"]),
            "metadata": metadata, "candidate_count": len(names)}


def proxy_port(data):
    value = data.get("mixed-port", data.get("port"))
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise RuntimeError("imported profile has no valid loopback mixed-port")
    return value


def country_from_trace(text):
    """Return only loc=CC; raw traces and IP addresses are never returned."""
    match = re.search(r"(?m)^loc=([A-Za-z]{2})\s*$", text)
    if not match:
        raise RuntimeError("could not verify actual exit country through loopback proxy")
    return match.group(1).upper()


def validate_country(value):
    if not isinstance(value, str) or not COUNTRY_RE.fullmatch(value):
        raise RuntimeError("invalid exit country code")
    return value.upper()


def _crop_around(image, bounds, scale=1.5):
    left, top, right, bottom = [int(round(v)) for v in bounds]
    if right <= left or bottom <= top:
        raise RuntimeError("control bounds are empty")
    cx, cy = (left + right) / 2, (top + bottom) / 2
    side = max(8, int(round(max(right - left, bottom - top) * scale)))
    box = (int(round(cx - side / 2)), int(round(cy - side / 2)),
           int(round(cx + side / 2)), int(round(cy + side / 2)))
    if box[0] < 0 or box[1] < 0 or box[2] > image.width or box[3] > image.height:
        raise RuntimeError("control crop is outside the screenshot")
    return image.crop(box), box


def validate_g4(path, running, expected_dark, power_bounds, flag_bounds=None):
    """Normalize semantics-owned crops to the passed Win x64 160px gate.

    This is the same official Bloom pixel contract as Win x64: exact primary
    blue, a white idle stem, and a running card-coloured centre disc with a
    blue stem. Flag semantics are verified separately by each platform.
    """
    from PIL import Image
    image = Image.open(path).convert("RGB")
    # Match the passed Win x64 gate exactly: its 56px logical control is
    # inspected in a 160px source crop, not an over-zoomed 1.5x crop.
    # Resampling is only needed when another platform supplies a different
    # display density; an incorrect zoom destroys exact primary-blue pixels.
    button, button_box = _crop_around(image, power_bounds, 160.0 / 56.0)
    button = button.resize((160, 160), Image.Resampling.LANCZOS)
    stem = Path(path).stem
    out = Path(path).parent
    button.save(out / f"{stem}-power-control.png")
    bp = list(button.getdata())
    edge_luma = sorted(
        (r * 299 + g * 587 + b * 114) // 1000
        for y in range(button.height) for x in range(button.width)
        if x < 15 or x >= button.width - 15 or y < 15 or y >= button.height - 15
        for r, g, b in [button.getpixel((x, y))]
        if max(r, g, b) - min(r, g, b) < 45
    )
    card_luma = edge_luma[len(edge_luma) // 2] if edge_luma else None
    if expected_dark is True and (card_luma is None or card_luma >= 120):
        raise RuntimeError("G4 dark theme was not actually active")
    if expected_dark is False and (card_luma is None or card_luma <= 150):
        raise RuntimeError("G4 light theme was not actually active")
    is_blue = lambda r, g, b: b > 130 and b > r * 1.25 and b > g * 1.05
    blue = sum(1 for r, g, b in bp if is_blue(r, g, b))
    primary_blue = sum(1 for r, g, b in bp if r < 100 and 70 < g < 190 and b > 180 and b > g * 1.15)
    exact_primary = sum(1 for r, g, b in bp if (r, g, b) == (0, 122, 255))
    if blue < 300 or primary_blue < 80 or exact_primary < 20:
        raise RuntimeError(
            "G4 power control lacks saturated exact 0xFF007AFF pixels: "
            f"running={running}, dark={expected_dark}, blue={blue}, "
            f"primary={primary_blue}, exact={exact_primary}"
        )
    cx, cy = button.width // 2, button.height // 2

    def glyph_segment(predicate):
        # Restore the passed Win x64 contract: two adjacent centre columns,
        # rows -12..-2. Allow only a two-pixel locator/normalization offset;
        # disjoint arc pixels cannot substitute for the vertical stem.
        best = 0
        for dx in range(-2, 3):
            for offset in range(-2, 3):
                segment = sum(
                    1 for column in (0, 1) for dy in range(-12, -1)
                    if predicate(*button.getpixel((cx + dx + column, cy + dy + offset)))
                )
                best = max(best, segment)
        return best

    neutral_center = 0
    for dx in range(-20, 21):
        for dy in range(-20, 21):
            if dx * dx + dy * dy > 400:
                continue
            r, g, b = button.getpixel((cx + dx, cy + dy))
            if max(r, g, b) - min(r, g, b) < 45 and (min(r, g, b) > 170 or max(r, g, b) < 110):
                neutral_center += 1
    # The passed Win x64 reference requires a 16-pixel, two-column stem.
    if running:
        if neutral_center < 180:
            raise RuntimeError("G4 running Bloom control lacks the card-coloured centre disc")
        glyph = glyph_segment(is_blue)
        if glyph < 16:
            raise RuntimeError(f"G4 running power glyph did not interpolate to blue: segment={glyph}")
    else:
        idle_ink = lambda r, g, b: min(r, g, b) > 190 and max(r, g, b) - min(r, g, b) < 30
        glyph = glyph_segment(idle_ink)
        if glyph < 16:
            columns = {dx: sum(1 for dy in range(-20, 21)
                               if idle_ink(*button.getpixel((cx + dx, cy + dy))))
                       for dx in range(-2, 3)}
            rows = {dx: [dy for dy in range(-20, 21)
                         if idle_ink(*button.getpixel((cx + dx, cy + dy)))]
                    for dx in range(-2, 3)}
            raise RuntimeError(f"G4 idle power control lacks the white vertical power-symbol stem: segment={glyph}, columns={columns}, rows={rows}")
    flag_metrics = {"required": running}
    if running:
        if not flag_bounds or len(flag_bounds) != 4:
            raise RuntimeError("G4 running flag bounds are missing")
        left, top, right, bottom = [int(round(v)) for v in flag_bounds]
        if right - left < 8 or bottom - top < 8 or not (.75 <= (right - left) / (bottom - top) <= 1.25):
            raise RuntimeError("G4 running flag bounds are not square")
        raw_flag = image.crop((left, top, right, bottom))
        flag = raw_flag.resize((64, 64), Image.Resampling.LANCZOS)
        flag.save(out / f"{stem}-flag.png")
        fp = list(flag.getdata())
        flag_colored = sum(1 for r, g, b in fp if max(r, g, b) - min(r, g, b) > 45 and max(r, g, b) > 90)
        if flag_colored < max(12, len(fp) // 50):
            raise RuntimeError("G4 running flag crop has no visible flag colors")

        def patch_median(im, x0, y0, x1, y1):
            values = [im.getpixel((x, y)) for y in range(max(0, y0), min(im.height, y1))
                      for x in range(max(0, x0), min(im.width, x1))]
            return tuple(sorted(v[c] for v in values)[len(values) // 2] for c in range(3)) if values else None

        mx = max(1, int(round((right - left) / 16)))
        my = max(1, int(round((bottom - top) / 16)))
        outer = image.crop((max(0, left - mx), max(0, top - my),
                            min(image.width, right + mx), min(image.height, bottom + my)))
        outer = outer.resize((72, 72), Image.Resampling.LANCZOS)
        corner_deltas, signal_deltas = [], []
        background = patch_median(flag, 0, 0, max(1, flag.width // 5), max(1, flag.height // 5))
        inner_corners = ((2, 2), (flag.width - 5, 2), (2, flag.height - 5), (flag.width - 5, flag.height - 5))
        outer_corners = ((0, 0), (outer.width - 3, 0), (0, outer.height - 3), (outer.width - 3, outer.height - 3))
        for (x, y), (ox, oy) in zip(inner_corners, outer_corners):
            inner = patch_median(flag, x, y, x + 3, y + 3)
            values = [outer.getpixel((ox + dx, oy + dy)) for dx in range(3) for dy in range(3)]
            surrounding = tuple(sorted(v[c] for v in values)[4] for c in range(3))
            if inner and surrounding:
                corner_deltas.append(sum(abs(inner[c] - surrounding[c]) for c in range(3)) / 3)
        signal_patches = [
            (30, 30, 34, 34), (30, 2, 34, 6), (30, 58, 34, 62),
            (2, 30, 6, 34), (58, 30, 62, 34),
        ]
        for x0, y0, x1, y1 in signal_patches:
            sample = patch_median(flag, x0, y0, x1, y1)
            if sample and background:
                signal_deltas.append(sum(abs(sample[c] - background[c]) for c in range(3)) / 3)
        mean_corner_delta = sum(corner_deltas) / len(corner_deltas) if corner_deltas else 999
        signal_delta = max(signal_deltas, default=0)
        if mean_corner_delta > 35 or signal_delta < 12:
            raise RuntimeError("G4 running flag crop is not a visible circle-clipped flag")
        flag_metrics.update({"colored_pixels": flag_colored, "bounds": [left, top, right, bottom],
                             "mean_corner_delta": round(mean_corner_delta, 2),
                             "signal_delta": round(signal_delta, 2)})
    metrics = {
        "running": running, "flag": flag_metrics, "blue_pixels": blue,
        "primary_blue_pixels": primary_blue, "exact_primary_pixels": exact_primary,
        "center_disc_neutral_pixels": neutral_center, "expected_dark": expected_dark,
        "card_edge_luma": card_luma,
        "theme_verified": card_luma < 120 if expected_dark else card_luma > 150,
        "power_glyph_segment_pixels": glyph, "running_icon_blue": bool(running and glyph >= 16),
        "power_crop_source_bounds": [int(round(v)) for v in power_bounds],
        "power_crop_box": list(button_box), "normalized_power_crop": [160, 160],
        "win_x64_gate": "same normalized official Bloom and circle-flag pixel contract",
    }
    write_json(out / f"{stem}-g4.json", metrics)
    return metrics


def scan_screenshot_text(image, ocr_text, ax_values=()):
    """Fail closed before an acceptance screenshot is retained."""
    for value in ax_values:
        reject_sensitive_text(value)
    if ocr_text:
        reject_sensitive_text(ocr_text)
    return True


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
