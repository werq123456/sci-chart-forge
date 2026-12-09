# Troubleshooting & Edge-Case Recovery Guide

## 1. Missing Columns or Renamed Headers
- **Symptom**: `validate_chart_spec.py` fails with `column 'X' does not exist`.
- **Recovery**: Check exact column names (including trailing spaces, units in headers like `Conc (nM)`, or multi-sheet `.xlsx` tab names) in `/app/work/data_intake.json`. Map exact source column names verbatim in `chart_spec.json` and use `x_label`/`y_label` for clean display labels.

## 2. Missing Values (NA/NaN) and Mixed-Type Numeric Columns
- **Symptom**: `inspect_data.py` reports `missing_rows` or `mixed_non_numeric` (e.g., `"<0.001"`, `"ND"`, `"12.4*"`).
- **Recovery**:
  1. Never silently fabricate or impute replacement values.
  2. `render_chart.py` excludes unparseable/NA observations per cell and records exact surviving `source_rows` and exact `n` in `glyph_lineage.json`.
  3. Explicitly list the excluded rows and raw strings (e.g., below limit of detection `"<0.001"`) in `chart_spec.json["uncertainties"]` and `--uncertainty`.

## 3. Extreme Scale Spans & Log-Axis Non-Positive Values
- **Symptom**: `inspect_data.py` flags `positive_span_ratio >= 1000` or `validate_chart_spec.py` warns `y_scale='log' has non-positive value(s)`.
- **Recovery**:
  - When data spans ≥3 orders of magnitude and all values are positive, set `"y_scale": "log"` and state log scale in the axis label/caption.
  - When zeros/negatives exist, do NOT add an arbitrary pseudocount without stating it; prefer linear scale (or split into two panels) and document any excluded non-positive rows transparently.

## 4. Category Case / Whitespace Typos (`"Control"` vs `"control "`)
- **Symptom**: `inspect_data.py` flags `case_whitespace_variants`.
- **Recovery**: Inspect the raw rows before plotting. If the discrepancy is a confirmed formatting artifact (not two distinct biological entities like `TP53` vs `Trp53`), clean into `/app/work/cleaned_data.csv` with a reproducible script, record both raw and cleaned SHA-256 hashes, and document the normalization in `uncertainties`.

## 5. Missing Error-Bar Definition or Unverified Significance Stars
- **Symptom**: `validate_chart_spec.py` fails because `error_definition` is empty or a `significance` entry lacks `source_ref`.
- **Recovery**:
  - Search the primary PDF/text/sheet notes for whether error values are `SD`, `SEM`, `95% CI`, or `IQR`. If truly unspecified in all input materials, state `"Error column from source table (statistic type unspecified in source)"` and log in `uncertainties`.
  - Never compute or invent significance stars if not present in the source table/paper.

## 6. Long Labels, Crowded Multi-Panels, or Border Clipping
- **Symptom**: `audit_chart.py` warns `border_clipping_detected` or tick labels overlap in the rendered PNG.
- **Recovery**:
  - Increase `width_mm` or `height_mm` (within `preset.max_height_mm`), switch from `nature_single` (89 mm) to `nature_double` (183 mm), or reduce `layout.cols` (e.g., stack panels vertically `rows: 2, cols: 1`).
  - Use concise `legend_loc: "upper right"` or `"best"`, and avoid redundant long subtitles inside cramped subplots.

## 7. Chinese / CJK Glyph Rendering ("Tofu" Boxes)
- **Symptom**: Labels contain Chinese characters and Linux container lacks Windows fonts.
- **Recovery**: `font_utils.py` automatically detects installed CJK fonts (`Noto Sans CJK SC`, `WenQuanYi Micro Hei`, `Source Han Sans SC`) via `fc-list` and Matplotlib `fontManager` and prepends them to `rcParams['font.sans-serif']`. If `cjk_font_available == false`, disclose this container limitation in `uncertainties`.

## 8. Source Data Updated After Rendering (Stale Figure Detection)
- **Symptom**: `audit_chart.py` fails `3_data_encoding` with `SHA-256 mismatch`.
- **Recovery**: Re-run `render_chart.py` with the unchanged `chart_spec.json` and `--base-dir /input`; all glyphs, error bars, `n` counts, legends, and embedded SVG `data-source-*` attributes synchronize automatically.

## 9. Office / LaTeX Editable Outputs & Preview Fallbacks
- If a case explicitly asks for `.pptx`, include `"pptx"` in `export_formats` (uses `python-pptx` if available) and render previews via:
  ```bash
  libreoffice --headless --convert-to pdf --outdir /app/output /app/output/chart.pptx
  pdftoppm -png -r 300 /app/output/chart.pdf /app/output/chart_slide_preview
  ```
- When re-exporting an edited `.svg` via `audit_chart.py --reexport`, the backend automatically cascades across `inkscape` → `rsvg-convert` → `cairosvg` → headless `chromium`/`chrome`/`msedge` → `pymupdf`.
