---
name: sci-chart-forge
description: Source-bound scientific data chart generation, reusable journal style transfer, six-checkpoint annotation and numerical fidelity auditing, bidirectional glyph-to-source-data lineage injection, and non-destructive source-preserving SVG chart editing with editable SVG/PDF/PNG export.
---

# Scientific Data Chart Generation & Source-Preserving Editing (`sci-chart-forge`)

Use this skill whenever tasked with generating, restyling, auditing, or editing scientific data charts (`source_value_chart`, multi-panel figures, heatmaps, bar/line/scatter/box/violin/volcano/dot plots) while maintaining exact numerical parity, bidirectional source-data traceability, editable vector outputs, and journal publication compliance.

## Inspect the source

Read case.json, task.md, the resource manifest and the primary files. Record the required outputs, exact case ID, target size, allowed changes and exclusions. Set SKILL_DIR to the directory containing this document. Use actual paths when they differ.

~~~bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/inspect_data.py" --input-dir /input --out-json /app/work/data_intake.json --out-md /app/work/data_intake_summary.md
~~~

Inspect the summary, then check relevant columns, units, case-sensitive labels, treatment order, replicate identities, scale, missing values and outliers against original rows. For papers check figure legends and tables, using inspect_data.py --render-pdf /input/paper.pdf --page 5 --dpi 220 --out-png /app/work/page.png with the correct page number. Record page, panel and transcription when converting a table. Disclose estimates and missing observations. Never infer exact numbers, n, error type or significance from appearance.

Choose A for new charts, B for style or data changes, C for local SVG patches and D for custom designs. Save working files early. Follow the requested names throughout. The commands below assume output_stem scientific_chart and nature_double.

### Mode A — Source-Bound Scientific Chart Generation

Use [a working multi-panel example](examples/example_chart_spec.json) for field names. Replace example values and paths. Keep bars anchored at zero, use redundant marker shapes for series and choose consistent scales for comparable panels. When multiple rows share one x value, specify a justified aggregation or use scatter for individual measurements. Do not label pooled observations as independent replicates.

1. **Author `/app/work/chart_spec.json`** conforming to `$SKILL_DIR/schemas/chart_spec.schema.json`:
   - Choose `journal_preset` from `$SKILL_DIR/references/journal_styles.json` (`nature_single`, `nature_double`, `cell_full`, `science_double`, `ieee_double`, `grant_cn`, `slide_16x9`).
   - Define 1 or more `panels` (`bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`) with exact `data_file`, column names, `x_unit`/`y_unit`, `show_points` (recommended `true` for replicate bar/box plots), `show_n: true`, `error_mode` + explicit `error_definition`, and strictly source-grounded `significance` brackets (`source_ref` mandatory).
2. **Run the Pre-Render Validation Gate** (must NOT return `FAIL`):
   ```bash
   python3 "$SKILL_DIR/scripts/validate_chart_spec.py" \
     --spec /app/work/chart_spec.json \
     --base-dir /input \
     --out /app/work/spec_validation.json
   ```
3. **Render Editable SVG (with `data-source-*` DOM Lineage) + Vector PDF + 300+ DPI PNG**:
   ```bash
   python3 "$SKILL_DIR/scripts/render_chart.py" \
     --spec /app/work/chart_spec.json \
     --out-dir /app/output \
     --base-dir /input
   ```
   This emits `/app/output/<stem>.svg`, `<stem>.pdf`, `<stem>.png`, `<stem>_glyph_lineage.json`, and `<stem>_spec.json`.

---

### Mode B — One-Command Journal Style Transfer or Data-Update Redraw

For style changes, compare the same row IDs, values and units before and after. For data updates, redraw from the new file, check changed rows and revise related annotations, caption and conclusions. Verify a changed point against the displayed axis as well as its SVG attributes. Check omitted_rows and inspect gaps for lines. Use the requested preset, for example
```bash
python3 "$SKILL_DIR/scripts/render_chart.py" \
  --spec /app/work/chart_spec.json \
  --out-dir /app/output \
  --base-dir /input \
  --preset cell_full
```
Add `--transparent` if a transparent background is requested for slides/posters.

---

### Mode C — Non-Destructive Source-Preserving SVG Chart Editing

When given an existing `.svg` chart to revise without redrawing data primitives from scratch:
1. Inspect existing `<text>` strings, IDs, and hex colors from `/app/work/data_intake.json`.
2. See [example edits](examples/example_edit_ops.json). **Author `/app/work/chart_edit_ops.json`** conforming to `$SKILL_DIR/schemas/chart_edit_ops.schema.json` (`replace_text`, `replace_color`, `apply_journal_style`, `set_transparent_background`, `update_attr`, `move_element`, `add_annotation_text`, `remove_element`, `verify_legend_against_table`). Every op requires `reason` and `source_ref`.
3. **Apply Patch & Record Element-Level Changelog**:
   ```bash
   python3 "$SKILL_DIR/scripts/edit_chart_svg.py" \
     --svg /input/original_chart.svg \
     --ops /app/work/chart_edit_ops.json \
     --out-svg /app/output/chart_edited.svg \
     --out-changelog /app/output/edit_changelog.json
   ```
