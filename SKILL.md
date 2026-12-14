---
name: sci-chart-forge
description: Source-bound scientific data chart generation, reusable journal style transfer, six-checkpoint annotation and numerical fidelity auditing, bidirectional glyph-to-source-data lineage injection, and non-destructive source-preserving SVG chart editing with editable SVG/PDF/PNG export.
---

# Scientific Data Chart Generation & Source-Preserving Editing (`sci-chart-forge`)

Use this skill whenever tasked with generating, restyling, auditing, or editing scientific data charts (`source_value_chart`, multi-panel figures, heatmaps, bar/line/scatter/box/violin/volcano/dot plots) while maintaining exact numerical parity, bidirectional source-data traceability, editable vector outputs, and journal publication compliance.

## 0. Locate Skill Root & Non-Negotiable Rules

Resolve `SKILL_DIR` dynamically (defaults to `/skills/weekly-skill` inside the evaluation container):

```bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || export SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
mkdir -p /app/work /app/output
```

### Hard Rules (Never Violate)
1. **Actual Files Are Ground Truth**: Always read `/input/case.json`, `task.md`, `environment/resources.yaml`, and every attached primary file (CSV/TSV/XLSX/JSON tables, primary paper PDFs, existing SVG charts). Never invent numbers, error bars, `p`-values, significance stars, sample sizes `n`, or gene/protein/compound names from noisy domain labels.
2. **Scope Discipline**: Focus on data-to-glyph fidelity, reusable styling, six-checkpoint annotation auditing, bidirectional lineage, and editable export. Do **not** fabricate statistical significance tests or alter raw source measurements silently.
3. **Six Mandatory Checkpoints**:
   - **Scientific entities**: Exact spelling/capitalization of genes, proteins, species, compounds, and conditions from source files.
   - **Spatial layout**: Aligned multi-panel grids (`A`/`B`/`C`), rotated/wrapped long labels, zero clipping or legend occlusion.
   - **Data encoding**: Exact numerical parity between source rows and plotted heights/positions/colors; bidirectional `glyph_lineage.json` + SVG `data-source-*` attributes + source file SHA-256.
   - **Legend & annotations**: Axis titles with physical units/magnitude, 1:1 series-to-legend parity, explicit `error_definition` (`SD`/`SEM`/`95% CI`/`IQR`) whenever error bars appear, `source_ref` on every significance bracket, accurate `n`, and CJK-safe fonts.
   - **Editable source**: Vector `.svg` with `svg.fonttype = 'none'` (selectable `<text>`, never outlined paths) + reproducible `chart_spec.json` (or in-place patched `.svg` + `edit_changelog.json` for edit tasks).
   - **Export compliance**: Real rendered `.pdf` (`pdf.fonttype = 42`, selectable text) and `.png` (≥300 DPI at target journal width; optional `.tiff`/`.eps`/`.pptx` or transparent background when requested).
4. **Save Honest Deliverables Early & Refine Incrementally**: Within your first ~15–20 turns, write working editable `.svg`, rendered `.pdf`/`.png`, `glyph_lineage.json`, and `/app/output/result.json`, then iterate until all 6 audit checkpoints pass.

---

## 1. Step-by-Step Execution Workflow

### Step 1 — Evidence-First Data, PDF, SVG & Environment Profiling
Run `inspect_data.py` first to hash all source files (SHA-256), profile columns (missing values, row numbers, IQR outliers, scale spans, entity case variants), inspect PDFs/SVGs, and discover installed fonts:

```bash
python3 "$SKILL_DIR/scripts/inspect_data.py" \
  --input-dir /input \
  --out-json /app/work/data_intake.json \
  --out-md /app/work/data_intake_summary.md
```

Inspect `/app/work/data_intake_summary.md` and `/app/work/data_intake.json`:
- Record exact `case_id` and every field in `output_contract` from `/input/case.json`.
- Check every flagged data anomaly (missing values, non-numeric entries, >1000× scale spans, case/whitespace variants in entity names). Never silently drop rows without logging in `uncertainties`.
- If a primary PDF is provided (e.g., biological `figure03` source paper), read the extracted text carefully and render ONLY the target figure page to PNG for direct visual verification of units, error-bar definitions, `n`, and reported annotations:
  ```bash
  python3 "$SKILL_DIR/scripts/inspect_data.py" \
    --render-pdf /input/paper.pdf --page 5 --dpi 220 \
    --out-png /app/work/pdf_page5.png
  ```

### Step 2 — Choose Execution Mode (Combine When Needed)

| Case Input Pattern | Mode | Primary Scripts |
|---|---|---|
| CSV/TSV/XLSX/JSON source data (or paper tables) matching the 10 standard chart types (`bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`) | **Mode A: Source-Bound Chart Generation** | `validate_chart_spec.py` → `render_chart.py` → `audit_chart.py` |
| Existing `chart_spec.json` or data figure needing target journal style transfer (e.g., Nature → Cell/IEEE/Grant-CN) or data update redraw | **Mode B: Reproducible Style Transfer / Data-Update Redraw** | `render_chart.py --preset <target>` → `audit_chart.py` |
| Existing editable `.svg` chart requiring in-place text/entity/unit/color/font/transparency edits while preserving original data geometry | **Mode C: Source-Preserving SVG Chart Edit** | `edit_chart_svg.py` → `audit_chart.py --reexport` |
| Specialized/custom chart outside the 10 built-in presets (e.g., dual-y/broken axes, Kaplan-Meier survival, clustermap, stacked horizontal bar, inset zoom, or hybrid biological figure03 data panels) | **Mode D: Custom Editable Matplotlib Script + Audit** | Dedicated Python script (`svg.fonttype='none'`, `pdf.fonttype=42`) → `audit_chart.py` |

