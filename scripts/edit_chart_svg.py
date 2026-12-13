#!/usr/bin/env python3
"""Non-Destructive Source-Preserving SVG Chart Editor.

Applies declarative JSON patch operations directly to an existing editable SVG chart
(Matplotlib, ggplot2, Inkscape, Illustrator, or custom SVG) without re-plotting data
geometry or converting text to outlines. Emits an element-level edit_changelog.json.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import build_matplotlib_font_list, discover_system_fonts, has_cjk  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)
ET.register_namespace("inkscape", "http://www.inkscape.org/namespaces/inkscape")
ET.register_namespace("sodipodi", "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd")
ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
ET.register_namespace("cc", "http://creativecommons.org/ns#")
ET.register_namespace("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"


def qname(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def local_tag(el: ET.Element) -> str:
    return el.tag.split("}")[-1]


def get_full_text(el: ET.Element) -> str:
    return "".join(el.itertext())


def set_text_preserving_structure(el: ET.Element, new_text: str) -> None:
    tspans = [c for c in list(el) if local_tag(c) == "tspan"]
    if tspans and not (el.text and el.text.strip()):
        lines = new_text.split("\n")
        for idx, ts in enumerate(tspans):
            ts.text = lines[idx] if idx < len(lines) else ""
    else:
        for ts in tspans:
            el.remove(ts)
        el.text = new_text


def parse_style_attr(raw: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for seg in (raw or "").split(";"):
        if ":" in seg:
            k, v = seg.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def format_style_attr(st: Dict[str, str]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in st.items())


def norm_hex(c: str) -> str:
    s = c.strip().lower()
    if len(s) == 4 and s.startswith("#"):
        return "#" + "".join(ch * 2 for ch in s[1:])
    return s


def stamp_provenance(el: ET.Element, sref: Optional[Dict[str, Any]]) -> None:
    if not isinstance(sref, dict):
        return
    if sref.get("file"):
        el.set("data-edit-source-file", str(sref["file"]))
    if sref.get("locator"):
        el.set("data-edit-source-locator", str(sref["locator"]))
    if sref.get("evidence"):
        el.set("data-edit-source-evidence", str(sref["evidence"])[:180])


def apply_chart_edits(svg_path: Path, ops_spec: Dict[str, Any], out_svg: Path) -> Dict[str, Any]:
    styles = json.loads(STYLES_PATH.read_text(encoding="utf-8")).get("presets", {})
    tree = ET.parse(str(svg_path))
    root = tree.getroot()
    total_before = sum(1 for _ in root.iter())
    modified_nodes = set()
    changelog: List[Dict[str, Any]] = []
    errors: List[str] = []

    for idx, op in enumerate(ops_spec.get("operations", []), start=1):
        parent_map = {ch: pr for pr in root.iter() for ch in pr}
        op_type = op.get("op")
        entry: Dict[str, Any] = {
            "index": idx,
            "op": op_type,
            "reason": op.get("reason"),
            "source_ref": op.get("source_ref"),
            "applied": False,
        }

        if op_type == "replace_text":
            tid = op.get("target_id")
            needle = op.get("match_text")
            new_text = str(op.get("new_text", ""))
            exact = bool(op.get("exact", False))
            changes = []

            for el in root.iter():
                if tid and el.attrib.get("id") == tid:
                    before = get_full_text(el)
                    set_text_preserving_structure(el, new_text)
                    stamp_provenance(el, op.get("source_ref"))
                    changes.append({"id": tid, "before": before, "after": new_text})
                    modified_nodes.add(id(el))
                    break
                if not tid and needle and local_tag(el) == "text":
                    before = get_full_text(el)
                    b_strip = before.strip()
                    if (exact and b_strip == needle) or (not exact and needle in before):
                        after = new_text if exact else before.replace(needle, new_text)
                        set_text_preserving_structure(el, after)
                        stamp_provenance(el, op.get("source_ref"))
                        changes.append({"id": el.attrib.get("id"), "before": before, "after": after})
                        modified_nodes.add(id(el))
            if not changes:
                err = f"replace_text matched 0 elements (target_id={tid}, match_text={needle})"
                entry["error"] = err
                errors.append(err)
            else:
                entry["applied"] = True
                entry["changes"] = changes

        elif op_type == "replace_color":
            old_c = norm_hex(str(op.get("old_color", "")))
            new_c = str(op.get("new_color", "")).strip()
            count = 0
            for el in root.iter():
                hit = False
                for attr in ("fill", "stroke"):
                    if attr in el.attrib and norm_hex(el.attrib[attr]) == old_c:
                        el.set(attr, new_c)
                        hit = True
                if "style" in el.attrib:
                    st = parse_style_attr(el.attrib["style"])
                    st_changed = False
                    for prop in ("fill", "stroke"):
                        if prop in st and norm_hex(st[prop]) == old_c:
                            st[prop] = new_c
                            st_changed = True
                    if st_changed:
                        el.set("style", format_style_attr(st))
                        hit = True
                if hit:
                    count += 1
                    modified_nodes.add(id(el))
            if count == 0:
                err = f"replace_color found 0 elements matching '{old_c}'."
                entry["error"] = err
                errors.append(err)
            else:
                entry["applied"] = True
                entry["elements_recolored"] = count
                entry["old_color"] = old_c
                entry["new_color"] = new_c

        elif op_type == "apply_journal_style":
            pname = str(op.get("journal_preset", "nature_double"))
            preset = styles.get(pname, styles["nature_double"])
            all_txt = " ".join(get_full_text(e) for e in root.iter() if local_tag(e) == "text")
            fonts, fmeta = build_matplotlib_font_list(need_cjk=has_cjk(all_txt), preferred=preset.get("preferred_fonts"), font_info=discover_system_fonts())
            font_css = ", ".join(f"'{f}'" if " " in f else f for f in fonts + ["sans-serif"])
            text_updated = 0
            for el in root.iter():
                if local_tag(el) == "text":
                    st = parse_style_attr(el.attrib.get("style", ""))
                    if "font-family" in st or "style" in el.attrib:
                        st["font-family"] = font_css
                        el.set("style", format_style_attr(st))
                    else:
                        el.set("font-family", font_css)
                    text_updated += 1
                    modified_nodes.add(id(el))
            root.set("data-journal-preset", pname)
            entry["applied"] = True
            entry["journal_preset"] = pname
            entry["font_applied"] = fmeta["primary_font"]
            entry["text_elements_updated"] = text_updated

        elif op_type == "set_transparent_background":
            make_trans = bool(op.get("transparent", True))
            changed = 0
            for el in root.iter():
                eid = el.attrib.get("id", "")
                if eid in ("patch_1", "layer-background"):
                    for sub in el.iter():
                        if local_tag(sub) in ("path", "rect"):
                            st = parse_style_attr(sub.attrib.get("style", ""))
                            if "fill" in st or sub.attrib.get("fill"):
                                new_fill = "none" if make_trans else "#ffffff"
                                if "fill" in st:
                                    st["fill"] = new_fill
                                    sub.set("style", format_style_attr(st))
                                else:
                                    sub.set("fill", new_fill)
                                changed += 1
                                modified_nodes.add(id(sub))
            entry["applied"] = changed > 0
            entry["background_elements_updated"] = changed
            if changed == 0:
                entry["note"] = "No standard patch_1 / layer-background fill found."

        elif op_type == "update_attr":
            tid = op.get("target_id")
            el = next((e for e in root.iter() if tid and e.attrib.get("id") == tid), None)
            if el is None:
                err = f"update_attr target_id='{tid}' not found."
                entry["error"] = err
                errors.append(err)
            else:
                before = dict(el.attrib)
                for k, v in (op.get("attrs") or {}).items():
                    el.set(str(k), str(v))
                stamp_provenance(el, op.get("source_ref"))
                entry["before"] = before
                entry["after"] = dict(el.attrib)
                entry["applied"] = True
                modified_nodes.add(id(el))

        elif op_type == "move_element":
            tid = op.get("target_id")
            el = next((e for e in root.iter() if tid and e.attrib.get("id") == tid), None)
            if el is None:
                err = f"move_element target_id='{tid}' not found."
                entry["error"] = err
                errors.append(err)
            else:
                dx = float(op.get("dx", 0.0))
                dy = float(op.get("dy", 0.0))
                prev = el.attrib.get("transform", "").strip()
                new_tf = f"{prev} translate({dx:.2f}, {dy:.2f})".strip()
                el.set("transform", new_tf)
                entry["before"] = prev
                entry["after"] = new_tf
                entry["applied"] = True
                modified_nodes.add(id(el))

        elif op_type == "add_annotation_text":
            x = str(op.get("x", 16))
            y = str(op.get("y", 20))
            fs = str(op.get("font_size", 8.5))
            attrs = {"x": x, "y": y, "font-size": fs, "fill": "#0F172A"}
            if op.get("target_id"):
                attrs["id"] = str(op["target_id"])
            attrs.update({str(k): str(v) for k, v in (op.get("attrs") or {}).items()})
            tel = ET.SubElement(root, qname("text"), attrs)
            tel.text = str(op.get("new_text", ""))
            stamp_provenance(tel, op.get("source_ref"))
            entry["applied"] = True
            entry["added"] = {"x": x, "y": y, "text": tel.text}
            modified_nodes.add(id(tel))

        elif op_type == "remove_element":
            tid = op.get("target_id")
            el = next((e for e in root.iter() if tid and e.attrib.get("id") == tid), None)
            if el is None or el not in parent_map:
                err = f"remove_element target_id='{tid}' not found."
                entry["error"] = err
                errors.append(err)
            else:
                parent_map[el].remove(el)
                entry["applied"] = True
                entry["removed_id"] = tid
                modified_nodes.add(id(el))

        elif op_type == "verify_legend_against_table":
            df = op.get("data_file")
            ccol = op.get("category_column")
            fpath = Path(df) if df else Path("")
            if not fpath.exists():
                cand = svg_path.parent / str(df)
                if cand.exists():
                    fpath = cand
            if not fpath.exists() or not ccol:
                err = f"verify_legend_against_table missing file '{df}' or category_column '{ccol}'."
                entry["error"] = err
                errors.append(err)
            else:
                delim = "\t" if fpath.suffix.lower() == ".tsv" else ","
                with fpath.open("r", encoding="utf-8-sig", newline="") as f:
                    cats = sorted({str(r.get(ccol, "")).strip() for r in csv.DictReader(f, delimiter=delim) if str(r.get(ccol, "")).strip()})
                svg_texts = [get_full_text(e).strip() for e in root.iter() if local_tag(e) == "text"]
                missing = [c for c in cats if not any(c in t for t in svg_texts)]
                entry["applied"] = not missing
                entry["table_categories"] = cats
                entry["missing_in_svg"] = missing
                if missing:
                    errors.append(f"Categories in {fpath.name}[{ccol}] missing from SVG text: {missing}")
        else:
            err = f"Unsupported op: {op_type}"
            entry["error"] = err
            errors.append(err)

        changelog.append(entry)

    out_svg.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(out_svg), encoding="utf-8", xml_declaration=True)
    total_after = sum(1 for _ in root.iter())
    preserved_pct = round(max(0.0, 100.0 * (total_before - len(modified_nodes)) / max(1, total_before)), 2)

    return {
        "status": "ok" if not errors else "partial_with_errors",
        "source_svg": str(svg_path),
        "source_sha256": sha256_file(svg_path),
        "edited_svg": str(out_svg),
        "edited_sha256": sha256_file(out_svg),
        "case_id": ops_spec.get("case_id"),
        "operations_total": len(changelog),
        "operations_applied": sum(1 for c in changelog if c.get("applied")),
        "errors": errors,
        "preservation_stats": {
            "total_xml_elements_before": total_before,
            "total_xml_elements_after": total_after,
            "elements_modified": len(modified_nodes),
            "untouched_elements_preserved_pct": preserved_pct,
        },
        "changelog": changelog,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply non-destructive source-preserving edits to an existing SVG chart.")
    ap.add_argument("--svg", required=True, help="Input editable SVG chart.")
    ap.add_argument("--ops", required=True, help="JSON edit operations file.")
    ap.add_argument("--out-svg", required=True, help="Output edited SVG path.")
    ap.add_argument("--out-changelog", default=None, help="Output edit_changelog.json path.")
    args = ap.parse_args()

    ops_spec = json.loads(Path(args.ops).read_text(encoding="utf-8-sig"))
    report = apply_chart_edits(Path(args.svg), ops_spec, Path(args.out_svg))
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out_changelog:
        cp = Path(args.out_changelog)
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
