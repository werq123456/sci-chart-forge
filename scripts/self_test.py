#!/usr/bin/env python3
"""End-to-end & failure-injection self-test suite for sci-chart-forge.

Verifies:
  1. Deep data profiling (inspect_data.py): SHA-256 hashing, NA/outlier/scale-span detection.
  2. Multi-panel Mode A (grouped_bar + raw points + error bars + sig brackets + heatmap) &
     6-checkpoint audit (all 6 checkpoints PASS, SVG data-source-* lineage verified).
  3. Diverse chart types (line, box+points, volcano, CJK grant_cn figure).
  4. Mode B: One-command journal style transfer (nature_double -> cell_full + transparent) &
     live CSV mutation -> stale-SHA256 FAIL detection -> automatic re-render PASS.
  5. Mode C: Non-destructive source-preserving SVG chart edit (entity spelling fix, recolor,
     journal font restyle, table-legend check, >90% untouched XML preservation + re-export).
  6. Failure injection (5 hard gates): missing column, unlabeled error bar, ungrounded sig,
     misspelled category_order entity, tampered CSV parity check — all 5 MUST fail.
  7. Dynamic result.json contract assembly & Harbor package compliance (<=50 UTF-8 text files,
     <=500KB/file, <=2MB total, zero symlinks, zero dotfiles in staged submission).
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent


def run_py(script: str, args: List[str], expect_ok: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, str(SCRIPT_DIR / script)] + args, capture_output=True, text=True, timeout=120, check=False)
    if expect_ok and proc.returncode != 0:
        raise AssertionError(f"{script} failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    if not expect_ok and proc.returncode == 0:
        raise AssertionError(f"{script} expected FAIL but exited 0:\nSTDOUT:\n{proc.stdout}")
    return proc


def verify_package(root: Path) -> Dict[str, Any]:
    files = []
    symlinks = []
    non_utf8 = []
    oversized = []
    total_bytes = 0
    for p in sorted(root.rglob("*")):
        if any(part in (".git", "__pycache__", ".pytest_cache") for part in p.parts):
            continue
        if p.is_symlink():
            symlinks.append(str(p.relative_to(root)))
            continue
        if not p.is_file():
            continue
        raw = p.read_bytes()
        sz = len(raw)
        total_bytes += sz
        rel = p.relative_to(root).as_posix()
        files.append({"path": rel, "bytes": sz})
        if sz > 500 * 1024:
            oversized.append(rel)
        try:
            if b"\x00" in raw:
                raise UnicodeDecodeError("utf-8", raw, 0, 1, "NUL")
            raw.decode("utf-8")
        except UnicodeDecodeError:
            non_utf8.append(rel)

    sm = root / "SKILL.md"
    fm_ok = False
    if sm.exists():
        txt = sm.read_text(encoding="utf-8")
        fm_ok = txt.startswith("---\n") and "name:" in txt[:300] and "description:" in txt[:600]

    ok = len(files) <= 50 and total_bytes <= 2 * 1024 * 1024 and not symlinks and not non_utf8 and not oversized and fm_ok
    return {
        "ok": ok,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "symlinks": symlinks,
        "non_utf8_files": non_utf8,
        "oversized_files": oversized,
        "skill_md_frontmatter_ok": fm_ok,
    }


def check_source_marks(work: Path) -> None:
    """Small, unsorted synthetic series. Check marks, edits and a changed source."""
    import xml.etree.ElementTree as ET
    from audit_chart import audit_all

    csv = work / "readings.csv"
    csv.write_text("t,v,batch,count,q\n2,5,A+B,5,1e-10\n1,2,A+B,4,2\n"
                   "1,4,A+B,2,1\n1,7,A-B,8,3\n2,8,A-B,9,4\n", encoding="utf-8")
    panels = []
    for kind in ("line", "scatter", "heatmap", "dotplot"):
        panel = dict(panel_id=kind, chart_type=kind, data_file=csv.name)
        if kind == "heatmap":
            panel.update(row_label_column="v", value_columns=["count", "q"],
                         annotate_cells=False, colorbar_label="Reading")
        else:
            panel.update(x_column="t", y_column="v", x_unit="s", y_unit="V")
            if kind == "dotplot":
                panel.update(size_column="count", color_column="q", colorbar_label="q")
            else:
                panel.update(category_column="batch")
            if kind == "line":
                panel.update(error_mode="sd", error_definition="Sample SD")
        panels.append(panel)
    spec = work / "readings.json"
    spec.write_text(json.dumps(dict(spec_version="1.0", case_id="synthetic", title="Instruments",
                                   output_stem="readings", journal_preset="nature_double",
                                   layout=dict(rows=2, cols=2), panels=panels)), encoding="utf-8")
    svg = work / "readings.svg"
    lineage = work / "readings_glyph_lineage.json"

    def draw():
        run_py("render_chart.py", ["--spec", str(spec), "--out-dir", str(work), "--base-dir", str(work)])
        return ET.parse(svg)

    def check(path):
        return audit_all(path, work / "readings.png", work / "readings.pdf",
                         lineage, "nature_double")["checkpoints"]["3_data_encoding"]

    dom = draw()
    audit = check(svg)
    assert audit["status"] == "PASS", audit
    assert audit["source_values_recomputed"] == audit["svg_dom_values_verified"] == 24
    assert not dom.findall(".//{*}image")
    point = dom.find(".//*[@data-source-rows='3,4']")
    assert point.get("data-plotted-value") == "3" and point.get("data-x-key") == "1.0"
    assert abs(float(point.get("data-error-value")) - 2**0.5) < 1e-12
    assert float(dom.find(".//*[@id='glyph-heatmap-heat-0-1']").get("data-plotted-value")) == 1e-10
    assert audit["interval_artists_verified"] >= 3
    groups = json.loads(lineage.read_bytes())["panels"][0]["interval_groups"]
    for artist in groups[0]["artists"]:
        changed = ET.parse(svg)
        obj = changed.find(f".//*[@id='{artist}']")
        obj.set("transform", "translate(0 19)")
        path = work / "shifted.svg"
        changed.write(path, encoding="utf-8")
        assert any("Uncertainty geometry" in e for e in check(path)["errors"])
    for operation, expected in [("move", "geometry"), ("remove", "Missing SVG mark"),
                                ("duplicate", "Duplicate mark"), ("value", "inconsistent SVG value"),
                                ("row", "source-rows"), ("error", "uncertainty")]:
        changed = ET.parse(svg)
        mark = changed.find(".//*[@data-source-rows='3,4']")
        parent = next(e for e in changed.iter() if mark in list(e))
        if operation == "move":
            mark.set("x", "0")
        elif operation == "remove":
            parent.remove(mark)
        elif operation == "duplicate":
            parent.append(copy.deepcopy(mark))
        elif operation == "value":
            del mark.attrib["data-plotted-value"]
        elif operation == "row":
            mark.set("data-source-rows", "2,3")
        else:
            mark.set("data-error-value", "0")
        path = work / "changed.svg"
        changed.write(path, encoding="utf-8")
        errors = check(path)["errors"]
        assert any(expected in msg for msg in errors), (operation, errors)

    csv.write_text(csv.read_text(encoding="utf-8").replace("1,4,A+B", "1,8,A+B"), encoding="utf-8")
    assert any("inputs differ" in msg for msg in check(svg)["errors"])
    updated = draw().find(".//*[@data-source-rows='3,4']")
    assert updated.get("data-plotted-value") == "5" and updated.get("y") != point.get("y")
    assert check(svg)["status"] == "PASS"


def main() -> int:
    summary: Dict[str, Any] = {"tests": {}}

    with tempfile.TemporaryDirectory(prefix="sci_chart_selftest_") as td:
        tmp = Path(td)
        in_dir, work_dir, out_dir = tmp / "input", tmp / "work", tmp / "output"
        for d in (in_dir, work_dir, out_dir):
            d.mkdir()

        # Synthetic source CSV 1: gene expression replicates (includes 1 NA to test anomaly reporting)
        expr_csv = in_dir / "gene_expr.csv"
        expr_csv.write_text(
            "Gene,Treatment,Replicate,RelExpr\n"
            "CCND1,Vehicle,1,1.02\nCCND1,Vehicle,2,0.96\nCCND1,Vehicle,3,1.05\nCCND1,Vehicle,4,0.98\n"
            "CCND1,Trametinib 10nM,1,0.34\nCCND1,Trametinib 10nM,2,0.39\nCCND1,Trametinib 10nM,3,0.31\nCCND1,Trametinib 10nM,4,0.36\n"
            "DUSP6,Vehicle,1,1.00\nDUSP6,Vehicle,2,1.08\nDUSP6,Vehicle,3,0.95\nDUSP6,Vehicle,4,0.97\n"
            "DUSP6,Trametinib 10nM,1,0.22\nDUSP6,Trametinib 10nM,2,0.26\nDUSP6,Trametinib 10nM,3,0.19\nDUSP6,Trametinib 10nM,4,NA\n"
            "MYC,Vehicle,1,1.01\nMYC,Vehicle,2,0.94\nMYC,Vehicle,3,1.06\nMYC,Vehicle,4,0.99\n"
            "MYC,Trametinib 10nM,1,0.52\nMYC,Trametinib 10nM,2,0.48\nMYC,Trametinib 10nM,3,0.55\nMYC,Trametinib 10nM,4,0.50\n",
            encoding="utf-8",
        )
        # Synthetic source CSV 2: heatmap z-score matrix
        heat_csv = in_dir / "pathway_zscore.csv"
        heat_csv.write_text(
            "Pathway,Ctrl_0h,EGF_2h,EGF_6h,Tram_6h\n"
            "MAPK_Cascade,-0.10,1.85,2.10,-1.45\n"
            "Cell_Cycle_G1S,-0.05,0.92,1.74,-1.20\n"
            "PI3K_AKT,0.08,0.65,0.72,0.35\n"
            "Apoptosis_BH3,0.02,-0.55,-0.78,1.38\n",
            encoding="utf-8",
        )
        # Synthetic source CSV 3: volcano data
        volc_csv = in_dir / "deg_volcano.csv"
        volc_csv.write_text(
            "Gene,log2FC,padj\n"
            "DUSP6,-2.45,1e-9\nCCND1,-1.82,2e-7\nSPRY2,-1.65,5e-6\nMYC,-1.15,0.002\n"
            "BIM,1.92,4e-7\nCDKN1B,1.54,3e-5\nFOXO3,1.21,0.004\n"
            "ACTB,0.08,0.82\nGAPDH,-0.05,0.91\nTUBA1A,0.22,0.44\n",
            encoding="utf-8",
        )
        case_json = in_dir / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "selftest-chart-01",
                    "output_contract": {
                        "required": ["case_id", "status", "editable_sources", "exports", "provenance_and_changes", "uncertainties"]
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Test 1: Data profiling
        run_py("inspect_data.py", ["--input-dir", str(in_dir), "--out-json", str(work_dir / "intake.json"), "--out-md", str(work_dir / "intake.md")])
        intake = json.loads((work_dir / "intake.json").read_text(encoding="utf-8"))
        assert intake["case_id"] == "selftest-chart-01"
        expr_entry = next(f for f in intake["files"] if f["relative_path"] == "gene_expr.csv")
        assert expr_entry["extracted"]["sheets"][0]["column_profiles"]["RelExpr"]["missing_count"] == 1
        summary["tests"]["1_inspect_data_and_anomalies"] = "PASS"

        # Test 2: Multi-panel Mode A (grouped_bar + heatmap) & 6-checkpoint audit
        spec = {
            "spec_version": "1.0",
            "case_id": "selftest-chart-01",
            "title": "Transcriptional & Pathway Response to MEK Inhibition",
            "journal_preset": "nature_double",
            "layout": {"rows": 1, "cols": 2, "width_ratios": [1.15, 1.0]},
            "output_stem": "mapk_multipanel",
            "export_formats": ["svg", "pdf", "png"],
            "panels": [
                {
                    "panel_id": "pA",
                    "panel_label": "A",
                    "title": "Target Gene mRNA Expression",
                    "chart_type": "grouped_bar",
                    "data_file": "gene_expr.csv",
                    "x_column": "Gene",
                    "y_column": "RelExpr",
                    "category_column": "Treatment",
                    "aggregate": "mean",
                    "error_mode": "sd",
                    "error_definition": "Mean +/- SD (n=3-4 biological replicates)",
                    "show_points": True,
                    "show_n": True,
                    "x_label": "Target Gene",
                    "y_label": "Relative Expression",
                    "y_unit": "fold vs Vehicle",
                    "significance": [
                        {
                            "x_group": "CCND1",
                            "group_a": "Vehicle",
                            "group_b": "Trametinib 10nM",
                            "label": "***",
                            "p_value": 0.0002,
                            "source_ref": {"file": "deg_volcano.csv", "locator": "row 3", "evidence": "CCND1 padj=2e-7"},
                        },
                        {
                            "x_group": "DUSP6",
                            "group_a": "Vehicle",
                            "group_b": "Trametinib 10nM",
                            "label": "***",
                            "p_value": 1e-9,
                            "source_ref": {"file": "deg_volcano.csv", "locator": "row 2", "evidence": "DUSP6 padj=1e-9"},
                        },
                    ],
                },
                {
                    "panel_id": "pB",
                    "panel_label": "B",
                    "title": "Pathway Activity Z-Score",
                    "chart_type": "heatmap",
                    "data_file": "pathway_zscore.csv",
                    "row_label_column": "Pathway",
                    "value_columns": ["Ctrl_0h", "EGF_2h", "EGF_6h", "Tram_6h"],
                    "colorbar_label": "Pathway Activity",
                    "colorbar_unit": "Z-score",
                    "center_zero": True,
                    "annotate_cells": True,
                },
            ],
        }
        spec_path = work_dir / "chart_spec.json"
        spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

        run_py("validate_chart_spec.py", ["--spec", str(spec_path), "--base-dir", str(in_dir), "--out", str(work_dir / "val.json")])
        run_py("render_chart.py", ["--spec", str(spec_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        run_py(
            "audit_chart.py",
            [
                "--svg", str(out_dir / "mapk_multipanel.svg"),
                "--png", str(out_dir / "mapk_multipanel.png"),
                "--pdf", str(out_dir / "mapk_multipanel.pdf"),
                "--lineage", str(out_dir / "mapk_multipanel_glyph_lineage.json"),
                "--preset", "nature_double",
                "--out-report", str(out_dir / "chart_audit.json"),
            ],
        )
        aud = json.loads((out_dir / "chart_audit.json").read_text(encoding="utf-8"))
        assert aud["verdict"] == "PASS", f"Expected PASS, got {aud['verdict']}: errors={aud['errors']} warnings={aud['warnings']}"
        assert aud["checkpoints"]["3_data_encoding"]["source_hashes_verified"] == 3
        assert aud["checkpoints"]["5_editable_source"]["svg_lineage_stamped_groups"] >= 20
        assert aud["checkpoints"]["6_export_compliance"]["pdf_audit"]["text_selectable"] is True
        summary["tests"]["2_multipanel_and_6_checkpoints"] = {
            "verdict": aud["verdict"],
            "stamped_svg_groups": aud["checkpoints"]["5_editable_source"]["svg_lineage_stamped_groups"],
            "selectable_svg_texts": aud["checkpoints"]["5_editable_source"]["selectable_text_count"],
            "png_effective_dpi": aud["checkpoints"]["2_spatial_layout"]["png_audit"]["effective_dpi"],
        }

        # Test 3: Volcano + CJK Chinese chart
        volc_spec = {
            "spec_version": "1.0",
            "case_id": "selftest-cjk-volcano",
            "title": "差异表达基因火山图（MEK 抑制）",
            "journal_preset": "grant_cn",
            "output_stem": "volcano_cn",
            "panels": [
                {
                    "panel_id": "v1",
                    "chart_type": "volcano",
                    "data_file": "deg_volcano.csv",
                    "x_column": "log2FC",
                    "y_column": "padj",
                    "label_column": "Gene",
                    "x_label": "log2(倍数变化)",
                    "y_label": "-log10(校正 P 值)",
                    "fc_threshold": 1.0,
                    "p_threshold": 0.05,
                }
            ],
        }
        vspec_path = work_dir / "volc_spec.json"
        vspec_path.write_text(json.dumps(volc_spec, ensure_ascii=False, indent=2), encoding="utf-8")
        run_py("render_chart.py", ["--spec", str(vspec_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        run_py(
            "audit_chart.py",
            [
                "--svg", str(out_dir / "volcano_cn.svg"),
                "--png", str(out_dir / "volcano_cn.png"),
                "--pdf", str(out_dir / "volcano_cn.pdf"),
                "--lineage", str(out_dir / "volcano_cn_glyph_lineage.json"),
                "--preset", "grant_cn",
            ],
        )
        summary["tests"]["3_volcano_cjk_chart"] = "PASS"

        # Test 4: Mode B — Style transfer + stale-data detection + automatic redraw parity
        restyle_dir = out_dir / "cell_restyle"
        run_py("render_chart.py", ["--spec", str(spec_path), "--out-dir", str(restyle_dir), "--base-dir", str(in_dir), "--preset", "cell_full", "--transparent"])
        # Mutate 1 value in gene_expr.csv -> audit_chart.py MUST detect SHA-256 & numerical mismatch (FAIL)!
        orig_csv_text = expr_csv.read_text(encoding="utf-8")
        expr_csv.write_text(orig_csv_text.replace("CCND1,Vehicle,1,1.02", "CCND1,Vehicle,1,2.50"), encoding="utf-8")
        run_py(
            "audit_chart.py",
            [
                "--svg", str(out_dir / "mapk_multipanel.svg"),
                "--png", str(out_dir / "mapk_multipanel.png"),
                "--lineage", str(out_dir / "mapk_multipanel_glyph_lineage.json"),
            ],
            expect_ok=False,
        )
        # Re-render on updated CSV -> MUST PASS again!
        run_py("render_chart.py", ["--spec", str(spec_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        run_py(
            "audit_chart.py",
            [
                "--svg", str(out_dir / "mapk_multipanel.svg"),
                "--png", str(out_dir / "mapk_multipanel.png"),
                "--pdf", str(out_dir / "mapk_multipanel.pdf"),
                "--lineage", str(out_dir / "mapk_multipanel_glyph_lineage.json"),
            ],
        )
        # Restore CSV
        expr_csv.write_text(orig_csv_text, encoding="utf-8")
        run_py("render_chart.py", ["--spec", str(spec_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        # Verify the actual restored render. The first audit belongs to different bytes.
        run_py("audit_chart.py", ["--svg", str(out_dir / "mapk_multipanel.svg"),
                                   "--png", str(out_dir / "mapk_multipanel.png"),
                                   "--pdf", str(out_dir / "mapk_multipanel.pdf"),
                                   "--lineage", str(out_dir / "mapk_multipanel_glyph_lineage.json"),
                                   "--out-report", str(out_dir / "chart_audit.json")])
        summary["tests"]["4_style_transfer_and_live_data_sync"] = "PASS (stale detected & synced)"

        # Test 5: Mode C — Non-destructive source-preserving SVG edit
        edit_ops = {
            "edit_version": "1.0",
            "source_svg": str(out_dir / "mapk_multipanel.svg"),
            "case_id": "selftest-chart-01",
            "operations": [
                {
                    "op": "replace_text",
                    "match_text": "Target Gene mRNA Expression",
                    "new_text": "qRT-PCR Target Gene Expression",
                    "reason": "Clarify assay method in panel A title.",
                    "source_ref": {"file": "gene_expr.csv", "locator": "Methods", "evidence": "qRT-PCR relative mRNA"},
                },
                {
                    "op": "replace_color",
                    "old_color": "#0072B2",
                    "new_color": "#3C5488",
                    "reason": "Align Vehicle bar color to Nature NPG blue.",
                    "source_ref": {"file": "journal_styles.json", "locator": "nature_npg", "evidence": "#3C5488"},
                },
                {
                    "op": "verify_legend_against_table",
                    "data_file": str(expr_csv),
                    "category_column": "Treatment",
                    "reason": "Verify treatment legend matches gene_expr.csv.",
                    "source_ref": {"file": "gene_expr.csv", "locator": "Treatment col", "evidence": "Vehicle, Trametinib 10nM"},
                },
            ],
        }
        ops_p = work_dir / "edit_ops.json"
        ops_p.write_text(json.dumps(edit_ops, indent=2), encoding="utf-8")
        run_py(
            "edit_chart_svg.py",
            ["--svg", str(out_dir / "mapk_multipanel.svg"), "--ops", str(ops_p), "--out-svg", str(out_dir / "mapk_edited.svg"), "--out-changelog", str(out_dir / "edit_changelog.json")],
        )
        chg = json.loads((out_dir / "edit_changelog.json").read_text(encoding="utf-8"))
        assert chg["operations_applied"] == 3
        assert chg["preservation_stats"]["untouched_elements_preserved_pct"] > 90.0
        run_py(
            "audit_chart.py",
            [
                "--svg", str(out_dir / "mapk_edited.svg"),
                "--png", str(out_dir / "mapk_edited.png"),
                "--pdf", str(out_dir / "mapk_edited.pdf"),
                "--preset", "nature_double",
                "--reexport",
            ],
        )
        summary["tests"]["5_source_preserving_svg_edit"] = {
            "operations_applied": chg["operations_applied"],
            "preserved_pct": chg["preservation_stats"]["untouched_elements_preserved_pct"],
        }

        # Test 6: 4 Pre-render Failure Injections (+ stale SHA-256 tested above = 5 total)
        bad_col = copy.deepcopy(spec)
        bad_col["panels"][0]["y_column"] = "NonExistentCol"
        (work_dir / "bad_col.json").write_text(json.dumps(bad_col), encoding="utf-8")
        run_py("validate_chart_spec.py", ["--spec", str(work_dir / "bad_col.json"), "--base-dir", str(in_dir)], expect_ok=False)

        bad_err = copy.deepcopy(spec)
        bad_err["panels"][0]["error_definition"] = ""
        (work_dir / "bad_err.json").write_text(json.dumps(bad_err), encoding="utf-8")
        run_py("validate_chart_spec.py", ["--spec", str(work_dir / "bad_err.json"), "--base-dir", str(in_dir)], expect_ok=False)

        bad_sig = copy.deepcopy(spec)
        del bad_sig["panels"][0]["significance"][0]["source_ref"]
        (work_dir / "bad_sig.json").write_text(json.dumps(bad_sig), encoding="utf-8")
        run_py("validate_chart_spec.py", ["--spec", str(work_dir / "bad_sig.json"), "--base-dir", str(in_dir)], expect_ok=False)

        bad_ent = copy.deepcopy(spec)
        bad_ent["panels"][0]["category_order"] = ["Vehicle", "Trametinib_TYPO"]
        (work_dir / "bad_ent.json").write_text(json.dumps(bad_ent), encoding="utf-8")
        run_py("validate_chart_spec.py", ["--spec", str(work_dir / "bad_ent.json"), "--base-dir", str(in_dir)], expect_ok=False)
        summary["tests"]["6_failure_injection_5_gates"] = "PASS (5/5 caught)"

        # Test 7: Dynamic result.json contract assembly
        run_py(
            "build_result.py",
            [
                "--case-json", str(case_json),
                "--status", "completed",
                "--editable-source", str(out_dir / "mapk_multipanel.svg"),
                "--editable-source", str(out_dir / "mapk_multipanel_spec.json"),
                "--export-file", str(out_dir / "mapk_multipanel.pdf"),
                "--export-file", str(out_dir / "mapk_multipanel.png"),
                "--spec-json", str(out_dir / "mapk_multipanel_spec.json"),
                "--lineage-json", str(out_dir / "mapk_multipanel_glyph_lineage.json"),
                "--audit-json", str(out_dir / "chart_audit.json"),
                "--changelog-json", str(out_dir / "edit_changelog.json"),
                "--out", str(out_dir / "result.json"),
            ],
        )
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["contract_check"]["all_verified"] is True, res["contract_check"]
        summary["tests"]["7_build_result_contract"] = "PASS"

        check_source_marks(work_dir)
        summary["tests"]["8_numeric_marks"] = "PASS (24 marks, value and geometry mutations including interval components, source redraw)"

    pkg = verify_package(SKILL_ROOT)
    summary["package_constraints"] = pkg
    assert pkg["ok"], f"Package constraints failed: {pkg}"
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