---

### Mode A — Source-Bound Scientific Chart Generation

1. **Author `/app/work/chart_spec.json`** conforming to `$SKILL_DIR/schemas/chart_spec.schema.json`:
   - Choose `journal_preset` from `$SKILL_DIR/references/journal_styles.json` (`nature_single`, `nature_double`, `cell_full`, `science_double`, `ieee_double`, `grant_cn`, `slide_16x9`).
   - Define 1 or more `panels` (`bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`) with exact `data_file`, column names, `x_unit`/`y_unit`, `show_points` (recommended `true` for replicate bar/box plots), `show_n: true`, `error_mode` + explicit `error_definition`, and strictly source-grounded `significance` brackets (`source_ref` mandatory).
   - For XLSX, set each panel's `sheet` to the exact tab name. Preserve the original row order and record filtering. For line charts repeated (series, x) values aggregate to a mean by default. Use `aggregate: "median"` only when justified. SD/SEM/CI require at least two observations. A singleton keeps its marker without an estimated error bar. Choose scatter to show each observation separately.
   - Wide heatmaps use `row_label_column` and ordered `value_columns`. Long heatmaps use `x_column`, `y_column`, `color_column` with one value per pair. Resolve duplicate cells from source instructions. Check blanks against true zeros. For volcano plots supply the raw probability threshold (e.g. 0.05), setting `p_is_neg_log10` only for a transformed y column. Never silently assign an arbitrary limit to reported zero probabilities.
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

To restyle for another journal or re-render after source data updates and verify the new lineage:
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
2. **Author `/app/work/chart_edit_ops.json`** conforming to `$SKILL_DIR/schemas/chart_edit_ops.schema.json` (`replace_text`, `replace_color`, `apply_journal_style`, `set_transparent_background`, `update_attr`, `move_element`, `add_annotation_text`, `remove_element`, `verify_legend_against_table`). Every op requires `reason` and `source_ref`.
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
- `1_scientific_entities`: zero misspelled or missing source entity names.
- `2_spatial_layout`: non-blank PNG, `border_clipping_detected == false`, effective DPI ≥ preset min.
- `3_data_encoding` for generated charts with `binding_version: 2` requires accessible sources and equal nonzero counts for `source_values_recomputed`, `svg_dom_values_verified` and `glyph_values_checked`. Resolve mismatches before claiming coverage. A summary glyph represents an entire box or violin. For external SVGs without lineage, document exactly which measurements can be recovered and which remain unknown.
- `4_annotations_and_legend`: error-bar definitions & significance `source_ref` verified, CJK font checked.
- `5_editable_source`: `selectable_text_count > 0`, `svg_lineage_stamped_groups > 0`.
- `6_export_compliance`: PDF header valid and `text_selectable == true`.

Spot-check the actual figure against the source. Pick a low and a high value in each panel, plus one exceptional value if present. Record the sheet, rows, column, calculation, unit and SVG ID. Read back the plotted position using the ticks or compare its fill with the color scale. Check that legends identify the right series and size encoding. Local path checks catch movement after rendering but do not establish that the chosen scale or scientific interpretation is right. When inputs change, regenerate the SVG, PDF, PNG, captions, lineage and result together. Keep the original for comparison.

If any `FAIL` or genuine visual issue appears (border clipping, overlapping ticks, missing selectable text, or numerical parity mismatch), adjust `width_mm`/`height_mm`/`layout`/`legend_loc` and re-run (max 2–3 passes). Treat `WARN` checks as advisory—never delete accurate scientific labels or entities solely to silence a warning. Visually inspect the rendered PNG before final delivery.

---

### Step 4 — Assemble & Verify `/app/output/result.json`

```bash
python3 "$SKILL_DIR/scripts/build_result.py" \
  --case-json /input/case.json \
  --status completed \
  --summary "Editable chart and exports generated. See the attached audit for verified counts and limitations." \
  --editable-source /app/output/scientific_chart.svg \
  --editable-source /app/output/scientific_chart_spec.json \
  --export-file /app/output/scientific_chart.pdf \
  --export-file /app/output/scientific_chart.png \
  --spec-json /app/output/scientific_chart_spec.json \
  --lineage-json /app/output/scientific_chart_glyph_lineage.json \
  --audit-json /app/output/chart_audit.json \
  --out /app/output/result.json
```

If `/input/case.json` declares custom `output_contract` fields, pass `--extra-fields /app/work/extra_fields.json` and verify `contract_check.all_verified == true`.

---

## 2. Exception & Edge-Case Handling

See `$SKILL_DIR/references/troubleshooting.md` for detailed recipes:
- **Missing columns / NA values / mixed strings**: Never impute missing numbers silently; `render_chart.py` skips empty/NA cells cleanly and records exact surviving `source_rows` & `n`. Disclose all missing/excluded rows in `uncertainties`.
- **Log scale with zeros or negatives**: Do not silently drop `<= 0` values without disclosing exact row indices and counts in `uncertainties` (or switch to linear / symlog justification).
- **Missing error-bar definition or significance evidence**: Never guess whether an error column is SD vs SEM, and never invent `*` brackets—either read the paper/caption to confirm or omit significance brackets and log in `uncertainties`.
- **Missing CJK or journal fonts**: `font_utils.py` automatically falls back to installed system fonts (`Noto Sans CJK SC` / `WenQuanYi Micro Hei` / `Liberation Sans` / `DejaVu Sans`) and records substitutions transparently.
- **Partial completion**: If source data is incomplete or a requested proprietary format cannot be exported, deliver all valid artifacts, set `--status partial`, and state exact limitations honestly.
