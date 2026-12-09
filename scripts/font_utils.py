#!/usr/bin/env python3
"""Cross-platform font discovery, CJK-safe fallback resolution, and text metric utilities."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CJK_RE = re.compile(r"[\u3000-\u303F\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")

LATIN_PREFERRED = [
    "Arial",
    "Helvetica",
    "Liberation Sans",
    "DejaVu Sans",
    "Noto Sans",
    "Nimbus Sans",
    "Times New Roman",
    "Liberation Serif",
    "Calibri",
    "Segoe UI",
]

CJK_PREFERRED = [
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Droid Sans Fallback",
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
    "Hiragino Sans GB",
]


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def discover_system_fonts() -> Dict[str, object]:
    """Discover installed font families via fc-list, Matplotlib fontManager, or Windows Fonts."""
    families: List[str] = []
    methods: List[str] = []
    seen = set()

    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            proc = subprocess.run([fc_list, ":", "family"], capture_output=True, text=True, timeout=15, check=False)
            if proc.returncode == 0 and proc.stdout:
                for line in proc.stdout.splitlines():
                    for part in line.split(","):
                        name = part.strip()
                        if name and name not in seen:
                            seen.add(name)
                            families.append(name)
                methods.append("fc-list")
        except Exception:
            pass

    try:
        from matplotlib import font_manager  # type: ignore

        for fe in font_manager.fontManager.ttflist:
            if fe.name and fe.name not in seen:
                seen.add(fe.name)
                families.append(fe.name)
        methods.append("matplotlib")
    except Exception:
        pass

    if not families and os.name == "nt":
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if win_fonts.exists():
            win_map = {
                "arial.ttf": "Arial",
                "times.ttf": "Times New Roman",
                "msyh.ttc": "Microsoft YaHei",
                "simhei.ttf": "SimHei",
                "calibri.ttf": "Calibri",
            }
            for f in win_fonts.iterdir():
                mapped = win_map.get(f.name.lower())
                if mapped and mapped not in seen:
                    seen.add(mapped)
                    families.append(mapped)
            methods.append("windows-fonts-dir")

    families_sorted = sorted(families)
    lower_map = {f.lower(): f for f in families_sorted}
    matched_latin = [lower_map[c.lower()] for c in LATIN_PREFERRED if c.lower() in lower_map]
    matched_cjk = [lower_map[c.lower()] for c in CJK_PREFERRED if c.lower() in lower_map]
    if not matched_cjk:
        for fam in families_sorted:
            fl = fam.lower()
            if any(k in fl for k in ("cjk", "noto sans sc", "han sans", "wenquanyi", "yahei", "simhei", "pingfang", "heiti")):
                matched_cjk.append(fam)

    return {
        "methods": methods,
        "total_families": len(families_sorted),
        "latin_available": matched_latin,
        "cjk_available": matched_cjk[:10],
        "recommended_latin": matched_latin[0] if matched_latin else "DejaVu Sans",
        "recommended_cjk": matched_cjk[0] if matched_cjk else None,
    }


def build_matplotlib_font_list(
    need_cjk: bool,
    preferred: Optional[List[str]] = None,
    font_info: Optional[Dict[str, object]] = None,
) -> Tuple[List[str], Dict[str, object]]:
    """Build ordered Matplotlib font.sans-serif list ensuring Latin & CJK glyph coverage."""
    info = font_info or discover_system_fonts()
    latin_avail: List[str] = list(info.get("latin_available", []))  # type: ignore[arg-type]
    cjk_avail: List[str] = list(info.get("cjk_available", []))  # type: ignore[arg-type]
    all_lower = {f.lower(): f for f in (latin_avail + cjk_avail)}

    ordered: List[str] = []
    missing_requested: List[str] = []

    if need_cjk:
        # Prepend installed CJK font so Chinese glyphs never render as tofu boxes
        for cf in cjk_avail[:2]:
            if cf not in ordered:
                ordered.append(cf)

    for cand in (preferred or []):
        if cand.lower() in all_lower:
            fam = all_lower[cand.lower()]
            if fam not in ordered:
                ordered.append(fam)
        else:
            missing_requested.append(cand)

    for lf in latin_avail[:3]:
        if lf not in ordered:
            ordered.append(lf)

    for fb in ("DejaVu Sans", "Liberation Sans", "Arial"):
        if fb not in ordered:
            ordered.append(fb)

    meta = {
        "font_list": ordered,
        "primary_font": ordered[0],
        "need_cjk": need_cjk,
        "cjk_font_installed": bool(cjk_avail),
        "missing_requested_fonts": missing_requested,
        "methods": info.get("methods", []),
    }
    return ordered, meta


def main() -> int:
    print(json.dumps(discover_system_fonts(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
