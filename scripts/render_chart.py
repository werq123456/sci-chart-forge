#!/usr/bin/env python3
"""Source-Bound Scientific Data Chart Renderer with Bidirectional SVG Lineage Injection.

Renders single- or multi-panel publication charts directly from CSV/TSV/XLSX/JSON files
across 10 chart types (bar, grouped_bar, stacked_bar, line, scatter, box, violin, heatmap,
volcano, dotplot) with:
  - Reusable journal style presets (Nature, Cell, Science, IEEE, Grant-CN, Slide)
  - Colorblind-safe palettes & CJK-aware system font resolution
  - 100% editable vector SVG (svg.fonttype='none') and selectable-text PDF (pdf.fonttype=42)
  - Embedded data-source-* XML attributes injected onto every glyph group in the SVG DOM
  - Bidirectional glyph_lineage.json linking every plotted primitive to exact source SHA-256 & rows
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import re
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import build_matplotlib_font_list, discover_system_fonts, has_cjk  # noqa: E402
from mark_binding import bind_marks
from validate_chart_spec import apply_filter, load_table_rows, to_float  # noqa: E402

STYLES_PATH = SKILL_ROOT / "references" / "journal_styles.json"
PALETTES_PATH = SKILL_ROOT / "references" / "palettes.json"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def slug(raw: Any) -> str:
    value = str(raw)
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_") or "item"
    return clean if clean == value else clean + "-" + hashlib.sha256(value.encode()).hexdigest()[:8]


def aggregate_values(vals: List[float], mode: str) -> float:
    import numpy as np  # type: ignore

    if not vals:
        return 0.0
    if mode == "median":
        return float(np.median(vals))
    if mode == "sum":
        return float(np.sum(vals))
    return float(np.mean(vals))


def compute_error(vals: List[float], err_vals: List[float], err_mode: str) -> Optional[float]:
    import numpy as np  # type: ignore

    if err_mode == "none":
        return None
    if err_mode == "column":
        return float(np.mean(err_vals)) if err_vals else None
    if len(vals) < 2:
        return None
    sd = float(np.std(vals, ddof=1))
    if err_mode == "sd":
        return sd
    sem = sd / math.sqrt(len(vals))
    if err_mode == "sem":
        return sem
    if err_mode == "ci95":
        return 1.96 * sem
    return None


def collect_text_for_cjk(spec: Dict[str, Any], panel_rows: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]) -> str:
    parts = [str(spec.get("title", "")), str(spec.get("subtitle", "")), str(spec.get("caption_note", ""))]
    for p, rows in panel_rows:
        for k in ("title", "x_label", "y_label", "legend_title", "colorbar_label", "error_definition"):
            if p.get(k):
                parts.append(str(p[k]))
        for col_k in ("x_column", "category_column", "row_label_column", "label_column"):
            col = p.get(col_k)
            if col:
                for r in rows[:80]:
                    if r.get(col) is not None:
                        parts.append(str(r[col]))
        for vc in p.get("value_columns") or []:
            parts.append(str(vc))
    return " ".join(parts)


def axis_title_with_unit(label: str, unit: Optional[str]) -> str:
    label = str(label or "").strip()
    unit = str(unit or "").strip()
    if unit and f"({unit})" not in label and f"[{unit}]" not in label:
        return f"{label} ({unit})"
    return label


def draw_significance_brackets(
    ax: Any,
    sigs: List[Dict[str, Any]],
    anchor_map: Dict[str, Tuple[float, float]],
    y_top_init: float,
    pid: str,
    lineage_glyphs: List[Dict[str, Any]],
    font_pt: float,
) -> float:
    """Draw non-overlapping source-grounded significance brackets cleanly above plotted data."""
    if not sigs:
        return y_top_init
    y_min, y_max = ax.get_ylim()
    span = max(1e-6, y_top_init - min(0.0, y_min))
    step = span * 0.10
    cur_y = y_top_init + span * 0.06
    for idx, sig in enumerate(sigs):
        ka = str(sig.get("group_a", ""))
        kb = str(sig.get("group_b", ""))
        xg = sig.get("x_group")
        key_a = f"{xg}::{ka}" if xg and f"{xg}::{ka}" in anchor_map else ka
        key_b = f"{xg}::{kb}" if xg and f"{xg}::{kb}" in anchor_map else kb
        if key_a not in anchor_map or key_b not in anchor_map or key_a == key_b:
            raise ValueError(f"{pid}: unresolved comparison {ka} / {kb} for {xg}. Check filters and group names.")
        xa, ya = anchor_map[key_a]
        xb, yb = anchor_map[key_b]
        y_line = max(cur_y, max(ya, yb) + span * 0.05)
        h = span * 0.03
        gid = f"glyph-{slug(pid)}-sig-{idx}"
        ln = ax.plot([xa, xa, xb, xb], [y_line - h, y_line, y_line, y_line - h], color="#0F172A", linewidth=0.95, clip_on=False)[0]
        ln.set_gid(gid)
        lbl = str(sig.get("label", ""))
        ax.text(
            (xa + xb) / 2.0,
            y_line + span * 0.015,
            lbl,
            ha="center",
            va="bottom",
            fontsize=max(6.5, font_pt),
            fontweight="bold",
            color="#0F172A",
        )
        lineage_glyphs.append(
            {
                "gid": gid,
                "kind": "significance_bracket",
                "group_a": ka,
                "group_b": kb,
                "label": lbl,
                "p_value": sig.get("p_value"),
                "source_ref": sig.get("source_ref"),
            }
        )
        cur_y = y_line + step
    return cur_y + span * 0.06


def inject_svg_lineage(
    svg_path: Path,
    lineage: Dict[str, Any],
) -> Dict[str, Any]:
    """Post-process Matplotlib SVG DOM to stamp data-source-* provenance onto every glyph group."""
    tree = ET.parse(str(svg_path))
    root = tree.getroot()

    bind_marks(root, lineage)
    gid_lookup: Dict[str, Dict[str, Any]] = {}
    for p in lineage.get("panels", []):
        sf = p.get("source_file_name", "")
        sh = p.get("source_sha256", "")
        unit = p.get("colorbar_unit" if p["chart_type"] in ("dotplot", "heatmap") else "y_unit") or ""
        for g in p.get("glyphs", []):
            if g["gid"] in gid_lookup:
                raise ValueError(f"Duplicate mark {g['gid']}. Check repeated cells and panel IDs.")
            gid_lookup[g["gid"]] = {**g, "source_file_name": sf, "source_sha256": sh, "unit": unit}

    stamped = 0
    for elem in root.iter():
        eid = elem.attrib.get("id")
        if eid and eid in gid_lookup:
            info = gid_lookup[eid]
            elem.set("data-glyph-kind", str(info.get("kind", "")))
            if info.get("source_file_name"):
                elem.set("data-source-file", str(info["source_file_name"]))
            if info.get("source_sha256"):
                elem.set("data-source-sha256", str(info["source_sha256"])[:16])
            if info.get("source_rows"):
                rows_list = info["source_rows"]
                rows_str = ",".join(map(str, rows_list))
                elem.set("data-source-rows", rows_str)
            for field in ("x_key", "value_column", "size_value"):
                if info.get(field) is not None:
                    elem.set("data-" + field.replace("_", "-"), str(info[field]))
            if info.get("plotted_value") is not None:
                elem.set("data-plotted-value", f"{float(info['plotted_value']):.17g}")
            if info.get("error_value") is not None:
                elem.set("data-error-value", f"{float(info['error_value']):.17g}")
            if info.get("error_definition"):
                elem.set("data-error-def", str(info["error_definition"]))
            if info.get("n") is not None:
                elem.set("data-n", str(info["n"]))
            if info.get("category") is not None:
                elem.set("data-category", str(info["category"]))
            if info.get("unit"):
                elem.set("data-unit", str(info["unit"]))
            stamped += 1

    # Add root provenance attributes
    root.set("data-case-id", str(lineage.get("case_id", "")))
    root.set("data-journal-preset", str(lineage.get("journal_preset", "")))
    root.set("data-spec-version", str(lineage.get("spec_version", "1.0")))
    tree.write(str(svg_path), encoding="utf-8", xml_declaration=True)
    return {"glyphs_recorded": len(gid_lookup), "svg_groups_stamped": stamped}


def render_chart(
    spec: Dict[str, Any],
    out_dir: Path,
    base_dir: Optional[Path] = None,
    preset_override: Optional[str] = None,
    transparent_override: Optional[bool] = None,
) -> Dict[str, Any]:
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    import numpy as np  # type: ignore

    styles = json.loads(STYLES_PATH.read_text(encoding="utf-8")).get("presets", {})
    palettes = json.loads(PALETTES_PATH.read_text(encoding="utf-8"))

    preset_name = preset_override or spec.get("journal_preset", "nature_double")
    preset = styles.get(preset_name, styles["nature_double"])
    pal_name = spec.get("palette") or preset.get("palette", "okabe_ito")
    qual_pal = palettes["qualitative"].get(pal_name, palettes["qualitative"]["okabe_ito"])
    colors = qual_pal["colors"]
    markers = qual_pal["markers"]
    semantic = palettes["semantic"]

    panels = spec["panels"]
    # Load all panel tables upfront with exact 1-based row numbers preserved
    loaded_panels: List[Tuple[Dict[str, Any], Path, str, List[str], List[Tuple[int, Dict[str, Any]]]]] = []
    source_hashes: Dict[str, Dict[str, Any]] = {}

    for p in panels:
        df_rel = p["data_file"]
        df_path = Path(df_rel)
        if not df_path.exists() and base_dir is not None:
            cand = base_dir / df_rel
            if cand.exists():
                df_path = cand
        if not df_path.exists():
            raise FileNotFoundError(f"Source data file not found for panel {p['panel_id']}: {df_rel}")
        fhash = sha256_file(df_path)
        source_key = df_path.name
        if source_key in source_hashes and source_hashes[source_key]["path"] != str(df_path):
            source_key = str(df_path)
        source_hashes[source_key] = {"path": str(df_path), "sha256": fhash, "size_bytes": df_path.stat().st_size}
        for sig in p.get("significance") or []:
            ref = sig.get("source_ref") or {}
            if not ref.get("file"):
                continue
            provenance = Path(ref["file"])
            if not provenance.is_absolute():
                provenance = (base_dir or df_path.parent) / provenance
            if not provenance.is_file():
                if ref.get("row") or ref.get("p_column"):
                    raise ValueError(f"Missing statistics file: {provenance}")
                print(f"Review source locator manually: {provenance}", file=sys.stderr)
                continue
            key = provenance.name
            if key in source_hashes and Path(source_hashes[key]["path"]).resolve() != provenance.resolve():
                key = str(provenance)
            source_hashes[key] = {"path":str(provenance),"sha256":sha256_file(provenance),
                                  "size_bytes":provenance.stat().st_size}
            if "p_column" in ref:
                _, records = load_table_rows(provenance, ref.get("sheet"))
                index = int(ref["row"])-2
                if not 0 <= index < len(records):
                    raise ValueError(f"Invalid statistics row {ref['row']}")
                observed = records[index]
                actual = to_float(observed.get(ref["p_column"]))
                if actual is None or not 0 <= actual <= 1 or not math.isclose(float(sig["p_value"]),actual,rel_tol=1e-10):
                    raise ValueError(f"p-value mismatch at {provenance.name} row {index+2}")
                for column, field in (("group_column","x_group"),("label_column","label")):
                    if column in ref and str(observed.get(ref[column])).strip() != str(sig[field]):
                        raise ValueError(f"Statistics {field} mismatch at {provenance.name} row {index+2}")
        headers, raw_rows = load_table_rows(df_path, p.get("sheet"))
        # Preserve original 1-based CSV row index (header = row 1, first data row = row 2)
        indexed = [(idx, r) for idx, r in enumerate(raw_rows, start=2)]
        filt = p.get("filter")
        if filt:
            kept_dicts = apply_filter([r for _, r in indexed], filt)
            kept_ids = {id(d) for d in kept_dicts}
            indexed = [(idx, r) for idx, r in indexed if id(r) in kept_ids]
        loaded_panels.append((p, df_path, fhash, headers, indexed))

    all_text = collect_text_for_cjk(spec, [(p, [r for _, r in rows]) for p, _, _, _, rows in loaded_panels])
    font_info = discover_system_fonts()
    font_list, font_meta = build_matplotlib_font_list(
        need_cjk=has_cjk(all_text),
        preferred=preset.get("preferred_fonts"),
        font_info=font_info,
    )

    # Configure Matplotlib for 100% editable vector text & clean journal styling
    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = font_list
    plt.rcParams["font.size"] = float(preset["base_font_pt"])
    plt.rcParams["axes.linewidth"] = float(preset["axis_linewidth"])
    plt.rcParams["xtick.major.width"] = float(preset["axis_linewidth"])
    plt.rcParams["ytick.major.width"] = float(preset["axis_linewidth"])
    plt.rcParams["xtick.labelsize"] = float(preset["tick_font_pt"])
    plt.rcParams["ytick.labelsize"] = float(preset["tick_font_pt"])
    plt.rcParams["axes.labelsize"] = float(preset["axis_label_pt"])
    plt.rcParams["legend.fontsize"] = float(preset["legend_font_pt"])

    layout_cfg = spec.get("layout") or {}
    n_panels = len(panels)
    cols = int(layout_cfg.get("cols", min(2, n_panels)))
    rows_grid = int(layout_cfg.get("rows", math.ceil(n_panels / max(1, cols))))

    width_mm = float(spec.get("width_mm", preset["width_mm"]))
    default_h = float(preset["default_height_mm"]) * (1.0 + 0.72 * max(0, rows_grid - 1))
    height_mm = float(spec.get("height_mm", min(default_h, float(preset["max_height_mm"]))))
    dpi = int(spec.get("dpi", preset["dpi"]))
    transparent = bool(spec.get("transparent", False)) if transparent_override is None else transparent_override

    fig = plt.figure(figsize=(width_mm / 25.4, height_mm / 25.4), dpi=dpi, constrained_layout=True)
    if not transparent:
        fig.patch.set_facecolor("#FFFFFF")
    else:
        fig.patch.set_alpha(0.0)

    gs = fig.add_gridspec(
        rows_grid,
        cols,
        width_ratios=layout_cfg.get("width_ratios"),
        height_ratios=layout_cfg.get("height_ratios"),
    )

    if n_panels > 1 and spec.get("title"):
        wrap_w = max(40, int(round((width_mm / 25.4) * 11.5)))
        fig.suptitle(
            textwrap.fill(str(spec["title"]), width=wrap_w),
            fontsize=float(preset["title_font_pt"]) + 1.0,
            fontweight="bold",
            color="#0F172A",
            x=0.02,
            ha="left",
        )

    rng = np.random.default_rng(42)
    panel_lineages: List[Dict[str, Any]] = []
    panel_axes: List[Any] = []
    footer_notes: List[str] = []

    for p_idx, (p, df_path, fhash, headers, indexed_rows) in enumerate(loaded_panels):
        r_i = p_idx // cols
        c_i = p_idx % cols
        ax = fig.add_subplot(gs[r_i, c_i])
        panel_axes.append(ax)
        if not transparent:
            ax.set_facecolor("#FFFFFF")
        else:
            ax.set_facecolor("none")

        pid = str(p.get("panel_id", f"p{p_idx}"))
        plabel = p.get("panel_label") or (chr(65 + p_idx) if n_panels > 1 else None)
        ctype = str(p["chart_type"]).lower()
        err_mode = str(p.get("error_mode", "column" if p.get("error_column") else "none")).lower()
        err_def = str(p.get("error_definition", "") or "").strip()
        agg_mode = str(p.get("aggregate", "mean")).lower()
        explicit_colors: Dict[str, str] = p.get("category_colors") or {}

        glyphs: List[Dict[str, Any]] = []
        series_map: List[Dict[str, Any]] = []
        anchor_map: Dict[str, Tuple[float, float]] = {}
        y_top_data = 0.0

        def get_ordered_unique(col_name: str, explicit_order: Optional[List[str]]) -> List[str]:
            seen: List[str] = []
            for _, r in indexed_rows:
                val = str(r.get(col_name, "")).strip()
                if val and val not in seen:
                    seen.append(val)
            if explicit_order:
                ordered = [x for x in explicit_order if x in seen]
                for x in seen:
                    if x not in ordered:
                        ordered.append(x)
                return ordered
            return seen

        def bind_replicates(collection, parent, xkey, category, row_ids, observations):
            collection.set_gid(parent)
            for row_id, observation in zip(row_ids, observations):
                glyphs.append({
                    "gid": f"{parent}-row-{row_id}", "svg_parent": parent,
                    "kind": "replicate_point", "source_rows": [row_id],
                    "x_key": xkey, "category": category, "plotted_value": observation, "n": 1,
                })

        intervals = []
        count_labels = []

        def interval_artists(container, base, owners):
            # Matplotlib stores the stem collection and the caps apart from the mean.
            identifiers = []
            for category, artists in (("stem", container[2]), ("cap", container[1])):
                for position, artist in enumerate(artists):
                    name = base + ("-err" if category == "stem" and not position else f"-err-{category}-{position}")
                    artist.set_gid(name)
                    identifiers.append(name)
            intervals.append(dict(owners=owners, artists=identifiers))

        # Dispatch chart type
        if ctype in ("bar", "grouped_bar"):
            x_col = p["x_column"]
            y_col = p["y_column"]
            cat_col = p.get("category_column")
            err_col = p.get("error_column")
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            cats = get_ordered_unique(cat_col, p.get("category_order")) if cat_col else [p.get("y_label", y_col)]
            x_idx = np.arange(len(x_cats), dtype=float)
            n_cats = len(cats)
            bar_w = min(0.76 / max(1, n_cats), 0.55 if n_cats == 1 else 0.36)

            for ci, cat in enumerate(cats):
                col_hex = explicit_colors.get(cat, colors[ci % len(colors)])
                cat_total_n = 0
                y_mins, y_maxs = [], []
                for xi, xk in enumerate(x_cats):
                    matched = [
                        (ridx, r)
                        for ridx, r in indexed_rows
                        if str(r.get(x_col, "")).strip() == xk and (not cat_col or str(r.get(cat_col, "")).strip() == cat)
                    ]
                    valid_pairs = [(ridx, to_float(r.get(y_col)), to_float(r.get(err_col)) if err_col else None) for ridx, r in matched]
                    valid_pairs = [(ridx, yv, ev) for ridx, yv, ev in valid_pairs if yv is not None]
                    yvals = [yv for _, yv, _ in valid_pairs]
                    evals = [ev for _, _, ev in valid_pairs if ev is not None]
                    row_ids = [ridx for ridx, _, _ in valid_pairs]
                    cat_total_n += len(yvals)

                    if not yvals:
                        continue
                    plotted = aggregate_values(yvals, agg_mode)
                    err_v = compute_error(yvals, evals, err_mode)
                    xpos = float(x_idx[xi] + (ci - (n_cats - 1) / 2.0) * bar_w)
                    gid = f"glyph-{slug(pid)}-bar-{slug(cat)}-{xi}"
                    bar_color = explicit_colors.get(xk, colors[xi % len(colors)]) if (n_cats == 1 and not cat_col) else col_hex

                    rect = ax.bar(
                        [xpos],
                        [plotted],
                        width=bar_w * 0.88,
                        color=bar_color,
                        edgecolor="#0F172A",
                        linewidth=0.7,
                        label=cat if (cat_col and cat_total_n == len(yvals)) else None,
                        zorder=2,
                    )[0]
                    rect.set_gid(gid)

                    top_here = plotted
                    if err_v is not None:
                        eb = ax.errorbar(
                            [xpos], [plotted], yerr=[err_v], fmt="none",
                            ecolor=semantic["error_bar"], elinewidth=0.95, capsize=2.8, zorder=4,
                        )
                        interval_artists(eb, gid, [gid])
                        top_here = max(top_here, plotted + err_v)

                    if p.get("show_points") and len(yvals) > 1:
                        jitter = rng.uniform(-bar_w * 0.22, bar_w * 0.22, size=len(yvals))
                        sc = ax.scatter(
                            xpos + jitter, yvals, s=max(10, float(preset["marker_size"]) ** 2 * 0.6),
                            color="#FFFFFF", edgecolors="#0F172A", linewidths=0.7, zorder=5,
                        )
                        bind_replicates(sc, f"{gid}-pts", xk, cat if cat_col else xk, row_ids, yvals)
                        top_here = max(top_here, max(yvals))

                    y_top_data = max(y_top_data, top_here)
                    anchor_map[f"{xk}::{cat}"] = (xpos, top_here)
                    if not cat_col:
                        anchor_map[xk] = (xpos, top_here)
                    if len(x_cats) == 1:
                        anchor_map[cat] = (xpos, top_here)

                    if yvals:
                        y_mins.append(min(yvals))
                        y_maxs.append(max(yvals))
                    glyphs.append(
                        {
                            "gid": gid,
                            "kind": "bar",
                            "x_key": xk,
                            "category": cat if cat_col else xk,
                            "source_rows": row_ids,
                            "raw_values": yvals,
                            "plotted_value": plotted,
                            "error_value": err_v if err_v is not None else None,
                            "error_definition": err_def or None,
                            "n": len(yvals),
                        }
                    )
                if cat_col:
                    series_map.append(
                        {"category": cat, "legend_label": cat, "color": col_hex, "marker": "bar", "n": cat_total_n}
                    )
                else:
                    for xi, xk in enumerate(x_cats):
                        cnt = sum(g["n"] for g in glyphs if g["kind"] == "bar" and g["x_key"] == xk)
                        series_map.append(
                            {"category": xk, "legend_label": xk, "color": explicit_colors.get(xk, colors[xi % len(colors)]), "marker": "bar", "n": cnt}
                        )

            tick_labels = []
            for xk in x_cats:
                bars_here = [g for g in glyphs if g["kind"]=="bar" and g["x_key"]==xk]
                label = xk
                if p.get("show_n") and bars_here:
                    counts = [g["n"] for g in bars_here]
                    if not cat_col:
                        label += f"\n(n={counts[0]})"
                    elif len(bars_here)==len(cats) and len(set(counts))==1:
                        label += f"\n(n={counts[0]} each)"
                    else:
                        label += "".join(f"\n{g['category']} n={g['n']}" for g in bars_here)
                tick_labels.append(label)
            ax.set_xticks(x_idx)
            rot = 25 if (len(x_cats) > 5 or any(len(s) > 12 for s in x_cats)) else 0
            tick_objects = ax.set_xticklabels(tick_labels, rotation=rot, ha="right" if rot else "center")
            if p.get("show_n"):
                for xi, (obj, label) in enumerate(zip(tick_objects, tick_labels)):
                    gid_count = f"sample-{slug(pid)}-{xi}"
                    obj.set_gid(gid_count)
                    count_labels.append({"gid":gid_count, "text":label, "x_key":x_cats[xi]})

        elif ctype == "stacked_bar":
            x_col = p["x_column"]
            y_col = p["y_column"]
            cat_col = p["category_column"]
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            cats = get_ordered_unique(cat_col, p.get("category_order"))
            x_idx = np.arange(len(x_cats), dtype=float)
            bottoms = np.zeros(len(x_cats), dtype=float)

            for ci, cat in enumerate(cats):
                col_hex = explicit_colors.get(cat, colors[ci % len(colors)])
                cat_n = 0
                for xi, xk in enumerate(x_cats):
                    matched = [
                        (ridx, to_float(r.get(y_col)))
                        for ridx, r in indexed_rows
                        if str(r.get(x_col, "")).strip() == xk and str(r.get(cat_col, "")).strip() == cat
                    ]
                    valid = [(ridx, yv) for ridx, yv in matched if yv is not None]
                    yvals = [yv for _, yv in valid]
                    row_ids = [ridx for ridx, _ in valid]
                    cat_n += len(yvals)
                    if not yvals:
                        continue
                    val = aggregate_values(yvals, agg_mode if agg_mode != "none" else "sum")
                    gid = f"glyph-{slug(pid)}-stack-{slug(cat)}-{xi}"
                    rect = ax.bar(
                        [x_idx[xi]], [val], bottom=[bottoms[xi]], width=0.58,
                        color=col_hex, edgecolor="#0F172A", linewidth=0.65,
                        label=cat if cat_n == len(yvals) else None, zorder=2,
                    )[0]
                    rect.set_gid(gid)
                    bottoms[xi] += val
                    y_top_data = max(y_top_data, float(bottoms[xi]))
                    glyphs.append(
                        {"gid": gid, "kind": "stacked_bar_segment", "x_key": xk, "category": cat, "source_rows": row_ids, "raw_values": yvals, "plotted_value": val, "n": len(yvals)}
                    )
                series_map.append({"category": cat, "legend_label": cat, "color": col_hex, "marker": "bar", "n": cat_n})
            ax.set_xticks(x_idx)
            ax.set_xticklabels(x_cats, rotation=22 if len(x_cats) > 5 else 0, ha="right" if len(x_cats) > 5 else "center")

        elif ctype in ("line", "scatter"):
            x_col = p["x_column"]
            y_col = p["y_column"]
            cat_col = p.get("category_column")
            err_col = p.get("error_column")
            size_col = p.get("size_column")
            cats = get_ordered_unique(cat_col, p.get("category_order")) if cat_col else [p.get("y_label", y_col)]

            all_x_nums = [to_float(r.get(x_col)) for _, r in indexed_rows]
            x_is_num = bool(indexed_rows) and all(v is not None for v in all_x_nums)
            x_cats = [] if x_is_num else get_ordered_unique(x_col, p.get("x_order"))

            for ci, cat in enumerate(cats):
                col_hex = explicit_colors.get(cat, colors[ci % len(colors)])
                mk = markers[ci % len(markers)]
                sub = [(ridx, r) for ridx, r in indexed_rows if (not cat_col or str(r.get(cat_col, "")).strip() == cat)]

                # Group by x when line + replicate rows exist, else plot individual points
                if ctype == "line":
                    grouped: Dict[Any, List[Tuple[int, float, Optional[float]]]] = {}
                    for ridx, r in sub:
                        yv = to_float(r.get(y_col))
                        if yv is None:
                            continue
                        xk = to_float(r.get(x_col)) if x_is_num else str(r.get(x_col, "")).strip()
                        ev = to_float(r.get(err_col)) if err_col else None
                        if xk is not None:
                            grouped.setdefault(xk, []).append((ridx, yv, ev))
                    x_keys = sorted(grouped.keys()) if x_is_num else [xk for xk in x_cats if xk in grouped]
                    gid_line = f"glyph-{slug(pid)}-line-{slug(cat)}"
                    xs_plot, ys_plot, es_plot = [], [], []
                    all_rows_cat = []
                    for xi, xk in enumerate(x_keys):
                        pts = grouped[xk]
                        yvals = [t[1] for t in pts]
                        evals = [t[2] for t in pts if t[2] is not None]
                        rids = [t[0] for t in pts]
                        all_rows_cat.extend(rids)
                        xv = float(xk) if x_is_num else float(x_cats.index(xk))
                        yv = aggregate_values(yvals, agg_mode)
                        ev = compute_error(yvals, evals, err_mode)
                        xs_plot.append(xv)
                        ys_plot.append(yv)
                        es_plot.append(ev)
                        y_top_data = max(y_top_data, yv + (ev or 0.0))
                        glyphs.append(
                            {
                                "gid": f"{gid_line}-pt-{xi}",
                                "svg_parent": gid_line,
                                "kind": "line_point",
                                "x_key": xk,
                                "category": cat,
                                "source_rows": rids,
                                "raw_values": yvals,
                                "plotted_value": yv,
                                "error_value": ev if ev is not None else None,
                                "error_definition": err_def or None,
                                "n": len(yvals),
                            }
                        )
                    if not xs_plot:
                        continue
                    if err_mode != "none" and any(e is not None for e in es_plot):
                        eb = ax.errorbar(
                            xs_plot, ys_plot, yerr=[e if e is not None else np.nan for e in es_plot],
                            color=col_hex, marker=mk, linewidth=float(preset["data_linewidth"]),
                            markersize=float(preset["marker_size"]), capsize=2.8, elinewidth=0.95,
                            label=f"{cat} (n={len(all_rows_cat)})" if (p.get("show_n") and cat_col) else cat,
                            zorder=3,
                        )
                        eb[0].set_gid(gid_line)
                        interval_artists(eb, gid_line, [f"{gid_line}-pt-{k}" for k,e in enumerate(es_plot) if e is not None])
                    else:
                        ln = ax.plot(
                            xs_plot, ys_plot, color=col_hex, marker=mk,
                            linewidth=float(preset["data_linewidth"]),
                            markersize=float(preset["marker_size"]),
                            label=f"{cat} (n={len(all_rows_cat)})" if (p.get("show_n") and cat_col) else cat,
                            zorder=3,
                        )[0]
                        ln.set_gid(gid_line)
                    series_map.append({"category": cat, "legend_label": cat, "color": col_hex, "marker": mk, "n": len(all_rows_cat)})
                else:
                    gid_sc = f"glyph-{slug(pid)}-scatter-{slug(cat)}"
                    pts_x, pts_y, pts_s, pts_r = [], [], [], []
                    for ridx, r in sub:
                        yv = to_float(r.get(y_col))
                        xv = to_float(r.get(x_col)) if x_is_num else (float(x_cats.index(str(r.get(x_col, "")).strip())) if str(r.get(x_col, "")).strip() in x_cats else None)
                        if xv is None or yv is None:
                            continue
                        pts_x.append(xv)
                        pts_y.append(yv)
                        pts_r.append(ridx)
                        sv = to_float(r.get(size_col)) if size_col else None
                        pts_s.append(max(18.0, sv * 6.0) if sv is not None else float(preset["marker_size"]) ** 2 * 1.4)
                        y_top_data = max(y_top_data, yv)
                        glyphs.append({
                            "gid": f"{gid_sc}-row-{ridx}", "svg_parent": gid_sc,
                            "kind": "scatter_point", "category": cat,
                            "x_key": xv if x_is_num else x_cats[int(xv)],
                            "source_rows": [ridx], "plotted_value": yv, "n": 1,
                            **({"size_value": sv} if size_col else {}),
                        })
                    if not pts_r:
                        continue
                    sc = ax.scatter(
                        pts_x, pts_y, s=pts_s, color=col_hex, marker=mk,
                        edgecolors="#0F172A", linewidths=0.45, alpha=0.88,
                        label=f"{cat} (n={len(pts_y)})" if (p.get("show_n") and cat_col) else cat,
                        zorder=3,
                    )
                    sc.set_gid(gid_sc)
                    series_map.append({"category": cat, "legend_label": cat, "color": col_hex, "marker": mk, "n": len(pts_y)})

            if not x_is_num:
                ax.set_xticks(range(len(x_cats)))
                ax.set_xticklabels(x_cats, rotation=22 if len(x_cats) > 5 else 0, ha="right" if len(x_cats) > 5 else "center")

        elif ctype in ("box", "violin"):
            x_col = p["x_column"]
            y_col = p["y_column"]
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            data_groups: List[List[float]] = []
            row_groups: List[List[int]] = []
            for xk in x_cats:
                valid = [(ridx, to_float(r.get(y_col))) for ridx, r in indexed_rows if str(r.get(x_col, "")).strip() == xk]
                valid = [(ridx, yv) for ridx, yv in valid if yv is not None]
                data_groups.append([yv for _, yv in valid])
                row_groups.append([ridx for ridx, _ in valid])
            if any(not group for group in data_groups):
                raise ValueError(f"{pid}: a group has no numeric data. Review missing values before plotting.")
            positions = np.arange(len(x_cats), dtype=float)

            if ctype == "box":
                bp = ax.boxplot(
                    data_groups, positions=positions, widths=0.52, patch_artist=True,
                    showfliers=not bool(p.get("show_points", True)),
                    medianprops={"color": "#0F172A", "linewidth": 1.4},
                    whiskerprops={"color": "#334155", "linewidth": 1.0},
                    capprops={"color": "#334155", "linewidth": 1.0},
                )
                for xi, patch in enumerate(bp["boxes"]):
                    col_hex = explicit_colors.get(x_cats[xi], colors[xi % len(colors)])
                    patch.set_facecolor(col_hex)
                    patch.set_alpha(0.72)
                    patch.set_edgecolor("#0F172A")
                    patch.set_linewidth(0.85)
                    patch.set_gid(f"glyph-{slug(pid)}-box-{slug(x_cats[xi])}")
            else:
                vp = ax.violinplot(data_groups, positions=positions, widths=0.65, showmedians=True, showextrema=True)
                for xi, body in enumerate(vp["bodies"]):
                    col_hex = explicit_colors.get(x_cats[xi], colors[xi % len(colors)])
                    body.set_facecolor(col_hex)
                    body.set_alpha(0.65)
                    body.set_edgecolor("#0F172A")
                    body.set_linewidth(0.8)
                    body.set_gid(f"glyph-{slug(pid)}-violin-{slug(x_cats[xi])}")

            for xi, (xk, vals, rids) in enumerate(zip(x_cats, data_groups, row_groups)):
                col_hex = explicit_colors.get(xk, colors[xi % len(colors)])
                if p.get("show_points", True) and vals:
                    jitter = rng.uniform(-0.14, 0.14, size=len(vals))
                    sc = ax.scatter(
                        positions[xi] + jitter, vals, s=max(10, float(preset["marker_size"]) ** 2 * 0.65),
                        color="#FFFFFF", edgecolors="#0F172A", linewidths=0.7, zorder=4,
                    )
                    bind_replicates(sc, f"glyph-{slug(pid)}-{ctype}-pts-{slug(xk)}", xk, xk, rids, vals)
                top_v = max(vals) if vals else 0.0
                y_top_data = max(y_top_data, top_v)
                anchor_map[xk] = (float(positions[xi]), top_v)
                med = float(np.median(vals)) if vals else 0.0
                glyphs.append(
                    {
                        "gid": f"glyph-{slug(pid)}-{ctype}-{slug(xk)}",
                        "kind": ctype,
                        "x_key": xk,
                        "category": xk,
                        "source_rows": rids,
                        "raw_values": vals,
                        "plotted_value": med,
                        "error_definition": "Median & IQR" if ctype == "box" else "Kernel density & Median",
                        "n": len(vals),
                    }
                )
                series_map.append({"category": xk, "legend_label": xk, "color": col_hex, "marker": ctype, "n": len(vals)})

            tlabels = [f"{xk}\n(n={len(vals)})" if p.get("show_n", True) else xk for xk, vals in zip(x_cats, data_groups)]
            ax.set_xticks(positions)
            ax.set_xticklabels(tlabels, rotation=22 if len(x_cats) > 5 else 0, ha="right" if len(x_cats) > 5 else "center")

        elif ctype == "heatmap":
            mesh_id = f"glyph-{slug(pid)}-heatmap-matrix"
            if p.get("row_label_column") and p.get("value_columns"):
                rl_col = p["row_label_column"]
                vcols = list(p["value_columns"])
                row_labels = [str(r.get(rl_col, "")).strip() for _, r in indexed_rows]
                mat = np.zeros((len(indexed_rows), len(vcols)), dtype=float)
                for ri, (ridx, r) in enumerate(indexed_rows):
                    for ci, vc in enumerate(vcols):
                        val = to_float(r.get(vc))
                        mat[ri, ci] = val if val is not None else np.nan
                        glyphs.append(
                            {
                                "gid": f"glyph-{slug(pid)}-heat-{ri}-{ci}",
                                "kind": "heatmap_cell", "svg_parent": mesh_id, "grid_index": ri * mat.shape[1] + ci, "grid_size": int(mat.size),
                                "x_key": vc,
                                "category": row_labels[ri],
                                "source_rows": [ridx],
                                "plotted_value": val if val is not None else None,
                                "n": 1 if val is not None else 0,
                            }
                        )
                col_labels = vcols
            else:
                x_col, y_col, c_col = p["x_column"], p["y_column"], p["color_column"]
                col_labels = get_ordered_unique(x_col, p.get("x_order"))
                row_labels = get_ordered_unique(y_col, p.get("category_order"))
                mat = np.full((len(row_labels), len(col_labels)), np.nan, dtype=float)
                for ridx, r in indexed_rows:
                    xk = str(r.get(x_col, "")).strip()
                    yk = str(r.get(y_col, "")).strip()
                    val = to_float(r.get(c_col))
                    if xk in col_labels and yk in row_labels and val is not None:
                        ri, ci = row_labels.index(yk), col_labels.index(xk)
                        if np.isfinite(mat[ri, ci]):
                            raise ValueError(f"Repeated heatmap coordinates {xk}, {yk}. Resolve replicates explicitly.")
                        mat[ri, ci] = val
                        glyphs.append(
                            {"gid": f"glyph-{slug(pid)}-heat-{ri}-{ci}", "kind": "heatmap_cell", "svg_parent": mesh_id, "grid_index": ri * mat.shape[1] + ci, "grid_size": int(mat.size), "x_key": xk, "category": yk, "source_rows": [ridx], "plotted_value": val, "n": 1}
                        )

            if not np.isfinite(mat).any():
                raise ValueError(f"{pid}: heatmap has no numeric cells")
            center_zero = bool(p.get("center_zero", False)) or (np.nanmin(mat) < 0 < np.nanmax(mat))
            cmap = p.get("colormap") or ("RdBu_r" if center_zero else "viridis")
            if center_zero:
                vmax = float(np.nanmax(np.abs(mat))) if not np.all(np.isnan(mat)) else 1.0
                vmin = -vmax
            else:
                vmin = float(np.nanmin(mat)) if not np.all(np.isnan(mat)) else 0.0
                vmax = float(np.nanmax(mat)) if not np.all(np.isnan(mat)) else 1.0

            im = ax.pcolormesh(np.arange(mat.shape[1] + 1) - 0.5,
                               np.arange(mat.shape[0] + 1) - 0.5, mat,
                               shading="flat", cmap=cmap, vmin=vmin, vmax=vmax)
            im.set_gid(mesh_id)
            ax.set_ylim(mat.shape[0] - 0.5, -0.5)
            ax.set_xticks(range(len(col_labels)))
            ax.set_xticklabels(col_labels, rotation=28, ha="right")
            ax.set_yticks(range(len(row_labels)))
            ax.set_yticklabels(row_labels)

            if p.get("annotate_cells", True) and mat.size <= 120:
                for ri in range(mat.shape[0]):
                    for ci in range(mat.shape[1]):
                        v = mat[ri, ci]
                        if np.isnan(v):
                            continue
                        rgb = np.array(im.to_rgba(v)[:3])
                        lin = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055)**2.4)
                        txt_col = "#FFFFFF" if lin @ [0.2126, 0.7152, 0.0722] < .179 else "#000000"
                        label = f"{v:.2f}" if not v or 0.01 <= abs(v) < 1e4 else f"{v:.2g}"
                        t = ax.text(ci, ri, label, ha="center", va="center", fontsize=max(5.8, float(preset["tick_font_pt"]) - 0.8), color=txt_col)
                        t.set_gid(f"glyph-{slug(pid)}-heat-{ri}-{ci}-label")

            cbar = fig.colorbar(im, ax=ax, fraction=0.055, pad=0.03)
            if cbar.solids is not None:
                cbar.solids.set_rasterized(False)
            cbar_lbl = axis_title_with_unit(p.get("colorbar_label", "Value"), p.get("colorbar_unit"))
            cbar.set_label(cbar_lbl, fontsize=float(preset["axis_label_pt"]) - 0.5, fontweight="bold")
            cbar.ax.tick_params(labelsize=float(preset["tick_font_pt"]) - 0.5)
            series_map.append({"category": cbar_lbl, "legend_label": cbar_lbl, "color": cmap, "marker": "colorbar", "n": int(np.sum(~np.isnan(mat)))})

        elif ctype == "volcano":
            x_col = p["x_column"]
            y_col = p["y_column"]
            lbl_col = p.get("label_column")
            fc_thr = float(p.get("fc_threshold", 1.0))
            p_thr = float(p.get("p_threshold", 0.05))
            if fc_thr <= 0 or not 0 < p_thr <= 1:
                raise ValueError("Provide positive fc_threshold and raw p_threshold in (0,1].")
            y_thr = -math.log10(p_thr)

            buckets: Dict[str, List[Tuple[int, float, float, str]]] = {"Up": [], "Down": [], "NS": []}
            for ridx, r in indexed_rows:
                fc = to_float(r.get(x_col))
                pv = to_float(r.get(y_col))
                if fc is None or pv is None:
                    continue
                if (pv < 0 if p.get("p_is_neg_log10") else not 0 < pv <= 1):
                    raise ValueError(f"{pid} row {ridx}: check p-value scale or document a reporting limit.")
                nlogp = pv if p.get("p_is_neg_log10") else -math.log10(pv)
                lbl = str(r.get(lbl_col, "")).strip() if lbl_col else ""
                if nlogp >= y_thr and fc >= fc_thr:
                    buckets["Up"].append((ridx, fc, nlogp, lbl))
                elif nlogp >= y_thr and fc <= -fc_thr:
                    buckets["Down"].append((ridx, fc, nlogp, lbl))
                else:
                    buckets["NS"].append((ridx, fc, nlogp, lbl))
                y_top_data = max(y_top_data, nlogp)

            col_map = {"Up": semantic["upregulated"], "Down": semantic["downregulated"], "NS": semantic["not_significant"]}
            for bname in ("NS", "Down", "Up"):
                pts = buckets[bname]
                gid = f"glyph-{slug(pid)}-volcano-{bname}"
                sc = ax.scatter(
                    [t[1] for t in pts], [t[2] for t in pts],
                    s=16 if bname == "NS" else 24, color=col_map[bname],
                    alpha=0.55 if bname == "NS" else 0.88, edgecolors="none" if bname == "NS" else "#0F172A",
                    linewidths=0.35, label=f"{bname} (n={len(pts)})", zorder=2 if bname == "NS" else 3,
                )
                sc.set_gid(gid)
                for row_id, fc, nlogp, label in pts:
                    glyphs.append({
                        "gid": f"{gid}-row-{row_id}", "svg_parent": gid, "kind": "volcano_point",
                        "category": bname, "x_key": fc, "label": label, "source_rows": [row_id],
                        "plotted_value": nlogp, "n": 1,
                    })
                series_map.append({"category": bname, "legend_label": f"{bname} (n={len(pts)})", "color": col_map[bname], "marker": "o", "n": len(pts)})

            ax.axvline(fc_thr, linestyle="--", linewidth=0.8, color=semantic["threshold_line"])
            ax.axvline(-fc_thr, linestyle="--", linewidth=0.8, color=semantic["threshold_line"])
            ax.axhline(y_thr, linestyle="--", linewidth=0.8, color=semantic["threshold_line"])
            # Label top significant entities
            sig_pts = sorted(buckets["Up"] + buckets["Down"], key=lambda t: t[2], reverse=True)[: int(p.get("top_labels", 8))]
            for idx_s, (_, fc, nlogp, lbl) in enumerate(sig_pts):
                if lbl:
                    dx = 4 if fc >= 0 else -4
                    ha = "left" if fc >= 0 else "right"
                    ax.annotate(lbl, (fc, nlogp), xytext=(dx, 3 + (idx_s % 2) * 5), textcoords="offset points", fontsize=max(5.8, float(preset["tick_font_pt"]) - 0.6), ha=ha, color="#0F172A")

        elif ctype == "dotplot":
            x_col, y_col = p["x_column"], p["y_column"]
            s_col, c_col = p["size_column"], p["color_column"]
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            y_cats = get_ordered_unique(y_col, p.get("category_order"))
            xs, ys, ss, cs, rids = [], [], [], [], []
            for ridx, r in indexed_rows:
                xk, yk = str(r.get(x_col, "")).strip(), str(r.get(y_col, "")).strip()
                sv, cv = to_float(r.get(s_col)), to_float(r.get(c_col))
                if xk in x_cats and yk in y_cats and sv is not None and cv is not None:
                    xs.append(x_cats.index(xk))
                    ys.append(y_cats.index(yk))
                    ss.append(sv)
                    cs.append(cv)
                    rids.append(ridx)
                    glyphs.append({"gid": f"glyph-{slug(pid)}-dot-{ridx}", "kind": "dotplot_point", "svg_parent": f"glyph-{slug(pid)}-dotplot", "size_value": sv, "x_key": xk, "category": yk, "source_rows": [ridx], "plotted_value": cv, "n": 1})
            max_s = max(ss) if ss else 1.0
            sizes_pt = [22.0 + 180.0 * (v / max(1e-9, max_s)) for v in ss]
            cmap = p.get("colormap", "viridis")
            sc = ax.scatter(xs, ys, s=sizes_pt, c=cs, cmap=cmap, edgecolors="#0F172A", linewidths=0.55, zorder=3)
            sc.set_gid(f"glyph-{slug(pid)}-dotplot")
            ax.set_xticks(range(len(x_cats)))
            ax.set_xticklabels(x_cats, rotation=24, ha="right")
            ax.set_yticks(range(len(y_cats)))
            ax.set_yticklabels(y_cats)
            ax.set_xlim(-0.5, len(x_cats) - 0.5)
            ax.set_ylim(-0.5, len(y_cats) - 0.5)
            cbar = fig.colorbar(sc, ax=ax, fraction=0.055, pad=0.03)
            if cbar.solids is not None:
                cbar.solids.set_rasterized(False)
            cbar.set_label(axis_title_with_unit(p.get("colorbar_label", c_col), p.get("colorbar_unit")), fontsize=float(preset["axis_label_pt"]) - 0.5, fontweight="bold")
            series_map.append({"category": c_col, "legend_label": c_col, "color": cmap, "marker": "dot", "n": len(rids)})

        if not glyphs:
            raise ValueError(f"{pid}: no numeric marks remain. Check columns, filters and missing values.")
        # Significance brackets (for bar / grouped_bar / box / violin)
        if p.get("significance"):
            y_needed = draw_significance_brackets(
                ax, p["significance"], anchor_map, y_top_data, pid, glyphs, float(preset["tick_font_pt"])
            )
            cur_lo, cur_hi = ax.get_ylim()
            if y_needed > cur_hi:
                ax.set_ylim(cur_lo, y_needed)

        # Scales & limits
        if ctype not in ("heatmap", "dotplot"):
            if p.get("x_scale") == "log":
                ax.set_xscale("log")
            if p.get("y_scale") == "log":
                ax.set_yscale("log")
            if p.get("x_lim"):
                ax.set_xlim(p["x_lim"][0], p["x_lim"][1])
            if p.get("y_lim"):
                ax.set_ylim(p["y_lim"][0], p["y_lim"][1])
            elif ctype in ("bar", "grouped_bar", "stacked_bar") and p.get("y_scale", "linear") == "linear":
                lo, hi = ax.get_ylim()
                if lo >= 0:
                    ax.set_ylim(0, hi * 1.12)

        # Axis labels with units
        if ctype != "heatmap":
            xl = axis_title_with_unit(p.get("x_label", p.get("x_column", "")), p.get("x_unit"))
            yl = axis_title_with_unit(p.get("y_label", p.get("y_column", "")), p.get("y_unit"))
            if xl:
                ax.set_xlabel(xl, fontweight="bold", color="#0F172A")
            if yl:
                ax.set_ylabel(yl, fontweight="bold", color="#0F172A")
        else:
            if p.get("x_label"):
                ax.set_xlabel(str(p["x_label"]), fontweight="bold", color="#0F172A")
            if p.get("y_label"):
                ax.set_ylabel(str(p["y_label"]), fontweight="bold", color="#0F172A")

        # Spines & gridlines
        if preset.get("despine", True) and ctype not in ("heatmap",):
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        if preset.get("grid_y", True) and ctype not in ("heatmap", "volcano", "dotplot"):
            ax.grid(axis="y", linestyle="--", linewidth=0.5, color="#CBD5E1", alpha=0.8)
            ax.set_axisbelow(True)

        # Panel title & bold panel letter (A, B, C...)
        panel_title = p.get("title") or (spec.get("title") if n_panels == 1 else "")
        if panel_title:
            panel_w_in = (width_mm / 25.4) / max(1, cols)
            wrap_c = max(24, int(round(panel_w_in * 10.5)))
            ax.set_title(textwrap.fill(str(panel_title), width=wrap_c), fontweight="bold", color="#0F172A", loc="left", pad=8, fontsize=float(preset["title_font_pt"]))
        if plabel:
            ax.text(
                -0.14, 1.07, str(plabel),
                transform=ax.transAxes,
                fontsize=float(preset["panel_label_pt"]),
                fontweight="bold",
                color="#0F172A",
                va="bottom",
                ha="left",
            )

        # Legend
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            leg = ax.legend(
                title=p.get("legend_title", p.get("category_column", "") or ""),
                loc=p.get("legend_loc", "best"),
                frameon=True,
                facecolor="#FFFFFF",
                framealpha=0.92,
                edgecolor="#CBD5E1",
                fontsize=float(preset["legend_font_pt"]),
                title_fontsize=float(preset["legend_font_pt"]) + 0.4,
            )
            if leg and leg.get_title():
                leg.get_title().set_fontweight("bold")

        if err_def:
            footer_notes.append(f"{(plabel + ': ') if plabel else ''}Error bars = {err_def}")

        panel_lineages.append(
            {
                "panel_id": pid,
                "panel_label": plabel,
                "chart_type": ctype,
                "source_file": str(df_path),
                "source_file_name": df_path.name,
                "source_sha256": fhash,
                **({"volcano": {"p_is_neg_log10": bool(p.get("p_is_neg_log10")),
                                "fc_threshold": fc_thr, "p_threshold": p_thr}} if ctype == "volcano" else {}),
                "sheet": p.get("sheet"),
                "aggregate": agg_mode,
                "columns_used": {
                    k: p.get(k)
                    for k in ("x_column", "y_column", "category_column", "error_column", "row_label_column", "value_columns", "size_column", "color_column", "label_column")
                    if p.get(k)
                },
                "x_unit": p.get("x_unit"),
                "y_unit": p.get("y_unit"),
                "colorbar_unit": p.get("colorbar_unit"),
                "error_mode": err_mode,
                "error_definition": err_def or None,
                "rows_used": len(indexed_rows),
                "series_legend_map": series_map,
                "interval_groups": intervals,
                "sample_size_labels": count_labels,
                "glyphs": glyphs,
            }
        )

    # Caption / error-bar definition footnote
    caption_parts = []
    if footer_notes:
        caption_parts.append("; ".join(dict.fromkeys(footer_notes)))
    if spec.get("caption_note"):
        caption_parts.append(str(spec["caption_note"]))
    if caption_parts:
        fig.text(
            0.01,
            -0.02,
            " | ".join(caption_parts),
            fontsize=max(6.0, float(preset["tick_font_pt"]) - 0.5),
            color="#475569",
            ha="left",
            va="top",
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = spec.get("output_stem", "scientific_chart")
    formats = [str(f).lower() for f in spec.get("export_formats", ["svg", "pdf", "png"])]
    if "svg" not in formats:
        formats.insert(0, "svg")

    outputs: Dict[str, str] = {}
    save_kw = {"bbox_inches": "tight", "pad_inches": 0.12, "transparent": transparent}

    svg_path = out_dir / f"{stem}.svg"
    fig.savefig(str(svg_path), format="svg", **save_kw)
    outputs["svg"] = str(svg_path)

    if "pdf" in formats:
        pdf_path = out_dir / f"{stem}.pdf"
        fig.savefig(str(pdf_path), format="pdf", **save_kw)
        outputs["pdf"] = str(pdf_path)

    if "png" in formats:
        png_path = out_dir / f"{stem}.png"
        fig.savefig(str(png_path), format="png", dpi=dpi, **save_kw)
        outputs["png"] = str(png_path)

    if "eps" in formats:
        eps_path = out_dir / f"{stem}.eps"
        fig.savefig(str(eps_path), format="eps", bbox_inches="tight", pad_inches=0.12)
        outputs["eps"] = str(eps_path)

    if "tiff" in formats:
        tiff_path = out_dir / f"{stem}.tiff"
        if importlib.util.find_spec("PIL") is not None and "png" in outputs:
            from PIL import Image  # type: ignore

            img = Image.open(outputs["png"])
            img.save(str(tiff_path), format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
            outputs["tiff"] = str(tiff_path)
        else:
            fig.savefig(str(tiff_path), format="tiff", dpi=dpi, **save_kw)
            outputs["tiff"] = str(tiff_path)

    plt.close(fig)

    # Optional editable PPTX wrapper when requested & python-pptx is available
    if "pptx" in formats and importlib.util.find_spec("pptx") is not None and "png" in outputs:
        from pptx import Presentation  # type: ignore
        from pptx.util import Inches, Pt  # type: ignore

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.3), Inches(0.6))
        tf = tb.text_frame
        tf.text = str(spec.get("title", stem))
        tf.paragraphs[0].font.size = Pt(18)
        tf.paragraphs[0].font.bold = True
        slide.shapes.add_picture(outputs["png"], Inches(0.6), Inches(1.0), width=Inches(11.8))
        pptx_path = out_dir / f"{stem}.pptx"
        prs.save(str(pptx_path))
        outputs["pptx"] = str(pptx_path)

    lineage: Dict[str, Any] = {
        "spec_version": spec.get("spec_version", "1.0"),
        "case_id": spec.get("case_id"),
        "title": spec.get("title"),
        "journal_preset": preset_name,
        "palette": pal_name,
        "physical_size_mm": {"width": width_mm, "height": height_mm},
        "dpi": dpi,
        "transparent": transparent,
        "svg_fonttype": "none (editable <text>)",
        "pdf_fonttype": "42 (TrueType selectable)",
        "font": font_meta,
        "binding_version": 2,
        "source_files": source_hashes,
        "panels": panel_lineages,
        "outputs": outputs,
    }

    injection_stats = inject_svg_lineage(svg_path, lineage)
    lineage["svg_lineage_injection"] = injection_stats
    lineage["render_sha256"] = {k:sha256_file(Path(v)) for k,v in outputs.items() if k in {"svg","pdf","png"}}

    lineage_path = out_dir / f"{stem}_glyph_lineage.json"
    lineage_path.write_text(json.dumps(lineage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    outputs["glyph_lineage"] = str(lineage_path)

    # Copy resolved spec for independent reproducibility
    spec_copy = out_dir / f"{stem}_spec.json"
    resolved_spec = dict(spec)
    resolved_spec["journal_preset"] = preset_name
    resolved_spec["transparent"] = transparent
    spec_copy.write_text(json.dumps(resolved_spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    outputs["chart_spec"] = str(spec_copy)

    return {
        "status": "ok",
        "case_id": spec.get("case_id"),
        "journal_preset": preset_name,
        "dpi": dpi,
        "panels_rendered": len(panel_lineages),
        "svg_lineage_injection": injection_stats,
        "font_primary": font_meta["primary_font"],
        "outputs": outputs,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Render source-bound editable scientific data charts with SVG lineage.")
    ap.add_argument("--spec", required=True, help="Path to chart_spec.json.")
    ap.add_argument("--out-dir", required=True, help="Output directory for SVG/PDF/PNG and glyph_lineage.json.")
    ap.add_argument("--base-dir", default=None, help="Base directory for relative data_file paths.")
    ap.add_argument("--preset", default=None, help="Optional journal_preset override for one-command style transfer.")
    ap.add_argument("--transparent", action="store_true", help="Override background to transparent.")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    base = Path(args.base_dir) if args.base_dir else Path(args.spec).resolve().parent
    res = render_chart(
        spec,
        Path(args.out_dir),
        base_dir=base,
        preset_override=args.preset,
        transparent_override=True if args.transparent else None,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
