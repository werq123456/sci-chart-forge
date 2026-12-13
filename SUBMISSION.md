# 科研数据图表生成与编辑 — 作品提交说明

## 好任务

科研人员向 *Nature*、*Cell*、*Science*、*IEEE* 投稿或撰写基金/汇报材料时，数据图表不仅要美观，更要经得起审稿人与合作者的逐项溯源核查。现有通用 Agent 与绘图脚本在该场景中高频暴露五类隐蔽失效：

1. **图元与源数据脱节**：柱高、散点坐标或热图色阶与原始 CSV/XLSX 数值不一致，缺失值或异常值被静默丢弃或填补，没人能反查每根柱子究竟对应源表的哪几行、哪几列。
2. **标注与统计语义错乱**：坐标轴漏写物理单位或量级、图例与数据系列错位、画了误差棒却不写明是 SD / SEM / 95% CI、甚至凭空编造显著性星号与样本量 `n`。
3. **跨期刊样式迁移成本高与中文乱码**：换期刊模板或制作中文汇报图时手工改字号、线宽、图幅和配色极易遗漏，且 Linux 容器中常见中文字体缺失导致“豆腐块”乱码。
4. **破坏性改图与不可编辑导出**：仅输出栅格 PNG 或将 SVG 文字转曲为 `<path>`，导致评审提出微调标签、单位或配色时不得不整图重画。
5. **缺少客观可复核审计链**：缺少对源数据哈希、双向图元血缘、边界裁切、DPI 与 PDF 文字可选性的闭环自检。

## 好作品

本作品交付一套完整、可复跑、源数据绑定的科研数据图表生成与保真编辑 Skill（`sci-chart-forge`），由 8 个模块化脚本、2 套 JSON Schema、3 份样式/配色/核查规范及离线自测套件组成：

- **证据优先数据与 PDF/SVG 画像（`scripts/inspect_data.py`）**：单命令计算 `/input` 全文件 SHA-256 哈希，深度剖析 CSV/TSV/XLSX 列结构、精确行号、缺失值、混合非数值、IQR 异常值、千倍量级跨度与实体大小写变体，盘点已有 SVG DOM 与系统字体；并支持按需定点渲染/裁剪论文 PDF 指定页（`--render-pdf` / `--crop-rect`）以核对原图单位与误差定义。
- **源数据绑定十类图表与双向血缘引擎（`scripts/validate_chart_spec.py` + `scripts/render_chart.py`）**：支持柱状图、分组柱状图、堆叠柱状图、折线图、散点图、箱线图、小提琴图、热图、火山图、气泡点图及多面板 `A/B/C` 组合图；强制 `svg.fonttype = 'none'` 与 `pdf.fonttype = 42` 保持矢量文字可编辑，自动将源文件名、行号与绘制数值写入 SVG DOM `data-source-*` 属性并同步生成 `*_glyph_lineage.json`，实现“数据行 ↔ 图元”双向可追溯；同时内置 `nature_single` / `nature_double` / `cell_full` / `science_double` / `ieee_double` / `grant_cn` / `slide_16x9` 七套可复用期刊样式预设与色盲友好配色，支持一键换样式与透明背景导出。
- **保真外科手术式 SVG 改图（`scripts/edit_chart_svg.py`）**：面向已有 `.svg` 改图需求，在不重绘原始数据几何的前提下，通过声明式 JSON 补丁完成精准文本替换、配色切换、期刊样式对齐、透明背景与图例-源表核验，保护 Inkscape/XLink 命名空间并输出含前后 SHA-256 与未改动元素保留率的 `edit_changelog.json`。
- **特种图表自由扩展出口（Mode D）**：针对双 Y 轴、断轴、生存曲线、聚类热图等超出 10 类预设的复杂科研图表，规范化支持编写专用可编辑 Matplotlib 脚本并无缝接入同一套六维审计与契约封装流程。
- **六检查点自动审计与多后端重导出（`scripts/audit_chart.py`）**：独立回读磁盘源表、血缘 JSON、SVG DOM、PDF 与 PNG，依次核查科学实体、空间布局（非空白与边界裁切）、双向数据编码、标注图例与中文字体、可编辑性与导出合规性（支持 `inkscape` / `rsvg-convert` / `cairosvg` / 浏览器 / `PyMuPDF` 级联重导出）。
- **动态契约封装（`scripts/build_result.py`）**：自动对齐 `/input/case.json` 的 `output_contract` 字段并诚实汇总不确定性与局限性，输出 `/app/output/result.json`。

**适用条件与边界**：依赖 Python 3.9+（`matplotlib`、`numpy`、`pandas`、`Pillow`、`openpyxl`、`PyMuPDF`）。本 Skill 不负责统计检验方法选择或编造缺失实验数据/显著性；缺失行、非正数对数轴点与缺字情况均显式披露于 `uncertainties`。

## 好效果

我们在完全离线的多面板合成数据集与改图基准（`scripts/self_test.py`，基于 `examples/example_expression.csv` 与 `examples/example_heatmap.csv`）上完成了端到端实测验证（正式测评案例分数由评测平台独立产生，此处不编造任何平台得分）：

1. **多面板建图与双向数据血缘 100% 一致**：生成含分组柱状图（叠加原始散点 + 显式 SD 误差定义 + 源引用显著性括号）与表达热图的双面板 *Nature* 双栏矢量图，SVG/PDF/300+ DPI PNG 全部文字可选，`audit_chart.py` 独立回读磁盘源表与 SVG `data-source-*` 属性验证数值零偏差、零边界裁切、6/6 检查点全通过。
2. **一键期刊换肤与中文汇报适配**：同份 `chart_spec.json` 一键切换 `cell_full` / `grant_cn` 预设并自动回退系统可用中文字体，所有数据血缘与统计标注零失真。
3. **非破坏性 SVG 改图高保真留存**：`edit_chart_svg.py` 在不改动数据柱体与坐标轴几何的前提下完成定点文本、配色与透明背景修改，记录输入/输出 SHA-256 及元素级变更日志，并由 `audit_chart.py --reexport` 重新导出验证后的高分辨率 PDF/PNG。
