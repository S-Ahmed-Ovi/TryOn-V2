"""A small, dependency-free User-Agent reader for analytics: device class, operating system and browser family.
It is deliberately coarse (no versions, no fingerprinting): analytics only needs 'mobile / tablet / desktop'."""
from __future__ import annotations

import re


def parse(ua: str | None) -> dict:
    s = (ua or "")[:512]
    low = s.lower()
    if not s:
        return {"device": "unknown", "os": "", "browser": ""}
    if re.search(r"bot|crawler|spider|headlesschrome|lighthouse", low):
        device = "bot"
    elif "ipad" in low or ("android" in low and "mobile" not in low) or "tablet" in low:
        device = "tablet"
    elif re.search(r"iphone|ipod|android.*mobile|windows phone|mobile safari|opera mini", low):
        device = "mobile"
    elif "macintosh" in low and "mobile" in low:
        device = "tablet"                                 # iPadOS 13+ desktop-class UA with a Mobile token
    else:
        device = "desktop"
    if "windows" in low:
        os_ = "Windows"
    elif "iphone" in low or "ipad" in low or "ipod" in low:
        os_ = "iOS"
    elif "android" in low:
        os_ = "Android"
    elif "mac os x" in low or "macintosh" in low:
        os_ = "macOS"
    elif "cros" in low:
        os_ = "ChromeOS"
    elif "linux" in low:
        os_ = "Linux"
    else:
        os_ = "Other"
    if "edg/" in low:
        browser = "Edge"
    elif "opr/" in low or "opera" in low:
        browser = "Opera"
    elif "samsungbrowser" in low:
        browser = "Samsung Internet"
    elif "firefox/" in low or "fxios" in low:
        browser = "Firefox"
    elif "crios" in low or "chrome/" in low:
        browser = "Chrome"
    elif "safari/" in low:
        browser = "Safari"
    else:
        browser = "Other"
    return {"device": device, "os": os_, "browser": browser}
