#!/usr/bin/env python3
"""Evidence-first data, PDF, SVG, and Office profiler for scientific chart cases.

Computes SHA-256 hashes of every source file, extracts real tabular schemas/values/NAs/
outliers/scale spans/category inconsistencies, reads real PDF text (detecting scanned PDFs),
inspects existing SVG chart DOMs for source-preserving editing, and probes runtime tools.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from font_utils import discover_system_fonts  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_environment() -> Dict[str, Any]:
    cli_tools = [
        "inkscape", "rsvg-convert", "chromium", "chromium-browser", "google-chrome",
        "libreoffice", "soffice", "pdftotext", "pdftoppm", "tesseract",
        "xelatex", "pdflatex", "fc-list",
    ]
    py_mods = [
        "matplotlib", "numpy", "pandas", "scipy", "seaborn", "PIL",
        "openpyxl", "fitz", "pdfplumber", "pypdf", "cairosvg", "playwright",
        "pptx", "docx", "yaml", "jsonschema",
    ]
    return {
        "python_version": sys.version.split()[0],
        "cli": {t: shutil.which(t) for t in cli_tools},
        "python_packages": {m: (importlib.util.find_spec(m) is not None) for m in py_mods},
        "fonts": discover_system_fonts(),
    }


def parse_number(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("na", "n/a", "nan", "null", "none", "-", "—"):
        return None
    try:
        v = float(s.replace(",", ""))
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def profile_rows(sheet_name: str, headers: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Deep quality profile: missingness, mixed types, IQR outliers, scale span, category typos."""
    col_profiles: Dict[str, Any] = {}
    anomalies: List[str] = []

    for col in headers:
        raw_vals = [r.get(col) for r in rows]
        missing_rows = []
        non_empty_pairs = []
        for idx, v in enumerate(raw_vals, start=2):  # 1-based CSV row with header at row 1
            s = "" if v is None else str(v).strip()
            if not s or s.lower() in ("na", "n/a", "nan", "null", "none"):
                missing_rows.append(idx)
            else:
                non_empty_pairs.append((idx, s))

        nums = []
        non_num_strs = []
        for ridx, s in non_empty_pairs:
            num = parse_number(s)
            if num is not None:
                nums.append((ridx, num))
            else:
                non_num_strs.append((ridx, s))

        if nums and len(nums) >= max(1, int(0.8 * len(non_empty_pairs))):
            vals = sorted(v for _, v in nums)
            n = len(vals)
            q1 = vals[int(0.25 * (n - 1))]
            med = vals[int(0.50 * (n - 1))]
            q3 = vals[int(0.75 * (n - 1))]
            iqr = q3 - q1
            mean_v = sum(vals) / n
            sd_v = math.sqrt(sum((x - mean_v) ** 2 for x in vals) / max(1, n - 1)) if n > 1 else 0.0
            lo_fence = q1 - 1.5 * iqr
            hi_fence = q3 + 1.5 * iqr
            outliers = [{"row": ridx, "value": v} for ridx, v in nums if iqr > 0 and (v < lo_fence or v > hi_fence)]
            pos_vals = [v for v in vals if v > 0]
            non_pos_count = sum(1 for v in vals if v <= 0)
            span_ratio = round(max(pos_vals) / min(pos_vals), 2) if (len(pos_vals) >= 2 and min(pos_vals) > 0) else None

            if non_num_strs:
                anomalies.append(
                    f"Column '{col}' is mostly numeric ({len(nums)}/{len(non_empty_pairs)}) but has non-numeric entries: {non_num_strs[:5]}"
                )
            if span_ratio and span_ratio >= 1000:
                anomalies.append(
                    f"Column '{col}' spans {span_ratio}x across positive values ({min(pos_vals)} to {max(pos_vals)}); verify whether log scale is appropriate."
                )
            if outliers:
                anomalies.append(f"Column '{col}' has {len(outliers)} IQR outlier(s): {outliers[:5]} (do NOT silently drop).")
            if missing_rows:
                anomalies.append(f"Column '{col}' has {len(missing_rows)} missing value(s) at row(s) {missing_rows[:10]}.")

            col_profiles[col] = {
                "dtype": "numeric",
                "non_null": len(nums),
                "missing_count": len(missing_rows),
                "missing_rows": missing_rows[:15],
                "min": vals[0],
                "q1": round(q1, 6),
                "median": round(med, 6),
                "q3": round(q3, 6),
                "max": vals[-1],
                "mean": round(mean_v, 6),
                "sd": round(sd_v, 6),
                "non_positive_count": non_pos_count,
                "positive_span_ratio": span_ratio,
                "outliers_iqr": outliers[:10],
                "mixed_non_numeric": non_num_strs[:5],
            }
        else:
            counts: Dict[str, int] = {}
            lower_groups: Dict[str, List[str]] = {}
            for _, s in non_empty_pairs:
                counts[s] = counts.get(s, 0) + 1
                key = re.sub(r"\s+", " ", s.lower())
                if s not in lower_groups.setdefault(key, []):
                    lower_groups[key].append(s)
            case_dups = [variants for variants in lower_groups.values() if len(variants) > 1]
            if case_dups:
                anomalies.append(
                    f"Column '{col}' has case/whitespace variants that may represent the same entity: {case_dups}"
                )
            if missing_rows:
                anomalies.append(f"Column '{col}' has {len(missing_rows)} missing value(s) at row(s) {missing_rows[:10]}.")
            col_profiles[col] = {
                "dtype": "categorical",
                "non_null": len(non_empty_pairs),
                "missing_count": len(missing_rows),
                "unique_count": len(counts),
                "value_counts": dict(list(counts.items())[:30]),
                "case_whitespace_variants": case_dups,
            }

    return {
        "sheet": sheet_name,
        "columns": headers,
        "row_count": len(rows),
        "column_profiles": col_profiles,
        "anomalies": anomalies,
        "sample_rows": rows[:8],
    }


