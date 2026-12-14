# `sci-chart-forge` — Source-Bound Scientific Data Chart Generation, Styling, Auditing & Editing Skill

`sci-chart-forge` is a deterministic, verification-first Agent Skill for **publication-grade scientific data chart generation, reusable journal style transfer, six-checkpoint annotation & numerical fidelity auditing, bidirectional glyph-to-source-data provenance, and non-destructive source-preserving SVG chart editing**.

```
Real Source Data (CSV / TSV / XLSX / JSON / Primary PDF / Existing SVG)
   │
   ▼  [1] inspect_data.py         (SHA-256 hashing; NA/outlier/scale-span/entity-typo profiling; font & tool discovery)
   │
   ├──► Mode A: Source-Bound Chart ──► chart_spec.json ──► validate_chart_spec.py (Hard Pre-Render Gate)
   │                                                          └──► render_chart.py (10 chart types, multi-panel A/B/C,
   │                                                               SVG fonttype=none + data-source-* injection, PDF 42, PNG/TIFF/PPTX)
   │
   ├──► Mode B: Style Transfer     ──► render_chart.py --preset cell_full [--transparent] (1-command journal restyle / data sync)
   │
   └──► Mode C: Source-Preserving  ──► chart_edit_ops.json ──► edit_chart_svg.py (In-place SVG DOM patch + edit_changelog.json)
   │
   ▼  [2] audit_chart.py           (6-Checkpoint Audit: Entities, Spatial/PNG, Bidirectional Data Parity, Annotations, Editability, Export)
   │
   ▼  [3] build_result.py          (Dynamic output_contract assembly & artifact verification -> /app/output/result.json)
```

---

## Core Innovations & Value Over Generic Plotting

1. **Trace rendered marks to source records** (`render_chart.py`, `mark_binding.py`, `audit_chart.py`)
   - Inspect `data-source-rows`, `data-value-column` and `data-plotted-value` on actual SVG marks. Each line marker can reference several rows. Scatter, volcano, dotplot and replicate markers identify individual rows. Each heatmap cell is an editable path even with annotations disabled.
   - The audit reopens the recorded worksheet, checks file hashes, recomputes values and uncertainties, and compares the SVG to the saved lineage. It checks local geometry against the initial render. Review axis selection, ancestor transforms, styling, clipping and scientific interpretation separately.
   - The self-test edits readings, verifies a changed mean and marker position, and tests deletion, duplication, movement, missing values, wrong rows and incorrect uncertainty. The fallback export may substitute fonts. Inspect the rendered legend and labels.
2. **Six-Checkpoint Publication Gate (`references/annotation_checklist.md`, `scripts/validate_chart_spec.py`, `scripts/audit_chart.py`)**:
   - Explicitly verifies all six publication dimensions: **Scientific Entities**, **Spatial Layout**, **Data Encoding**, **Legend & Annotations** (axis units, explicit error-bar definition, source-grounded significance brackets, `n`, CJK font safety), **Editable Source** (`svg.fonttype='none'`, reproducible spec), and **Export Compliance** (`pdf.fonttype=42` selectable text + ≥300 DPI PNG + non-blank / no border clipping).
3. **10 Scientific Chart Types + Multi-Panel Alignment + Reusable Journal Presets**:
   - `bar`, `grouped_bar` (with jittered raw-point strip overlay), `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap` (diverging/sequential colorbars + cell annotations), `volcano`, and `dotplot`.
   - Reusable presets in `references/journal_styles.json` (`nature_single`, `nature_double`, `cell_full`, `science_double`, `ieee_double`, `grant_cn`, `slide_16x9`) enable one-command journal transfer (`--preset`) and optional transparent background (`--transparent`) without touching source data.
4. **Non-Destructive Source-Preserving SVG Chart Editing (`scripts/edit_chart_svg.py`)**:
   - Patches existing SVG charts in-place (fix entity spelling, axis units, titles, colors, journal fonts, background transparency, and verify legend parity against a CSV table) while preserving >90% of untouched XML geometry and logging every diff in `edit_changelog.json`.
