"""Stylesheets for browsers that predate oklch() and color-mix().

The app's CSS is written with oklch() colours. Browsers older than Chrome/Edge 111,
Firefox 113 and Safari 15.4 drop every declaration that uses them, so the page loses
all of its colours. Chrome 109 — the last Chrome on Windows 7/8 — is the case that
matters. For those browsers the server rewrites each stylesheet into plain sRGB
(hex / rgba) on the way out. Modern browsers keep receiving the files untouched.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from threading import Lock

# First version of each engine that understands oklch() and color-mix().
_MODERN = {"chrome": 111, "firefox": 113}
_SAFARI_MODERN = (15, 4)


def needs_legacy(user_agent: str | None) -> bool:
    """True when the browser cannot parse oklch(); unknown browsers get the modern files."""
    ua = user_agent or ""
    if "Firefox/" not in ua:
        match = re.search(r"(?:Chrome|Chromium)/(\d+)", ua)
        if match:
            return int(match.group(1)) < _MODERN["chrome"]
    match = re.search(r"Firefox/(\d+)", ua)
    if match:
        return int(match.group(1)) < _MODERN["firefox"]
    match = re.search(r"Version/(\d+)(?:\.(\d+))?.*Safari/", ua)
    if match and "Chrome/" not in ua:
        return (int(match.group(1)), int(match.group(2) or 0)) < _SAFARI_MODERN
    return False


# --- oklch -> sRGB (Björn Ottosson's OKLab matrices) ---------------------------------

def _oklab_to_linear_srgb(lightness: float, a: float, b: float) -> tuple[float, float, float]:
    l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
    m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
    s_ = lightness - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def _encode(channel: float) -> float:
    channel = min(max(channel, 0.0), 1.0)
    return 12.92 * channel if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055


def oklch_to_rgb(lightness: float, chroma: float, hue: float) -> tuple[int, int, int]:
    """Convert to 8-bit sRGB, lowering chroma (not clipping) when the colour is out of gamut."""
    lightness = min(max(lightness, 0.0), 1.0)
    radians = math.radians(hue)

    def linear(c: float) -> tuple[float, float, float]:
        return _oklab_to_linear_srgb(lightness, c * math.cos(radians), c * math.sin(radians))

    def in_gamut(rgb: tuple[float, float, float]) -> bool:
        return all(-0.0001 <= v <= 1.0001 for v in rgb)

    rgb = linear(chroma)
    if not in_gamut(rgb):
        low, high = 0.0, chroma
        for _ in range(24):
            mid = (low + high) / 2
            low, high = (mid, high) if in_gamut(linear(mid)) else (low, mid)
        rgb = linear(low)
    return tuple(round(_encode(v) * 255) for v in rgb)  # type: ignore[return-value]


def _hex(rgb: tuple[int, int, int], alpha: float = 1.0) -> str:
    if alpha >= 1:
        return "#%02x%02x%02x" % rgb
    return "rgba(%d,%d,%d,%s)" % (*rgb, _number(alpha))


def _number(value: float) -> str:
    return ("%.3f" % value).rstrip("0").rstrip(".") or "0"


_NUM = r"[+-]?(?:\d+\.?\d*|\.\d+)"
_OKLCH = re.compile(
    rf"oklch\(\s*(?P<l>{_NUM}%?|none)\s+(?P<c>{_NUM}%?|none)\s+(?P<h>{_NUM}(?:deg)?|none)"
    rf"\s*(?:/\s*(?P<a>{_NUM}%?|none)\s*)?\)",
    re.IGNORECASE,
)


def _value(token: str, percent_scale: float) -> float:
    if token.lower() == "none":
        return 0.0
    if token.endswith("%"):
        return float(token[:-1]) / 100 * percent_scale
    return float(token.lower().removesuffix("deg"))


def _oklch_match(match: re.Match) -> str:
    alpha = 1.0 if match.group("a") is None else _value(match.group("a"), 1.0)
    rgb = oklch_to_rgb(_value(match.group("l"), 1.0), _value(match.group("c"), 0.4), _value(match.group("h"), 1.0))
    return _hex(rgb, min(max(alpha, 0.0), 1.0))


# --- color-mix() --------------------------------------------------------------------

_NAMED = {"white": (255, 255, 255), "black": (0, 0, 0)}
_COLOR_MIX = re.compile(
    r"color-mix\(\s*in\s+[a-z-]+\s*,\s*(?P<first>var\([^()]*\)|#[0-9a-f]{6}|white|black)\s+(?P<pct>[\d.]+)%\s*,"
    r"\s*(?P<second>var\([^()]*\)|#[0-9a-f]{6}|white|black)\s*\)",
    re.IGNORECASE,
)


def _parse_rgb(token: str) -> tuple[int, int, int] | None:
    token = token.lower()
    if token in _NAMED:
        return _NAMED[token]
    if token.startswith("#"):
        return tuple(int(token[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]
    return None


def _color_mix_match(match: re.Match) -> str:
    first, second, share = match.group("first"), match.group("second"), float(match.group("pct")) / 100
    a, b = _parse_rgb(first), _parse_rgb(second)
    if a and b:  # both known: mix them in sRGB, close enough to the oklch mix for UI tints
        return _hex(tuple(round(x * share + y * (1 - share)) for x, y in zip(a, b)))  # type: ignore[arg-type]
    # A var() cannot be mixed on the server: fall back to whichever side dominates.
    return first if share >= 0.5 else second


def downgrade(css: str) -> str:
    """Rewrite oklch() and color-mix() into colours Chrome 109 understands."""
    css = _OKLCH.sub(_oklch_match, css)
    return _COLOR_MIX.sub(_color_mix_match, css)


_cache: dict[Path, tuple[int, bytes]] = {}
_cache_lock = Lock()


def legacy_bytes(file: Path) -> bytes:
    """The downgraded stylesheet, cached until the source file changes."""
    stamp = file.stat().st_mtime_ns
    with _cache_lock:
        cached = _cache.get(file)
        if cached and cached[0] == stamp:
            return cached[1]
    body = downgrade(file.read_text(encoding="utf-8")).encode("utf-8")
    with _cache_lock:
        _cache[file] = (stamp, body)
    return body
