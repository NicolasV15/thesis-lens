# thesis-lens

Read-only local dynamic aggregation and inspection workbench for multi-chapter LaTeX theses.

面向多章节 LaTeX 学位论文的本地纯只读动态聚合与核查工作台。

---

## Key Capabilities / 核心能力

- **Strict Read-Only Boundary / 严格只读边界**: Never writes files into the target LaTeX repository. All `pdftoppm` renders and metadata caches live under `~/.cache/thesis-lens/<hash>/`. HTTP server exposes only `GET`/`HEAD` endpoints (no compile or write triggers).
- **Overview & Health Dashboard / 总览与健康度看板**: Chapter character counts vs configurable `chapter_budgets`, figure/table/citation density, configurable `todo_macros` (`\pendingdata`, `\todo`) with file/line/context, and declarative read-only `external_checks`.
- **Figure Gallery & 2–4 Side-by-Side Compare / 全局图库与 2–4 图同步并排对比台**: Incremental `180 dpi` gallery thumbnails and `300 dpi` compare/detail renders via `pdftoppm`, `pdfinfo` physical dimensions (`pt`/`mm`) and aspect ratio, synchronized zoom & pan across 2–4 figures (`fit-width`, `fit-height`, `physical-scale`), bilingual `\bicaption`/`\caption`, in-text `\ref` contexts, `.py`/`.svg` source attribution, stale export detection, and orphan figure detection.
- **Table Explorer, 2-Table Compare & Numeric Search / 全局表格聚合、双表对照与全书数值检索**: Structured parser for `tabular`/`tabularx`/`booktabs`/`\multicolumn`/`\multirow` + `siunitx` + KaTeX math rendering, honest fallback badge + raw LaTeX toggle, 2-table side-by-side/stacked compare, and unified numeric/metric search across both table cells and prose sentences.
- **Text Analytics, Word Cloud & KWIC / 文本诊断、交互式词云与 KWIC**: Bilingual tokenization (`jieba` + auto-loaded `custom_dict_files` with deterministic no-`jieba` fallback), scope switcher (full text / abstract / chapter), clickable word cloud linked to per-chapter frequency bars and KWIC sentences, chapter TF-IDF terms, cross-chapter cosine similarity matrix, n-gram repetition detector, paragraph length distribution, and acronym lifecycle checks.
- **Citation Ecology & Git Evolution / 引文分析与 Git 演进**: BibTeX publication year histogram, chapter-vs-reference citation heatmap, uncited and undefined `\cite` diagnostics, plus read-only `git log` evolution curves tracking character scale, figures, and tables across commits.
- **Live SSE Reload / 实时增量刷新**: Watches target `.tex`, `.bib`, figure assets, and figure source directories, pushing SSE reload events (`GET /api/events`) to the browser automatically.

---

## Requirements / 环境要求

- Python `>= 3.9`
- Poppler utilities (`pdftoppm`, `pdfinfo`) for PDF figure inspection and rendering
- Node.js `>= 18` + `pnpm` (only needed when rebuilding the frontend SPA in `web/`)

---

## Quick Start / 快速开始

```bash
# 1. Create isolated Python virtual environment and install thesis-lens
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 2. Build the frontend SPA
pnpm --dir web install
pnpm --dir web build

# 3. Try on the bundled synthetic bilingual demo thesis
.venv/bin/thesis-lens serve --config examples/demo_thesis/thesis-lens.yaml
# Open http://127.0.0.1:18180
```

Zero-config mode on any standard LaTeX thesis directory:

```bash
.venv/bin/thesis-lens serve --root /path/to/your/latex/thesis --host 127.0.0.1 --port 18180
```

Headless CLI inspection:

```bash
.venv/bin/thesis-lens inspect --config examples/demo_thesis/thesis-lens.yaml --render-all --run-checks
```

---

## Configuration (`thesis-lens.yaml`) / 声明式配置

Place an optional `thesis-lens.yaml` next to (or pointing to) your thesis directory:

```yaml
project:
  name: "My Thesis Workspace"
  tex_root: "thesis"
  main_tex: "main.tex"
  figure_source_dirs:
    - "figure_sources"
  todo_macros: ["pendingdata", "todo", "TODO"]
  chapter_budgets:
    ch01_intro.tex: { min_chars: 8000, max_chars: 12000 }
  external_checks:
    - name: "Static Sanity Check"
      cmd: ["python3", "scripts/demo_check.py", "--json"]
```

---

## Development & Tests / 开发与测试

```bash
.venv/bin/pytest tests/
pnpm --dir web build
```

## License

MIT License — see [LICENSE](LICENSE).