5. **CJK + Latin Cross-Platform Typography (`scripts/font_utils.py`)**:
   - Discovers installed fonts via `fc-list` / Matplotlib `fontManager` / Windows Fonts and automatically constructs Latin + CJK fallback chains so Chinese scientific labels render cleanly without tofu boxes.

---

## Directory Structure

| Path | Role |
|---|---|
| `SKILL.md` | Agent-facing Skill manifest (YAML frontmatter + 4-step operational workflow) |
| `README.md` | Complete documentation, installation, CLI reference, self-test evidence, boundaries |
| `GITHUB_URL.txt` | Public GitHub repository URL |
| `schemas/chart_spec.schema.json` | JSON Schema for single/multi-panel Source-Bound Chart Spec |
| `schemas/chart_edit_ops.schema.json` | JSON Schema for Source-Preserving SVG Chart Edit Ops |
| `references/journal_styles.json` | Nature/Cell/Science/IEEE/Grant-CN/Slide physical width, DPI, typography, spine presets |
| `references/palettes.json` | Okabe-Ito, Nature NPG, Science AAAS, Lancet, Grayscale, Sequential & Diverging colormaps |
| `references/annotation_checklist.md` | Formal six-checkpoint scientific chart audit checklist |
| `references/troubleshooting.md` | Recovery playbooks for NAs, log scales, entity typos, CJK fonts, stale data, renderers |
| `scripts/font_utils.py` | Cross-platform font discovery & CJK-safe Matplotlib font list builder |
| `scripts/inspect_data.py` | Evidence-first CSV/TSV/XLSX/JSON/PDF/SVG/Office profiler with SHA-256 & anomaly detection |
| `scripts/validate_chart_spec.py` | Pre-render gate (columns, entity spelling, error-bar definition, significance `source_ref`) |
| `scripts/render_chart.py` | 10-type multi-panel Matplotlib engine + SVG `data-source-*` lineage injector + PDF/PNG/TIFF/PPTX |
| `scripts/edit_chart_svg.py` | Non-destructive in-place SVG chart editor & element-level diff logger |
| `scripts/audit_chart.py` | Six-checkpoint automated auditor & multi-backend SVG→PDF/PNG re-exporter |
| `scripts/build_result.py` | Dynamic `/input/case.json` `output_contract` assembler & artifact verifier |
| `scripts/self_test.py` | Reproducible end-to-end & 5-gate failure-injection test suite |
| `examples/` | Clearly labeled synthetic illustrative inputs, editable SVG, edit ops, and output sample |

---

## Dependencies & Reproducible Verification

- **Required for chart rendering**: Python `3.9+`, `matplotlib`, `numpy`.
- **Optional (auto-detected with graceful fallbacks)**: `pandas`/`openpyxl` (Excel `.xlsx`), `Pillow` (pixel visual audit & LZW TIFF), `pymupdf` (`fitz`) or `pdftotext` (PDF parsing & PDF selectable-text check), `inkscape` / `rsvg-convert` / `cairosvg` / headless `chromium` (re-exporting edited SVGs), `python-pptx` (optional `.pptx` slide wrapper).
- **Fonts**: On Linux containers, `fonts-liberation`, `fonts-dejavu-core`, and `fonts-noto-cjk` provide full Latin + CJK coverage.

Run the full automated verification suite:

```bash
python3 scripts/self_test.py
```

---

## Scope Boundaries & Limitations

- **In Scope**: Data-to-glyph chart generation, reusable journal style transfer, six-checkpoint annotation & numerical fidelity verification, bidirectional source-data provenance, editable vector SVG/PDF/PNG/TIFF/PPTX export, and non-destructive SVG chart editing.
- **Out of Scope**: Statistical test selection or re-deriving experimental hypothesis tests, experimental protocol design, and artistic cover illustration.
- **Known Limits**: Very high-density heatmaps (>120 cells) disable per-cell numeric text automatically to avoid visual crowding; scanned PDFs require OCR (`pdftoppm` + `tesseract`); non-positive observations on log axes are never silently altered without explicit disclosure in `uncertainties`.
