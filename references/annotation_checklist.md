# Six-Checkpoint Scientific Data Chart Audit Specification

Every scientific data figure generated or edited by `sci-chart-forge` is audited against six explicit quality checkpoints:

## 1. Scientific Entities (`scientific_entities`)
- Gene symbols, protein names, species, cell lines, compounds, and condition labels must match the exact spelling and capitalization in the primary source table or paper.
- Never normalize away biologically meaningful distinctions (e.g., `TP53` vs `Trp53`, `MEK1/2` vs `MEK1`, `IC50` vs `EC50`).
- Zero hallucinated entities absent from `/input/` files.

## 2. Spatial Relationships & Layout (`spatial_layout`)
- Multi-panel figures (`A`, `B`, `C`, `D`) must have bold top-left panel identifiers, aligned grids, and zero overlapping titles, axis labels, tick labels, or legends.
- Canvas margins must prevent border clipping (`border_clipping_detected == false`).
- Long categorical tick labels must rotate or wrap cleanly rather than colliding.

## 3. Data Encoding & Numerical Fidelity (`data_encoding`)
- Every plotted bar height, line coordinate, scatter point, box summary, error bar length, and heatmap cell value must match the actual source table within floating-point precision (`<= 1e-6`).
- Every plotted primitive must have a bidirectional lineage entry in `glyph_lineage.json` AND `data-source-*` attributes in the editable SVG linking back to exact `(source_file, sha256, column, row_indices)`.
- Log scales must never silently hide non-positive values; non-positive rows must be explicitly disclosed in `uncertainties`.

## 4. Legend & Annotation Integrity (`annotations_and_legend`)
- Every numeric axis must display both quantity name and unit/magnitude (e.g., `Concentration (nM)`, `Relative expression (fold vs Ctrl)`).
- Legend series names, count, order, colors, and markers must match the plotted source categories 1:1 (`exact_parity == true`).
- Whenever error bars are plotted, `error_definition` (`SD`, `SEM`, `95% CI`, `IQR`, or exact column definition) MUST be explicitly stated in the legend, subtitle, or caption.
- Significance markers (`*`, `**`, `***`, `ns`, exact `p`-values) must come strictly from source files (never fabricated or recomputed unprompted) and include `source_ref`.
- Sample sizes (`n=...`) must match exact non-null observation counts in the source table.
- Chinese / CJK annotations must resolve to an installed CJK font (no tofu boxes).

## 5. Editable Source & Reproducibility (`editable_source`)
- Editable SVG MUST use `svg.fonttype = 'none'` so every title, axis label, tick label, and legend label stays a real selectable `<text>` node (never converted to `<path>` outlines).
- Deliver both the editable `.svg` AND the deterministic `chart_spec.json` (plus source file SHA-256 hash) so any reviewer can re-run `render_chart.py` and reproduce the exact same figure.
- For existing-figure edit tasks, use `edit_chart_svg.py` to modify the original SVG in-place and preserve untouched data geometry + emit `edit_changelog.json`.

## 6. Export Compliance (`export_compliance`)
- Deliver real rendered `.pdf` (`pdf.fonttype = 42`, selectable embedded TrueType text) and `.png` (≥300 DPI at target journal physical width in mm; optional `.tiff` or transparent background when requested).
- Verify effective print font sizes (`>= preset.min_font_pt`), stroke widths (`>= preset.min_stroke_pt`), non-blank pixel rendering, and exact pixel dimensions.

## Numerical checks

Grouped bar labels show the number of valid plotted observations for each category. Equal counts can share one line. Unequal groups are named individually. For pre-aggregated rows keep show_n off and cite the original n explicitly. Distinguish standard deviation from SEM and confidence intervals. The ci95 helper uses a normal approximation (1.96 SEM), so use it only when appropriate.

An optional significance source_ref can include file, locator, evidence, row (header row 1), p_column, group_column and label_column. See the synthetic statistics CSV. The supplied values and labels must match the source exactly. Verify the test, correction method and conditions independently. A changed replicate file may invalidate earlier statistics even when the statistics CSV itself is unchanged.

SVG interval_groups in the lineage record stem and cap IDs separately. Geometry checks detect later changes against the saved drawing. Check the initial drawing against source values and actual axis ticks. After an SVG edit use --reexport and keep the new audit. Do not reuse a previous render's report.
