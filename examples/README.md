# Minimal Worked Examples (Illustrative Only)

> **IMPORTANT**: Everything in `examples/` is a **synthetic illustrative example** demonstrating the Skill's CLI interface, bidirectional SVG data lineage, and output contract. None of these files are official hidden test cases or pre-computed answers.

## Files Included

1. **Mode A — Multi-Panel Source-Bound Scientific Chart (`example_chart_spec.json`)**
   - Source tables: `example_expression.csv` (replicates with 1 explicit NA row), `example_heatmap.csv` (pathway Z-score matrix) and example_statistics.csv (supplied synthetic adjusted p-values for annotations).
   - Illustrative editable SVG output: `example_chart_output.svg` (`svg.fonttype='none'`, with embedded `data-source-file`, `data-source-sha256`, `data-source-rows`, `data-plotted-value`, `data-n` attributes).
   - Run:
     ```bash
     python3 scripts/validate_chart_spec.py --spec examples/example_chart_spec.json --base-dir examples
     python3 scripts/render_chart.py --spec examples/example_chart_spec.json --out-dir /tmp/chart_out --base-dir examples
     python3 scripts/audit_chart.py --svg /tmp/chart_out/example_multipanel.svg \
       --png /tmp/chart_out/example_multipanel.png --pdf /tmp/chart_out/example_multipanel.pdf \
       --lineage /tmp/chart_out/example_multipanel_glyph_lineage.json --preset nature_double
     ```

2. **Mode B — One-Command Journal Style Transfer**
   ```bash
   python3 scripts/render_chart.py --spec examples/example_chart_spec.json \
     --out-dir /tmp/chart_cell --base-dir examples --preset cell_full --transparent
   ```

3. **Mode C — Non-Destructive Source-Preserving SVG Chart Edit (`example_edit_ops.json`)**
   ```bash
   python3 scripts/edit_chart_svg.py --svg examples/example_chart_output.svg \
     --ops examples/example_edit_ops.json --out-svg /tmp/chart_edited.svg --out-changelog /tmp/edit_changelog.json
   ```

4. **Structured Output Contract Sample (`example_result.json`)**
   - Demonstrates all 6 audit checkpoints, source SHA-256 provenance, and honest uncertainty notes.