def extract_table(path: Path) -> Dict[str, Any]:
    ext = path.suffix.lower()
    out: Dict[str, Any] = {"kind": "table", "format": ext.lstrip("."), "sheets": [], "warnings": []}
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                sample = f.read(4096)
                f.seek(0)
                if ext == ".csv":
                    try:
                        delim = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
                    except csv.Error:
                        delim = ","
                reader = csv.DictReader(f, delimiter=delim)
                headers = list(reader.fieldnames or [])
                rows = list(reader)
            out["sheets"].append(profile_rows("default", headers, rows))
        except Exception as exc:
            out["warnings"].append(f"Tabular read failed: {exc}")
        return out

    if ext in (".xlsx", ".xlsm", ".xls"):
        if importlib.util.find_spec("openpyxl") is not None and ext != ".xls":
            try:
                import openpyxl  # type: ignore

                wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    all_rows = list(ws.iter_rows(values_only=True))
                    if not all_rows:
                        continue
                    headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(all_rows[0])]
                    drows = [
                        {headers[i]: (r[i] if i < len(r) else None) for i in range(len(headers))}
                        for r in all_rows[1:]
                        if any(v is not None for v in r)
                    ]
                    out["sheets"].append(profile_rows(sname, headers, drows))
                wb.close()
                return out
            except Exception as exc:
                out["warnings"].append(f"openpyxl failed: {exc}")
        if importlib.util.find_spec("pandas") is not None:
            try:
                import pandas as pd  # type: ignore

                xls = pd.ExcelFile(str(path))
                for sname in xls.sheet_names:
                    df = xls.parse(sname)
                    headers = [str(c) for c in df.columns]
                    drows = df.where(df.notna(), None).to_dict(orient="records")
                    out["sheets"].append(profile_rows(sname, headers, drows))
                return out
            except Exception as exc:
                out["warnings"].append(f"pandas Excel read failed: {exc}")
        out["warnings"].append("Neither openpyxl nor pandas succeeded on Excel workbook.")
    return out


