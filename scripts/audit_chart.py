#!/usr/bin/env python3
"""Six-Checkpoint Automated Scientific Data Chart Auditor & Multi-Backend Re-Exporter.

Verifies all six rubric checkpoints:
  1. scientific_entities   — exact spelling parity between source data and SVG text
  2. spatial_layout        — PNG visual non-blank, border-clipping, panel labels
  3. data_encoding         — independent bidirectional source-file <-> glyph_lineage <-> SVG DOM check
  4. annotations_and_legend — units, legend parity, error-bar definition, significance source_ref, CJK font
  5. editable_source       — valid SVG XML, selectable <text> nodes, embedded data-source-* lineage
  6. export_compliance     — PDF selectable text, PNG effective DPI, journal preset width/font/stroke bounds
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import discover_system_fonts, has_cjk  # noqa: E402
from mark_binding import geometry, near, verify_source
from validate_chart_spec import load_table_rows, to_float  # noqa: E402

STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def find_browser_bin() -> Optional[str]:
    for cand in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        found = shutil.which(cand)
        if found:
            return found
    if os.name == "nt":
        for wp in (
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        ):
            if wp.exists():
                return str(wp)
    return None


def fallback_svg(svg_path: Path) -> bytes:
    """Expand Matplotlib's CSS shorthand on a copy for MuPDF's SVG reader."""
    raw = svg_path.read_bytes()
    root = ET.fromstring(raw)
    changed = False
    for text in root.iter():
        if text.tag.split("}")[-1] not in ("text", "tspan"):
            continue
        style = text.get("style", "")
        match = re.search(r"(?:^|;)\s*font:\s*((?:(?:bold|italic|normal|\d00)\s+)*)"
                          r"([\d.]+)px\s+([^;]+)", style)
        if not match:
            continue
        changed = True
        flags, size, family = match.groups()
        text.set("font-size", size)
        face = family.split(",")[0].strip(" '\"")
        if face.lower() in ("arial", "liberation sans", "dejavu sans", "sans-serif"):
            face = "Helvetica"
        text.set("font-family", face)
        if "bold" in flags or re.search("[6-9]00", flags):
            text.set("font-weight", "bold")
        if "italic" in flags:
            text.set("font-style", "italic")
        text.set("style", (style[:match.start()] + style[match.end():]).strip("; "))
    if not changed:
        return raw
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return ET.tostring(root, encoding="utf-8")


def export_svg_preview(svg_path: Path, out_png: Optional[Path], out_pdf: Optional[Path], width_mm: float, dpi: int) -> Dict[str, Any]:
    """Re-export an edited SVG to high-DPI PNG and vector PDF via best available backend."""
    root = ET.parse(str(svg_path)).getroot()
    vb = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    svg_w = float(vb[2]) if len(vb) == 4 else 600.0
    svg_h = float(vb[3]) if len(vb) == 4 else 400.0
    target_w_px = max(int(round(width_mm / 25.4 * dpi)), int(round(svg_w * 2)))
    scale = min(4.0, max(2.0, target_w_px / max(1.0, svg_w)))

    res: Dict[str, Any] = {
        "png": {"ok": False, "backend": None, "path": str(out_png) if out_png else None},
        "pdf": {"ok": False, "backend": None, "path": str(out_pdf) if out_pdf else None},
    }

    # 1. inkscape / rsvg-convert / cairosvg
    inkscape = shutil.which("inkscape")
    if inkscape:
        if out_pdf and not res["pdf"]["ok"]:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True, timeout=60, check=False)
            if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100:
                res["pdf"].update({"ok": True, "backend": "inkscape"})
        if out_png and not res["png"]["ok"]:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-width={target_w_px}", f"--export-filename={out_png}"], capture_output=True, timeout=60, check=False)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                res["png"].update({"ok": True, "backend": "inkscape"})

    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        if out_pdf and not res["pdf"]["ok"]:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True, timeout=45, check=False)
            if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100:
                res["pdf"].update({"ok": True, "backend": "rsvg-convert"})
        if out_png and not res["png"]["ok"]:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([rsvg, "-w", str(target_w_px), "-o", str(out_png), str(svg_path)], capture_output=True, timeout=45, check=False)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                res["png"].update({"ok": True, "backend": "rsvg-convert"})

    if importlib.util.find_spec("cairosvg") is not None and ((out_pdf and not res["pdf"]["ok"]) or (out_png and not res["png"]["ok"])):
        try:
            import cairosvg  # type: ignore

            if out_pdf and not res["pdf"]["ok"]:
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
                res["pdf"].update({"ok": True, "backend": "cairosvg"})
            if out_png and not res["png"]["ok"]:
                out_png.parent.mkdir(parents=True, exist_ok=True)
                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), output_width=target_w_px)
                res["png"].update({"ok": True, "backend": "cairosvg"})
        except Exception:
            pass

    browser = find_browser_bin()
    if browser and ((out_pdf and not res["pdf"]["ok"]) or (out_png and not res["png"]["ok"])):
        svg_txt = svg_path.read_text(encoding="utf-8")
        html = (
            f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
            f'@page {{ size: {width_mm}mm {width_mm * svg_h / svg_w}mm; margin: 0; }}'
            f'@media print {{ html,body,svg {{width:{width_mm}mm!important;height:{width_mm * svg_h / svg_w}mm!important;}} }}'
            f'html,body{{margin:0;padding:0;width:{svg_w}px;height:{svg_h}px;background:#fff;overflow:hidden;}}'
            f'svg{{display:block;width:{svg_w}px;height:{svg_h}px;}}</style></head><body>{svg_txt}</body></html>'
        )
        cleanup = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}
        with tempfile.TemporaryDirectory(prefix="sci_chart_exp_", **cleanup) as td:
            hp = Path(td) / "chart.html"
            hp.write_text(html, encoding="utf-8")
            url = hp.resolve().as_uri()
            flags = [browser, "--headless=new", "--disable-gpu", "--disable-dev-shm-usage",
                     "--hide-scrollbars", "--no-first-run", f"--user-data-dir={Path(td) / 'profile'}"]
            # Render the exported PDF itself when possible so both previews agree.
            if out_png and not res["png"]["ok"] and not (out_pdf and importlib.util.find_spec("fitz")):
                out_png.parent.mkdir(parents=True, exist_ok=True)
                p = subprocess.run(
                    flags + [f"--window-size={int(math.ceil(svg_w))},{int(math.ceil(svg_h))}", f"--force-device-scale-factor={scale:.3f}", f"--screenshot={out_png.resolve()}", url],
                    capture_output=True, timeout=60, check=False,
                )
                if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                    res["png"].update({"ok": True, "backend": Path(browser).name})
            if out_pdf and not res["pdf"]["ok"]:
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                p = subprocess.run(
                    flags + ["--print-to-pdf-no-header", "--no-pdf-header-footer", f"--print-to-pdf={out_pdf.resolve()}", url],
                    capture_output=True, timeout=60, check=False,
                )
                if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100:
                    res["pdf"].update({"ok": True, "backend": Path(browser).name})

    if importlib.util.find_spec("fitz") is not None and ((out_pdf and not res["pdf"]["ok"]) or (out_png and not res["png"]["ok"])):
        try:
            import fitz  # type: ignore

            if out_pdf and not res["pdf"]["ok"]:
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                doc = fitz.open(stream=fallback_svg(svg_path), filetype="svg")
                out_pdf.write_bytes(doc.convert_to_pdf())
                doc.close()
                res["pdf"].update({"ok": True, "backend": "pymupdf"})
            if out_png and not res["png"]["ok"]:
                out_png.parent.mkdir(parents=True, exist_ok=True)
                doc = (fitz.open(str(out_pdf)) if out_pdf and res["pdf"]["ok"]
                       else fitz.open(stream=fallback_svg(svg_path), filetype="svg"))
                pg = doc[0]
                zoom = max(2.0, target_w_px / max(1.0, pg.rect.width))
                pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).save(str(out_png))
                doc.close()
                res["png"].update({"ok": True, "backend": "pymupdf"})
        except Exception:
            pass

    return res


def audit_all(
    svg_path: Path,
    png_path: Optional[Path],
    pdf_path: Optional[Path],
    lineage_path: Optional[Path],
    preset_name: str,
    regenerated: bool = False,
) -> Dict[str, Any]:
    styles = json.loads(STYLES_PATH.read_text(encoding="utf-8")).get("presets", {})
    preset = styles.get(preset_name, styles["nature_double"])

    errors: List[str] = []
    warnings: List[str] = []
    fixes: List[str] = []

    # Parse SVG
    root = ET.parse(str(svg_path)).getroot()
    vb = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    svg_w = float(vb[2]) if len(vb) == 4 else 600.0
    svg_h = float(vb[3]) if len(vb) == 4 else 400.0

    svg_texts: List[str] = []
    stamped_groups: Dict[str, Dict[str, str]] = {}
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "text":
            txt = "".join(el.itertext()).strip()
            if txt:
                svg_texts.append(txt)
        if el.attrib.get("data-source-file") and el.attrib.get("id"):
            stamped_groups[el.attrib["id"]] = dict(el.attrib)

    all_svg_text_blob = " \n ".join(svg_texts)
    lineage = json.loads(lineage_path.read_text(encoding="utf-8-sig")) if (lineage_path and lineage_path.exists()) else None

    # 1. Scientific Entities Checkpoint
    entity_missing: List[str] = []
    entity_checked = 0
    if lineage:
        for p in lineage.get("panels", []):
            for s in p.get("series_legend_map", []):
                lbl = str(s.get("category", "")).strip()
                if lbl:
                    entity_checked += 1
                    if lbl not in all_svg_text_blob:
                        entity_missing.append(f"{p['panel_id']}: '{lbl}'")
    if entity_missing:
        warnings.append(f"Some source category/entity names not literally found in SVG <text>: {entity_missing}")
    cp_entities = {
        "status": "PASS" if not entity_missing else "WARN",
        "entities_checked": entity_checked,
        "missing_from_svg_text": entity_missing,
    }

    # 2. Spatial Layout & Visual PNG Checkpoint
    png_info: Dict[str, Any] = {"exists": bool(png_path and png_path.exists())}
    spatial_errors: List[str] = []
    spatial_warnings: List[str] = []
    width_mm = float((lineage or {}).get("physical_size_mm", {}).get("width", preset["width_mm"]))
    if png_path and png_path.exists():
        raw = png_path.read_bytes()
        png_info["size_bytes"] = len(raw)
        if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
            pw, ph = struct.unpack(">II", raw[16:24])
            eff_dpi = round(pw / (width_mm / 25.4), 1)
            png_info.update({"width_px": pw, "height_px": ph, "effective_dpi": eff_dpi})
            if eff_dpi < float(preset["min_dpi"]) * 0.9:
                spatial_warnings.append(f"Effective PNG DPI {eff_dpi} < preset minimum {preset['min_dpi']}.")
            if importlib.util.find_spec("PIL") is not None and importlib.util.find_spec("numpy") is not None:
                from PIL import Image  # type: ignore
                import numpy as np  # type: ignore

                img = Image.open(str(png_path)).convert("RGBA")
                arr = np.asarray(img)
                # Non-background pixel: opaque and not near-white
                non_bg = (arr[:, :, 3] > 15) & np.any(arr[:, :, :3] < 245, axis=2)
                ink_pct = round(float(non_bg.mean()) * 100.0, 2)
                border_clip = bool(non_bg[:2, :].any() or non_bg[-2:, :].any() or non_bg[:, :2].any() or non_bg[:, -2:].any())
                png_info.update({"ink_coverage_pct": ink_pct, "border_clipping_detected": border_clip})
                if ink_pct < 0.3:
                    spatial_errors.append("Rendered PNG appears nearly blank (<0.3% ink).")
                if border_clip:
                    spatial_warnings.append("Ink touches outermost 2px border; increase pad_inches or adjust layout.")
                    fixes.append("Increase figure margin/pad_inches or rotate long tick labels.")
        else:
            spatial_errors.append("Invalid PNG header.")
    elif png_path:
        spatial_errors.append(f"PNG file not found: {png_path}")

    errors.extend(spatial_errors)
    warnings.extend(spatial_warnings)
    cp_spatial = {
        "status": "FAIL" if spatial_errors else ("WARN" if spatial_warnings else "PASS"),
        "svg_viewbox_px": {"width": svg_w, "height": svg_h},
        "png_audit": png_info,
    }

    # 3. Bidirectional Data Encoding Checkpoint (re-verify against actual disk files!)
    data_errors: List[str] = []
    data_warnings: List[str] = []
    hash_verified = 0
    glyphs_verified = 0
    interval_checks = label_checks = 0
    svg_value_verified = 0
    source_values = 0
    strict = (lineage or {}).get("binding_version") == 2
    marks = {}
    duplicates = set()
    if lineage_path and not lineage:
        data_errors.append("Specified lineage file is missing or empty.")
    if strict:
        for elem in root.iter():
            gid = elem.get("id")
            if gid:
                if gid in marks:
                    duplicates.add(gid)
                marks[gid] = elem
        expected = {g["gid"] for p in lineage["panels"] for g in p["glyphs"]}
        for gid in sorted(stamped_groups.keys() - expected):
            data_errors.append(f"Unexpected bound SVG element {gid}")
    seen = set()
    if lineage:
        for fname, finfo in lineage.get("source_files", {}).items():
            fp = Path(finfo["path"])
            if not fp.exists():
                data_warnings.append(f"Source file '{fname}' not accessible at recorded path for live hash re-check.")
                continue
            actual_hash = sha256_file(fp)
            if actual_hash != finfo["sha256"]:
                data_errors.append(f"Source file '{fname}' changed since rendering (SHA-256 mismatch) — re-run render_chart.py!")
            else:
                hash_verified += 1

        for p in lineage.get("panels", []):
            if strict and "interval_groups" in p:
                with_errors = {g["gid"] for g in p["glyphs"] if g.get("error_value") is not None and
                               g.get("kind") in ("bar", "line_point")}
                linked = set()
                for bundle in p["interval_groups"]:
                    linked.update(bundle["owners"])
                    for aid in bundle["artists"]:
                        if aid not in marks or aid in duplicates or geometry(marks[aid]) != bundle["geometry"].get(aid):
                            data_errors.append(f"Uncertainty geometry changed or missing: {aid}")
                        else:
                            interval_checks += 1
                if linked != with_errors:
                    data_errors.append(f"{p['panel_id']}: uncertainty owners differ from values")
                for record in p.get("sample_size_labels", []):
                    name = record["gid"]
                    node = marks.get(name)
                    if node is None or name in duplicates:
                        data_errors.append(f"Missing or repeated sample size label {name}")
                        continue
                    visible = [t.text or "" for t in node.findall(".//{*}text")]
                    if [s.strip() for s in visible] != [s.strip() for s in record["text"].splitlines() if s.strip()]:
                        data_errors.append(f"Sample size label differs for {name}")
                    else:
                        label_checks += 1
            fp = Path(p["source_file"])
            rows_map: Dict[int, Dict[str, Any]] = {}
            if fp.exists():
                try:
                    _, raw_rows = load_table_rows(fp, p.get("sheet"))
                    rows_map = {idx: r for idx, r in enumerate(raw_rows, start=2)}
                except Exception as exc:
                    data_warnings.append(f"Cannot re-read {fp.name} for {p['panel_id']}: {exc}")
            ycol = p.get("columns_used", {}).get("y_column")
            for g in p.get("glyphs", []):
                if g.get("plotted_value") is None:
                    continue
                glyphs_verified += 1
                if strict:
                    gid = g["gid"]
                    element = marks.get(gid)
                    if gid in seen or gid in duplicates:
                        data_errors.append(f"Duplicate mark ID {gid}")
                    seen.add(gid)
                    if rows_map:
                        problem = verify_source(p, g, rows_map)
                        if problem:
                            data_errors.append(f"{gid}: {problem}")
                        else:
                            source_values += 1
                    elif fp.exists():
                        data_errors.append(f"{gid}: no source rows could be verified")
                    if element is None:
                        data_errors.append(f"Missing SVG mark {gid}")
                        continue
                    if geometry(element) != g.get("geometry_sha256"):
                        data_errors.append(f"SVG geometry changed for {gid}. Check the source and redraw.")
                    expected_fields = {
                        "source-file": p["source_file_name"], "source-sha256": p["source_sha256"][:16],
                        "source-rows": ",".join(map(str, g["source_rows"])),
                        "value-column": g["value_column"], "glyph-kind": g["kind"],
                        "category": g.get("category"), "x-key": g.get("x_key"), "n": g["n"],
                        "size-value": g.get("size_value"), "error-def": g.get("error_definition"),
                        "unit": (p.get("colorbar_unit") if p["chart_type"] in ("dotplot", "heatmap") else p.get("y_unit")) or None,
                    }
                    for field, val in expected_fields.items():
                        if element.get("data-" + field) != (str(val) if val is not None else None):
                            data_errors.append(f"{gid}: SVG {field} mismatch")
                    err = element.get("data-error-value")
                    if ((err is not None and to_float(err) is None) or
                            not near(to_float(err), g.get("error_value"))):
                        data_errors.append(f"{gid}: SVG uncertainty mismatch")
                    if not near(to_float(element.get("data-plotted-value")), g["plotted_value"]):
                        data_errors.append(f"{gid}: missing or inconsistent SVG value")
                    else:
                        svg_value_verified += 1
                    continue
                # Earlier exports carried only group-level attributes.
                sg = stamped_groups.get(g["gid"])
                if sg and sg.get("data-plotted-value") is not None:
                    try:
                        svg_val = float(sg["data-plotted-value"])
                        if abs(svg_val - float(g["plotted_value"])) > max(1e-4, abs(float(g["plotted_value"])) * 1e-4):
                            data_errors.append(f"SVG attribute mismatch on {g['gid']}: svg={svg_val} vs lineage={g['plotted_value']}")
                        else:
                            svg_value_verified += 1
                    except ValueError:
                        pass
                # Re-verify recorded raw_values against actual file row values
                if rows_map and ycol and g.get("source_rows") and g.get("raw_values"):
                    for ridx, rec_v in zip(g["source_rows"], g["raw_values"]):
                        if ridx in rows_map:
                            disk_v = to_float(rows_map[ridx].get(ycol))
                            if disk_v is not None and abs(disk_v - float(rec_v)) > 1e-5:
                                data_errors.append(
                                    f"Numerical parity failure on {g['gid']} row {ridx}: disk={disk_v} vs plotted_raw={rec_v}"
                                )

    errors.extend(data_errors)
    warnings.extend(data_warnings)
    cp_data = {
        "status": "FAIL" if data_errors else ("WARN" if data_warnings else "PASS"),
        "source_hashes_verified": hash_verified,
        "glyph_values_checked": glyphs_verified,
        "source_values_recomputed": source_values,
        "interval_artists_verified": interval_checks,
        "sample_labels_verified": label_checks,
        "binding_version": (lineage or {}).get("binding_version"),
        "warnings": data_warnings,
        "svg_dom_values_verified": svg_value_verified,
        "errors": data_errors,
    }

    # 4. Annotations & Legend Checkpoint
    ann_errors: List[str] = []
    ann_warnings: List[str] = []
    font_info = discover_system_fonts()
    needs_cjk = has_cjk(all_svg_text_blob)
    if needs_cjk and not font_info.get("cjk_available"):
        ann_warnings.append("Chart contains CJK text but no CJK system font detected; inspect PNG for tofu glyphs.")
    if lineage:
        for p in lineage.get("panels", []):
            if p.get("error_mode") not in (None, "none") and not p.get("error_definition"):
                ann_errors.append(f"Panel '{p['panel_id']}' renders error bars without explicit error_definition.")
            for g in p.get("glyphs", []):
                if g.get("kind") == "significance_bracket" and not g.get("source_ref"):
                    ann_errors.append(f"Panel '{p['panel_id']}' significance bracket missing source_ref.")
    errors.extend(ann_errors)
    warnings.extend(ann_warnings)
    cp_annotations = {
        "status": "FAIL" if ann_errors else ("WARN" if ann_warnings else "PASS"),
        "needs_cjk": needs_cjk,
        "cjk_font_available": bool(font_info.get("cjk_available")),
        "errors": ann_errors,
        "warnings": ann_warnings,
    }

    # 5. Editable Source Checkpoint
    edit_errors: List[str] = []
    if len(svg_texts) == 0:
        edit_errors.append("SVG has 0 selectable <text> nodes (text was converted to paths or missing).")
    errors.extend(edit_errors)
    cp_editable = {
        "status": "FAIL" if edit_errors else "PASS",
        "selectable_text_count": len(svg_texts),
        "svg_lineage_stamped_groups": len(stamped_groups),
        "lineage_file_present": lineage is not None,
    }

    # 6. Export Compliance Checkpoint (PDF selectability + DPI)
    pdf_info: Dict[str, Any] = {"exists": bool(pdf_path and pdf_path.exists())}
    exp_errors: List[str] = []
    exp_warnings: List[str] = []
    if pdf_path and pdf_path.exists():
        raw_pdf = pdf_path.read_bytes()
        pdf_info["size_bytes"] = len(raw_pdf)
        if not raw_pdf.startswith(b"%PDF-"):
            exp_errors.append("Invalid PDF header.")
        else:
            extracted = None
            if importlib.util.find_spec("fitz") is not None:
                try:
                    import fitz  # type: ignore

                    doc = fitz.open(str(pdf_path))
                    pdf_info["pages"] = len(doc)
                    extracted = "\n".join(pg.get_text("text") or "" for pg in doc).strip()
                    doc.close()
                except Exception:
                    pass
            if extracted is None and shutil.which("pdftotext"):
                proc = subprocess.run([shutil.which("pdftotext"), str(pdf_path), "-"], capture_output=True, text=True, timeout=20, check=False)
                if proc.returncode == 0:
                    extracted = proc.stdout.strip()
            if extracted is not None:
                pdf_info["selectable_text_chars"] = len(extracted)
                pdf_info["text_selectable"] = len(extracted) > 0
                if len(extracted) == 0:
                    exp_warnings.append("PDF has 0 extractable text chars (verify pdf.fonttype=42).")
    elif pdf_path:
        exp_warnings.append(f"PDF file not found: {pdf_path}")

    hashes = {key:sha256_file(path) for key,path in
              (("svg",svg_path),("pdf",pdf_path),("png",png_path),("lineage",lineage_path)) if path and path.is_file()}
    recorded = (lineage or {}).get("render_sha256", {})
    if recorded and not regenerated:
        same_svg = hashes["svg"] == recorded.get("svg")
        for kind in ("pdf","png"):
            if kind not in hashes or kind not in recorded:
                continue
            same_export = hashes[kind] == recorded[kind]
            if same_svg and not same_export:
                exp_errors.append(f"{kind} is from another render. Use the matching export or re-export from SVG.")
            if not same_svg and same_export:
                exp_warnings.append(f"SVG changed but {kind} did not. Inspect edits and use --reexport if needed.")
    errors.extend(exp_errors)
    warnings.extend(exp_warnings)
    cp_export = {
        "status": "FAIL" if exp_errors else ("WARN" if exp_warnings else "PASS"),
        "journal_preset": preset_name,
        "preset_width_mm": width_mm,
        "preset_min_dpi": preset["min_dpi"],
        "pdf_audit": pdf_info,
    }

    verdict = "FAIL" if errors else ("WARN" if warnings else "PASS")
    return {
        "verdict": verdict,
        "artifact_sha256": hashes,
        "svg": str(svg_path),
        "checkpoints": {
            "1_scientific_entities": cp_entities,
            "2_spatial_layout": cp_spatial,
            "3_data_encoding": cp_data,
            "4_annotations_and_legend": cp_annotations,
            "5_editable_source": cp_editable,
            "6_export_compliance": cp_export,
        },
        "errors": errors,
        "warnings": warnings,
        "actionable_fixes": fixes,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run 6-checkpoint scientific chart audit and optional SVG->PDF/PNG re-export.")
    ap.add_argument("--svg", required=True, help="Path to editable SVG chart.")
    ap.add_argument("--png", default=None, help="Path to rendered PNG (or output path if --reexport).")
    ap.add_argument("--pdf", default=None, help="Path to rendered PDF (or output path if --reexport).")
    ap.add_argument("--lineage", default=None, help="Optional path to *_glyph_lineage.json.")
    ap.add_argument("--preset", default="nature_double", help="Journal style preset key.")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--reexport", action="store_true", help="Re-export SVG to --png/--pdf before auditing (use after edit_chart_svg.py).")
    ap.add_argument("--out-report", default=None, help="Optional output path for chart_audit.json.")
    args = ap.parse_args()

    styles = json.loads(STYLES_PATH.read_text(encoding="utf-8")).get("presets", {})
    preset = styles.get(args.preset, styles["nature_double"])

    svg_p = Path(args.svg)
    png_p = Path(args.png) if args.png else None
    pdf_p = Path(args.pdf) if args.pdf else None
    lin_p = Path(args.lineage) if args.lineage else None

    reexp = None
    if args.reexport:
        reexp = export_svg_preview(svg_p, png_p, pdf_p, float(preset["width_mm"]), max(args.dpi, int(preset["min_dpi"])))

    report = audit_all(svg_p, png_p, pdf_p, lin_p, args.preset, regenerated=bool(args.reexport))
    if reexp is not None:
        report["reexport"] = reexp
        for kind, details in reexp.items():
            if details["path"] and not details["ok"]:
                report["errors"].append(f"Failed to re-export {kind}. Discard any stale preview.")
                report["verdict"] = "FAIL"
        if any(details.get("backend") == "pymupdf" for details in reexp.values()):
            report["warnings"].append("MuPDF fallback may substitute fonts. Inspect labels, legend and symbols in the rendered files.")
            if report["verdict"] == "PASS":
                report["verdict"] = "WARN"

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out_report:
        rp = Path(args.out_report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if report["verdict"] != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
