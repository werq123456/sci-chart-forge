---
name: sci-chart-forge
description: Source-bound scientific data chart generation, reusable journal style transfer, six-checkpoint annotation and numerical fidelity auditing, bidirectional glyph-to-source-data lineage injection, and non-destructive source-preserving SVG chart editing with editable SVG/PDF/PNG export.
---

# Scientific Data Chart Generation & Source-Preserving Editing (`sci-chart-forge`)

Use this skill whenever tasked with generating, restyling, auditing, or editing scientific data charts (`source_value_chart`, multi-panel figures, heatmaps, bar/line/scatter/box/violin/volcano/dot plots) while maintaining exact numerical parity, bidirectional source-data traceability, editable vector outputs, and journal publication compliance.

Read /input/case.json and task.md first. Identify exact requested changes and protected objects. Record case_id, output_contract, working units, intended size and file types. Use actual materials regardless of noisy labels. Save an editable first draft before polishing.

```bash
S=/skills/weekly-skill/scripts
W=/app/work
O=/app/output
mkdir -p "$W" "$O"
python3 "$S/inspect_data.py" --input-dir /input --out-json "$W/data.json" --out-md "$W/intake.md"
```

Open the original table and inspect column types, sheet, units, identifiers, category order, missing values and duplicate keys. Verify denominators, log scales, filters and whether rows are independent observations. A paper image may guide the design. Use the table for numbers. To check a source panel, run inspect_data.py --render-pdf /input/paper.pdf --page 5 --dpi 220 --out-png /app/work/page.png with the actual page.

## Generate or update a data plot

Use the [synthetic example](examples/example_chart_spec.json) or [spec fields](schemas/chart_spec.schema.json). For instance, adapt this minimal spec to actual column names and the documented statistic.

```json
{"spec_version":"1.0","case_id":"replace-with-input-id","output_stem":"figure","journal_preset":"nature_double","title":"Strength by batch","panels":[{"panel_id":"A","chart_type":"grouped_bar","data_file":"strength.csv","x_column":"Batch","category_column":"Material","y_column":"Strength","y_unit":"MPa","x_label":"Batch","y_label":"Strength","aggregate":"mean","show_points":true,"show_n":true,"error_mode":"sd","error_definition":"Sample SD"}]}
```

```bash
python3 "$S/validate_chart_spec.py" --spec "$W/chart.json" --base-dir /input --out "$W/validation.json"
python3 "$S/render_chart.py" --spec "$W/chart.json" --base-dir /input --out-dir "$O"
python3 "$S/audit_chart.py" --svg "$O/figure.svg" --png "$O/figure.png" --pdf "$O/figure.pdf" --lineage "$O/figure_glyph_lineage.json" --out-report "$O/audit.json"
```

For a style change, rerender with --preset and audit with the same preset. For a changed table rerun from the spec, update every affected caption, sample size, conclusion and comparison. Compare old and new source rows, chart marks and uncertainty endpoints. Re-evaluate annotations against the current source. Do not carry unsupported significance stars forward. See [numerical checks](references/annotation_checklist.md).

Raw observations support replicate marks and sample SD. For reported summaries preserve the supplied intervals and true n. Disable show_n when row counts are not sample sizes. If a specialized encoding or asymmetric interval needs a custom plot, use a reproducible vector script, editable labels, source row IDs, axis units, and the original uncertainty definition. For a schematic panel use native SVG layers. Keep sources and scientific meaning intact across the layout.

## Change an existing SVG

Inspect the original XML, legend, transformed positions and displayed colors. Follow [edit operations](examples/example_edit_ops.json). Target only the requested scope. Confirm old values and preserve unrelated groups, styles and axes. For data changes regenerate from the real source when available.

```bash
python3 "$S/edit_chart_svg.py" --svg /input/original.svg --ops "$W/ops.json" --out-svg "$O/figure.svg" --out-changelog "$O/changes.json"
python3 "$S/audit_chart.py" --svg "$O/figure.svg" --png "$O/figure.png" --pdf "$O/figure.pdf" --reexport --out-report "$O/audit.json"
```

## Validate and deliver

Check the PNG at intended size and inspect the PDF. Verify legend order and group identity, n and exclusions, zero baseline or scale, reference lines, error bars, color key, text clipping, and each changed mark. The audit compares source values and exported geometry to recorded versions. Independently read at least one typical and one extreme value against the axis. For a native edit compare both versions. Use [troubleshooting](references/troubleshooting.md) for specific failures.

```bash
python3 "$S/build_result.py" --case-json /input/case.json --editable-source "$O/figure.svg" --editable-source "$O/figure_spec.json" --export-file "$O/figure.pdf" --export-file "$O/figure.png" --lineage-json "$O/figure_glyph_lineage.json" --audit-json "$O/audit.json" --out "$O/result.json" --strict-contract
```

Adapt filenames. For edited sources supply --changelog-json and omit nonexistent spec and lineage flags. Use --extra-fields with real JSON values for custom fields. Check every contract key, type, path, source version, edit and uncertainty. Give a partial result with precise limitations for missing materials or failed exports.