def extract_pdf(path: Path, max_chars: int = 32000) -> Dict[str, Any]:
    info: Dict[str, Any] = {"kind": "pdf", "extractor": None, "pages": 0, "page_texts": [], "truncated": False, "warnings": []}
    if importlib.util.find_spec("fitz") is not None:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            info["extractor"] = "pymupdf"
            info["pages"] = len(doc)
            total = 0
            for idx, page in enumerate(doc, start=1):
                txt = (page.get_text("text") or "").strip()
                if total + len(txt) > max_chars:
                    txt = txt[: max(0, max_chars - total)]
                    info["truncated"] = True
                info["page_texts"].append({"page": idx, "chars": len(txt), "text": txt})
                total += len(txt)
                if info["truncated"]:
                    break
            doc.close()
            if sum(p["chars"] for p in info["page_texts"]) < 40 and info["pages"] > 0:
                info["warnings"].append("PDF appears scanned/image-only; run pdftoppm + tesseract OCR.")
            return info
        except Exception as exc:
            info["warnings"].append(f"pymupdf failed: {exc}")

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        proc = subprocess.run([pdftotext, "-layout", str(path), "-"], capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode == 0:
            info["extractor"] = "pdftotext"
            pages = [p.strip() for p in proc.stdout.split("\x0c") if p.strip()]
            info["pages"] = len(pages)
            total = 0
            for idx, txt in enumerate(pages, start=1):
                if total + len(txt) > max_chars:
                    txt = txt[: max(0, max_chars - total)]
                    info["truncated"] = True
                info["page_texts"].append({"page": idx, "chars": len(txt), "text": txt})
                total += len(txt)
                if info["truncated"]:
                    break
            return info
    info["warnings"].append("No PDF extractor succeeded.")
    return info


def extract_svg(path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {"kind": "svg", "viewBox": None, "layers": [], "text_elements": [], "colors": [], "warnings": []}
    try:
        root = ET.parse(str(path)).getroot()
        info["viewBox"] = root.attrib.get("viewBox")
        colors = set()
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            if tag == "g" and el.attrib.get("id"):
                info["layers"].append(el.attrib["id"])
            if tag == "text":
                txt = "".join(el.itertext()).strip()
                if txt:
                    info["text_elements"].append({"id": el.attrib.get("id"), "text": txt})
            for attr in ("fill", "stroke"):
                v = el.attrib.get(attr, "")
                if v.startswith("#"):
                    colors.add(v.upper())
            st = el.attrib.get("style", "")
            for m in re.findall(r"#[0-9a-fA-F]{6}", st):
                colors.add(m.upper())
        info["colors"] = sorted(colors)[:30]
        if not info["text_elements"]:
            info["warnings"].append("SVG has 0 <text> nodes (text may have been converted to paths).")
    except Exception as exc:
        info["warnings"].append(f"SVG parse failed: {exc}")
    return info


def extract_office(path: Path) -> Dict[str, Any]:
    ext = path.suffix.lower()
    info: Dict[str, Any] = {"kind": ext.lstrip("."), "sections": [], "warnings": []}
    try:
        with zipfile.ZipFile(str(path), "r") as zf:
            names = sorted(zf.namelist())
            targets = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")] if ext == ".pptx" else [
                n for n in names if n == "word/document.xml"
            ]
            for t in targets:
                root = ET.fromstring(zf.read(t))
                texts = [e.text.strip() for e in root.iter() if e.tag.endswith("}t") and e.text and e.text.strip()]
                info["sections"].append({"part": t, "text": " ".join(texts)})
    except Exception as exc:
        info["warnings"].append(f"Office parse failed: {exc}")
    return info


def inspect_case(input_dir: Path, resources_yaml: Optional[Path] = None) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "input_dir": str(input_dir),
        "case_id": None,
        "case_json": None,
        "output_contract": None,
        "task_md_excerpt": None,
        "resources_yaml_text": None,
        "files": [],
        "detected_modes": [],
        "environment": probe_environment(),
        "warnings": [],
    }
    if not input_dir.exists():
        report["warnings"].append(f"Input directory missing: {input_dir}")
        return report

    cj_path = input_dir / "case.json"
    if cj_path.exists():
        try:
            cj = json.loads(cj_path.read_text(encoding="utf-8-sig"))
            report["case_json"] = cj
            report["case_id"] = cj.get("case_id") or cj.get("id")
            report["output_contract"] = cj.get("output_contract")
        except Exception as exc:
            report["warnings"].append(f"Failed parsing case.json: {exc}")

    for cand in (input_dir / "task.md", Path("/input/task.md"), Path("task.md")):
        if cand.exists():
            report["task_md_excerpt"] = cand.read_text(encoding="utf-8", errors="replace")[:8000]
            break

    for rc in ([resources_yaml] if resources_yaml else [Path("environment/resources.yaml"), Path("/environment/resources.yaml")]):
        if rc and rc.exists():
            report["resources_yaml_text"] = rc.read_text(encoding="utf-8", errors="replace")[:8000]
            break

    has_table = False
    has_svg = False
    for fpath in sorted(p for p in input_dir.rglob("*") if p.is_file()):
        rel = fpath.relative_to(input_dir).as_posix()
        ext = fpath.suffix.lower()
        entry: Dict[str, Any] = {
            "relative_path": rel,
            "size_bytes": fpath.stat().st_size,
            "sha256": sha256_file(fpath),
            "ext": ext,
        }
        if ext in (".csv", ".tsv", ".xlsx", ".xlsm", ".xls"):
            has_table = True
            entry["extracted"] = extract_table(fpath)
        elif ext == ".pdf":
            entry["extracted"] = extract_pdf(fpath)
        elif ext == ".svg":
            has_svg = True
            entry["extracted"] = extract_svg(fpath)
        elif ext in (".pptx", ".docx"):
            entry["extracted"] = extract_office(fpath)
        elif ext in (".json", ".yaml", ".yml", ".md", ".txt", ".py", ".r", ".tex"):
            raw = fpath.read_text(encoding="utf-8", errors="replace")
            info_txt: Dict[str, Any] = {"kind": ext.lstrip("."), "chars": len(raw), "preview": raw[:16000]}
            if ext == ".json":
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                        has_table = True
                        info_txt["table_profile"] = profile_rows("json_array", list(parsed[0].keys()), parsed)
                except Exception:
                    pass
            entry["extracted"] = info_txt
        else:
            entry["extracted"] = {"kind": "other"}
        report["files"].append(entry)

    if has_table:
        report["detected_modes"].append("source_value_chart")
    if has_svg:
        report["detected_modes"].append("source_preserving_svg_edit")
    if not report["detected_modes"]:
        report["detected_modes"].append("pdf_or_text_grounded_chart")

    return report


