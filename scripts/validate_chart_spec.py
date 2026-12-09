#!/usr/bin/env python3
"""Pre-render hard validation gate for Source-Bound Scientific Chart Spec (chart_spec.json).

Checks before rendering:
1. Required fields, journal preset validity, and source file existence.
2. Exact column existence in actual CSV/TSV/XLSX/JSON files (no hallucinated column names).
3. Entity spelling parity for category_order / x_order against actual source values.
4. Explicit error_definition whenever error bars are requested (SD / SEM / 95% CI / IQR).
5. Strict source_ref grounding on every significance annotation (no fabricated p-values/stars).
6. Log-scale non-positive value check & numeric axis unit presence check.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"


def load_table_rows(path: Path, sheet: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=delim)
            return list(reader.fieldnames or []), list(reader)
    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return list(data[0].keys()), data
        raise ValueError("JSON table must be a non-empty array of objects.")
    if ext in (".xlsx", ".xlsm", ".xls"):
        if importlib.util.find_spec("pandas") is not None:
            import pandas as pd  # type: ignore

            df = pd.read_excel(str(path), sheet_name=sheet or 0)
            return [str(c) for c in df.columns], df.where(df.notna(), None).to_dict(orient="records")
        if importlib.util.find_spec("openpyxl") is not None:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
            ws = wb[sheet] if sheet else wb[wb.sheetnames[0]]
            all_rows = list(ws.iter_rows(values_only=True))
            wb.close()
            headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(all_rows[0])]
            rows = [{headers[i]: (r[i] if i < len(r) else None) for i in range(len(headers))} for r in all_rows[1:]]
            return headers, rows
    raise ValueError(f"Unsupported table format: {ext}")


def to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    if not s or s.lower() in ("na", "n/a", "nan", "null", "none"):
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def apply_filter(rows: List[Dict[str, Any]], filt: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not filt:
        return rows
    kept = []
    for r in rows:
        ok = True
        for col, target in filt.items():
            rv = str(r.get(col, "")).strip()
            if isinstance(target, list):
                if rv not in [str(t).strip() for t in target]:
                    ok = False
                    break
            else:
                if rv != str(target).strip():
                    ok = False
                    break
        if ok:
            kept.append(r)
    return kept


def validate_chart_spec(spec: Dict[str, Any], base_dir: Optional[Path] = None) -> Dict[str, Any]:
    styles = json.loads(STYLES_PATH.read_text(encoding="utf-8")).get("presets", {})
    errors: List[str] = []
    warnings: List[str] = []
    panel_stats: List[Dict[str, Any]] = []

    for req in ("spec_version", "case_id", "title", "panels"):
        if req not in spec or spec[req] in (None, ""):
            errors.append(f"Missing required top-level field: '{req}'.")

    preset_name = spec.get("journal_preset", "nature_double")
    if preset_name not in styles:
        warnings.append(f"Unknown journal_preset '{preset_name}'; will fall back to 'nature_double'.")

    panels = spec.get("panels") or []
    if not isinstance(panels, list) or not panels:
        errors.append("'panels' must be a non-empty list.")
        panels = []

    seen_pids = set()
    for idx, p in enumerate(panels):
        pid = str(p.get("panel_id", f"panel_{idx}"))
        if pid in seen_pids:
            errors.append(f"Duplicate panel_id: '{pid}'.")
        seen_pids.add(pid)

        ctype = str(p.get("chart_type", "")).lower()
        valid_types = {"bar", "grouped_bar", "stacked_bar", "line", "scatter", "box", "violin", "heatmap", "volcano", "dotplot"}
        if ctype not in valid_types:
            errors.append(f"panel[{pid}]: unsupported chart_type '{ctype}'. Allowed: {sorted(valid_types)}")
            continue

        df_rel = p.get("data_file")
        if not df_rel:
            errors.append(f"panel[{pid}]: missing required 'data_file'.")
            continue
        df_path = Path(df_rel)
        if not df_path.exists() and base_dir is not None:
            cand = base_dir / df_rel
            if cand.exists():
                df_path = cand
        if not df_path.exists():
            errors.append(f"panel[{pid}]: data_file not found: '{df_rel}'.")
            continue

        try:
            headers, raw_rows = load_table_rows(df_path, p.get("sheet"))
        except Exception as exc:
            errors.append(f"panel[{pid}]: failed reading '{df_rel}': {exc}")
            continue

        rows = apply_filter(raw_rows, p.get("filter"))
        if not rows:
            errors.append(f"panel[{pid}]: 0 rows remain in '{df_rel}' after applying filter {p.get('filter')}.")
            continue

        # Required columns per chart type
        req_cols = []
        if ctype == "heatmap":
            if p.get("row_label_column"):
                req_cols.append(p["row_label_column"])
            vcols = p.get("value_columns") or []
            if vcols:
                req_cols.extend(vcols)
            elif p.get("x_column") and p.get("y_column") and p.get("color_column"):
                req_cols.extend([p["x_column"], p["y_column"], p["color_column"]])
            else:
                errors.append(f"panel[{pid}]: heatmap requires either (row_label_column + value_columns) or (x_column + y_column + color_column).")
        elif ctype == "dotplot":
            for k in ("x_column", "y_column", "size_column", "color_column"):
                if p.get(k):
                    req_cols.append(p[k])
                else:
                    errors.append(f"panel[{pid}]: dotplot requires '{k}'.")
        else:
            for k in ("x_column", "y_column"):
                if p.get(k):
                    req_cols.append(p[k])
                else:
                    errors.append(f"panel[{pid}]: '{ctype}' requires '{k}'.")
            for opt_k in ("category_column", "error_column", "label_column", "size_column"):
                if p.get(opt_k):
                    req_cols.append(p[opt_k])

        for col in req_cols:
            if col not in headers:
                errors.append(f"panel[{pid}]: column '{col}' does not exist in {df_path.name}. Available: {headers}")

        # Error bar definition hard gate
        err_mode = str(p.get("error_mode", "none")).lower()
        has_err = (err_mode != "none") or bool(p.get("error_column"))
        if has_err:
            if err_mode == "column" and not p.get("error_column"):
                errors.append(f"panel[{pid}]: error_mode='column' requires 'error_column'.")
            if not str(p.get("error_definition", "")).strip():
                errors.append(
                    f"panel[{pid}]: error bars requested ({err_mode}) without explicit 'error_definition' (e.g., 'Mean +/- SD', 'Mean +/- SEM', '95% CI')."
                )

        # Significance source grounding hard gate
        for s_idx, sig in enumerate(p.get("significance") or []):
            sref = sig.get("source_ref")
            if not isinstance(sref, dict) or not (sref.get("file") and sref.get("locator") and sref.get("evidence")):
                errors.append(
                    f"panel[{pid}].significance[{s_idx}]: every significance bracket MUST cite source_ref (file, locator, evidence). Never invent stars."
                )

        # Entity spelling parity check for explicit category_order / x_order
        cat_col = p.get("category_column")
        if cat_col and cat_col in headers and p.get("category_order"):
            actual_cats = {str(r.get(cat_col, "")).strip() for r in rows if r.get(cat_col) is not None and str(r.get(cat_col)).strip()}
            req_cats = [str(c).strip() for c in p["category_order"]]
            missing_in_data = sorted(set(req_cats) - actual_cats)
            missing_in_order = sorted(actual_cats - set(req_cats))
            if missing_in_data:
                errors.append(f"panel[{pid}]: category_order contains entities absent from '{cat_col}': {missing_in_data}")
            if missing_in_order:
                warnings.append(f"panel[{pid}]: actual categories in '{cat_col}' omitted from category_order: {missing_in_order}")

        # Log scale safety check
        if p.get("y_scale") == "log" and p.get("y_column") in headers:
            yvals = [to_float(r.get(p["y_column"])) for r in rows]
            non_pos = [v for v in yvals if v is not None and v <= 0]
            if non_pos:
                warnings.append(f"panel[{pid}]: y_scale='log' requested but '{p['y_column']}' has {len(non_pos)} non-positive value(s); disclose handling in uncertainties.")

        if p.get("x_scale") == "log" and p.get("x_column") in headers:
            xvals = [to_float(r.get(p["x_column"])) for r in rows]
            non_pos = [v for v in xvals if v is not None and v <= 0]
            if non_pos:
                warnings.append(f"panel[{pid}]: x_scale='log' requested but '{p['x_column']}' has {len(non_pos)} non-positive value(s).")

        # Unit disclosure check
        if ctype not in ("heatmap", "volcano") and not (p.get("y_unit") or "(" in str(p.get("y_label", ""))):
            warnings.append(f"panel[{pid}]: y_unit not explicitly specified; verify whether y-axis quantity has a physical unit or ratio label.")
        if ctype == "heatmap" and not p.get("colorbar_label"):
            warnings.append(f"panel[{pid}]: heatmap missing 'colorbar_label' (and unit).")

        panel_stats.append({"panel_id": pid, "chart_type": ctype, "source_file": df_path.name, "filtered_rows": len(rows)})

    verdict = "FAIL" if errors else ("WARN" if warnings else "PASS")
    return {
        "verdict": verdict,
        "case_id": spec.get("case_id"),
        "errors": errors,
        "warnings": warnings,
        "panels_checked": panel_stats,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate a Source-Bound Chart Spec against actual source data files.")
    ap.add_argument("--spec", required=True, help="Path to chart_spec.json.")
    ap.add_argument("--base-dir", default=None, help="Base directory for resolving relative data_file paths.")
    ap.add_argument("--out", default=None, help="Optional output path for validation JSON.")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    base = Path(args.base_dir) if args.base_dir else Path(args.spec).resolve().parent
    res = validate_chart_spec(spec, base)

    payload = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        op = Path(args.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if res["verdict"] != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
