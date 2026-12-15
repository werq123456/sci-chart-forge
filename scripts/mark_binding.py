"""Bind Matplotlib's emitted SVG marks without changing their drawing order."""
from collections import defaultdict
from hashlib import sha256
from math import isclose, log10
from statistics import mean, median, stdev

from validate_chart_spec import to_float


def geometry(element):
    """Detect post-render changes to local positions and paths. Ignore restyling."""
    parts = []
    for node in element.iter():
        attrs = tuple(node.get(k) for k in ("x", "y", "d", "transform", "width", "height",
                                            "{http://www.w3.org/1999/xlink}href"))
        parts.append((node.tag, attrs))
    return sha256(repr(parts).encode()).hexdigest()


def bind_marks(root, lineage):
    # A PathCollection may be a sequence of paths or references to a shared symbol.
    elements = {e.get("id"): e for e in root.iter() if e.get("id")}
    groups = defaultdict(list)
    for panel in lineage["panels"]:
        for mark in panel["glyphs"]:
            if mark.get("svg_parent"):
                groups[mark["svg_parent"]].append(mark)
    for gid, marks in groups.items():
        parent = elements.get(gid)
        if parent is None:
            raise ValueError(f"Missing SVG collection {gid}")
        nodes = list(parent.findall(".//{*}use"))
        if not nodes:
            nodes = list(parent.findall("./{*}path"))
        # Sparse heatmaps also contain transparent slots for absent combinations.
        expected = marks[0].get("grid_size", len(marks))
        if len(nodes) != expected:
            raise ValueError(f"{gid}: {len(nodes)} rendered marks for {expected} positions. "
                             "Check finite values, axis limits and scale before binding.")
        for i, mark in enumerate(marks):
            node = nodes[mark.get("grid_index", i)]
            node.set("id", mark["gid"])
            elements[mark["gid"]] = node
    for panel in lineage["panels"]:
        for bundle in panel.get("interval_groups", []):
            for gid in bundle["artists"]:
                if gid not in elements:
                    raise ValueError(f"Missing uncertainty artist {gid}")
            bundle["geometry"] = {gid:geometry(elements[gid]) for gid in bundle["artists"]}
        cols = panel["columns_used"]
        for mark in panel["glyphs"]:
            if mark.get("plotted_value") is None:
                continue
            gid = mark["gid"]
            if gid not in elements:
                raise ValueError(f"Missing SVG mark {gid}")
            mark["geometry_sha256"] = geometry(elements[gid])
            mark["value_column"] = (mark["x_key"] if cols.get("value_columns") else
                                    cols.get("color_column") if panel["chart_type"] in ("dotplot", "heatmap")
                                    else cols.get("y_column"))


def near(a, b):
    if a is None or b is None:
        return a is None and b is None
    return isclose(float(a), float(b), rel_tol=1e-10, abs_tol=0)


def verify_source(panel, mark, table):
    """Recompute the plotted number from the recorded worksheet and source rows."""
    ids = mark["source_rows"]
    if not ids or len(set(ids)) != len(ids) or len(ids) != mark["n"] or any(i not in table for i in ids):
        return "missing, repeated or inconsistent row numbers"
    cols = panel["columns_used"]
    kind = mark["kind"]
    values, errors = [], []
    for idx in ids:
        row = table[idx]
        value = to_float(row.get(mark["value_column"]))
        if value is None:
            return f"missing value in row {idx}"
        values.append(value)
        if cols.get("error_column"):
            error = to_float(row.get(cols["error_column"]))
            if error is not None:
                errors.append(error)
        if kind == "heatmap_cell" and cols.get("row_label_column"):
            if str(row.get(cols["row_label_column"])).strip() != mark["category"]:
                return f"wrong heatmap row {idx}"
            continue
        x = str(row.get(cols["x_column"])).strip()
        expected = mark["x_key"]
        if (isinstance(expected, str) and x != expected) or (not isinstance(expected, str) and not near(to_float(x), expected)):
            return f"wrong x in row {idx}"
        if kind == "volcano_point":
            limits = panel["volcano"]
            if (value < 0 if limits["p_is_neg_log10"] else not 0 < value <= 1):
                return f"invalid p-value scale in row {idx}"
            level = value if limits["p_is_neg_log10"] else -log10(value)
            if level >= -log10(limits["p_threshold"]) and abs(expected) >= limits["fc_threshold"]:
                bucket = "Up" if expected > 0 else "Down"
            else:
                bucket = "NS"
            if bucket != mark["category"] or not near(level, mark["plotted_value"]):
                return f"transform or threshold mismatch in row {idx}"
            if cols.get("label_column") and str(row.get(cols["label_column"])).strip() != mark["label"]:
                return f"label mismatch in row {idx}"
            return None
        cat = cols.get("y_column") if kind in ("heatmap_cell", "dotplot_point") else cols.get("category_column")
        if cat and panel["chart_type"] not in ("box", "violin") and str(row.get(cat)).strip() != mark["category"]:
            return f"wrong category in row {idx}"
        if "size_value" in mark and not near(to_float(row.get(cols["size_column"])), mark["size_value"]):
            return f"wrong size in row {idx}"
    raw = mark.get("raw_values", values)
    if len(raw) != len(values) or any(not near(a, b) for a, b in zip(raw, values)):
        return "recorded inputs differ from source"
    agg = panel["aggregate"]
    if kind in ("box", "violin"):
        agg = "median"
    if kind == "stacked_bar_segment" and agg == "none":
        agg = "sum"
    result = {"sum": sum, "median": median}.get(agg, mean)(values)
    if not near(result, mark["plotted_value"]):
        return f"source gives {result}, recorded {mark['plotted_value']}"
    if kind in ("bar", "line_point"):
        mode = panel["error_mode"]
        error = None
        if mode == "column" and errors:
            error = mean(errors)
        elif mode in ("sd", "sem", "ci95") and len(values) > 1:
            error = stdev(values)
            if mode != "sd":
                error /= len(values) ** 0.5
            if mode == "ci95":
                error *= 1.96
        if not near(error, mark.get("error_value")):
            return f"source error bar gives {error}"
    return None