4. **Re-export Real PDF/PNG Previews & Audit**:
   ```bash
   python3 "$SKILL_DIR/scripts/audit_chart.py" \
     --svg /app/output/chart_edited.svg \
     --png /app/output/chart_edited.png \
     --pdf /app/output/chart_edited.pdf \
     --preset nature_double \
     --reexport \
     --out-report /app/output/chart_audit.json
   ```

---

### Mode D — Custom Editable Matplotlib Script (Specialized Plots Outside the 10 Presets)

When a case requires dual-y or broken axes, survival curves, clustermaps, complex faceted grids, zoomed insets, or mixed schematic+chart layouts that exceed `chart_spec.json`:
1. Write a clean reproducible Python script in `/app/work/plot_custom.py` that reads the actual source file directly, uses `matplotlib.rcParams["svg.fonttype"] = "none"` and `matplotlib.rcParams["pdf.fonttype"] = 42` (plus journal dimensions/fonts from `$SKILL_DIR/references/journal_styles.json` and colorblind-safe colors from `$SKILL_DIR/references/palettes.json`), sets `gid` / `data-source-*` attributes where practical, and saves `/app/output/<stem>.svg`, `<stem>.pdf`, and `<stem>.png` (≥300 DPI).
2. Save a concise provenance JSON recording source file SHA-256, exact sheet/columns/rows used, error-bar definitions, and any excluded missing rows.
3. Run `audit_chart.py` on the generated SVG/PDF/PNG to verify selectable text, non-blank visual coverage, zero border clipping, and effective DPI.

---

### Step 3 — Run the Six-Checkpoint Automated Chart Audit

For Mode A / Mode B deliverables:
```bash
python3 "$SKILL_DIR/scripts/audit_chart.py" \
  --svg /app/output/scientific_chart.svg \
  --png /app/output/scientific_chart.png \
  --pdf /app/output/scientific_chart.pdf \
  --lineage /app/output/scientific_chart_glyph_lineage.json \
  --preset nature_double \
  --out-report /app/output/chart_audit.json
```

Verify all 6 checkpoints in `/app/output/chart_audit.json`:
- `1_scientific_entities`: compare every label against the source, including capitalization and aliases.
- `2_spatial_layout`: non-blank PNG, `border_clipping_detected == false`, effective DPI ≥ preset min.
- `3_data_encoding`: `source_hashes_verified > 0`, `errors == []` and check how many marks have SVG values. Metadata checks alone cannot validate geometry. Compare extreme values and at least one interior value against the actual axes, legend or color scale in each panel.
- `4_annotations_and_legend`: error-bar definitions & significance `source_ref` verified, CJK font checked.
- `5_editable_source`: `selectable_text_count > 0`, `svg_lineage_stamped_groups > 0`.
- `6_export_compliance`: PDF header valid and `text_selectable == true`.

If any `FAIL` or genuine visual issue appears (border clipping, overlapping ticks, missing selectable text, or numerical parity mismatch), adjust `width_mm`/`height_mm`/`layout`/`legend_loc` and re-run (max 2–3 passes). Treat `WARN` checks as advisory—never delete accurate scientific labels or entities solely to silence a warning. Visually inspect the rendered PNG before final delivery.

---

### Step 4 — Assemble & Verify `/app/output/result.json`

```bash
python3 "$SKILL_DIR/scripts/build_result.py" \
  --case-json /input/case.json \
  --status completed \
  --summary "Generated editable chart from the supplied data." \
  --editable-source /app/output/scientific_chart.svg \
  --editable-source /app/output/scientific_chart_spec.json \
  --export-file /app/output/scientific_chart.pdf \
  --export-file /app/output/scientific_chart.png \
  --spec-json /app/output/scientific_chart_spec.json \
  --lineage-json /app/output/scientific_chart_glyph_lineage.json \
  --audit-json /app/output/chart_audit.json \
  --out /app/output/result.json
```

For edits pass --changelog-json and use actual edited paths. Omit flags for absent inputs. Replace the summary with verified changes, checks and limitations. For a custom script include it as an editable source. Add --uncertainty for exclusions.

If `/input/case.json` declares custom `output_contract` fields, pass `--extra-fields /app/work/extra_fields.json` and verify `contract_check.all_verified == true`.

---

## 2. Exception & Edge-Case Handling

See `$SKILL_DIR/references/troubleshooting.md` for detailed recipes:
- **Missing columns / NA values / mixed strings**: Never impute missing numbers silently; `render_chart.py` skips empty/NA cells cleanly and records exact surviving `source_rows` & `n`. Disclose all missing/excluded rows in `uncertainties`.
- **Log scale with zeros or negatives**: Do not silently drop `<= 0` values without disclosing exact row indices and counts in `uncertainties` (or switch to linear / symlog justification).
- **Missing error-bar definition or significance evidence**: Never guess whether an error column is SD vs SEM, and never invent `*` brackets—either read the paper/caption to confirm or omit significance brackets and log in `uncertainties`.
- **Missing CJK or journal fonts**: `font_utils.py` automatically falls back to installed system fonts (`Noto Sans CJK SC` / `WenQuanYi Micro Hei` / `Liberation Sans` / `DejaVu Sans`) and records substitutions transparently.
- **Partial completion**: If source data is incomplete or a requested proprietary format cannot be exported, deliver all valid artifacts, set `--status partial`, and state exact limitations honestly.