def write_summary_md(report: Dict[str, Any], out_md: Path) -> None:
    lines = [
        f"# Data & Case Intake Summary (`{report.get('case_id') or 'unknown'}`)",
        "",
        f"- **Input directory**: `{report['input_dir']}`",
        f"- **Detected modes**: `{', '.join(report.get('detected_modes', []))}`",
        f"- **Files inventoried**: {len(report.get('files', []))}",
        "",
        "## Source Files & Hashes",
    ]
    for f in report.get("files", []):
        ext_d = f.get("extracted", {})
        kind = ext_d.get("kind", f["ext"])
        detail = f"sha256=`{f['sha256'][:12]}...`"
        if kind == "table" and ext_d.get("sheets"):
            s0 = ext_d["sheets"][0]
            detail += f", rows={s0['row_count']}, cols={s0['columns']}"
            if s0["anomalies"]:
                detail += f", anomalies={len(s0['anomalies'])}"
        elif kind == "pdf":
            detail += f", pages={ext_d.get('pages')}, extractor={ext_d.get('extractor')}"
        elif kind == "svg":
            detail += f", texts={len(ext_d.get('text_elements', []))}, layers={len(ext_d.get('layers', []))}"
        lines.append(f"- `{f['relative_path']}` ({f['size_bytes']} B, {kind}) — {detail}")
        if kind == "table":
            for sh in ext_d.get("sheets", []):
                for an in sh.get("anomalies", [])[:5]:
                    lines.append(f"  - Anomaly [{sh['sheet']}]: {an}")

    env = report.get("environment", {})
    fonts = env.get("fonts", {})
    lines += [
        "",
        "## Runtime Capabilities",
        f"- **Python**: `{env.get('python_version')}`",
        f"- **Packages**: `{', '.join(k for k, v in env.get('python_packages', {}).items() if v)}`",
        f"- **CLI tools**: `{', '.join(k for k, v in env.get('cli', {}).items() if v)}`",
        f"- **Fonts**: Latin=`{fonts.get('recommended_latin')}`, CJK=`{fonts.get('recommended_cjk')}`",
    ]
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_pdf_region(pdf_path: Path, page_num: int, out_png: Path, dpi: int, crop_rect: Optional[List[float]] = None) -> Dict[str, Any]:
    """Render one specific PDF page (or cropped rect in points) to PNG for visual inspection."""
    import fitz  # type: ignore

    with fitz.open(str(pdf_path)) as doc:
        if not 1 <= page_num <= len(doc):
            raise ValueError(f"Page {page_num} out of range 1..{len(doc)}")
        page = doc[page_num - 1]
        clip = None
        if crop_rect:
            r = fitz.Rect(crop_rect) & page.rect
            if r.is_empty:
                raise ValueError(f"Empty crop rect {crop_rect} on page {page_num}")
            clip = r
        pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_png))
        return {
            "status": "ok",
            "pdf": str(pdf_path),
            "pdf_sha256": sha256_file(pdf_path),
            "page": page_num,
            "page_size_pt": [round(page.rect.width, 2), round(page.rect.height, 2)],
            "crop_rect_pt": [round(clip.x0, 2), round(clip.y0, 2), round(clip.x1, 2), round(clip.y1, 2)] if clip else None,
            "dpi": dpi,
            "out_png": str(out_png),
            "pixel_size": [pix.width, pix.height],
        }


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect scientific chart case data, PDFs, SVGs, and environment.")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--resources-yaml", default=None)
    ap.add_argument("--out-json", default="/app/work/data_intake.json")
    ap.add_argument("--out-md", default="/app/work/data_intake_summary.md")
    ap.add_argument("--render-pdf", default=None, help="Optional: render one PDF page/crop instead of full dir intake.")
    ap.add_argument("--page", type=int, default=1, help="1-based page number for --render-pdf.")
    ap.add_argument("--crop-rect", type=float, nargs=4, default=None, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--dpi", type=int, default=220)
    ap.add_argument("--out-png", default=None, help="Output PNG path for --render-pdf.")
    args = ap.parse_args()

    if args.render_pdf:
        if not args.out_png:
            ap.error("--render-pdf requires --out-png")
        receipt = render_pdf_region(Path(args.render_pdf), args.page, Path(args.out_png), args.dpi, args.crop_rect)
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
        return 0

    res = inspect_case(Path(args.input_dir), Path(args.resources_yaml) if args.resources_yaml else None)
    oj = Path(args.out_json)
    oj.parent.mkdir(parents=True, exist_ok=True)
    oj.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    om = Path(args.out_md)
    om.parent.mkdir(parents=True, exist_ok=True)
    write_summary_md(res, om)

    print(
        json.dumps(
            {
                "status": "ok",
                "case_id": res.get("case_id"),
                "files": len(res.get("files", [])),
                "detected_modes": res.get("detected_modes"),
                "out_json": str(oj),
                "out_md": str(om),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
