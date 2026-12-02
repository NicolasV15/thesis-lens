---
name: thesis-lens
description: Connect to a running thesis-lens workbench via MCP (Streamable HTTP POST /mcp or stdio `thesis-lens mcp`) to inspect multi-chapter LaTeX theses, curate external overlay metadata (document roles, semantic figure tags, compare presets, stopwords), perform multimodal/text thesis review into the persistent review ledger, and drive the paired browser UI via live SSE navigation.
---

# thesis-lens Agent Skill

Use this skill when working with a LaTeX thesis hosted by `thesis-lens` through its MCP server (`POST /mcp` or `thesis-lens mcp`).

## Strict Read-Only Boundary

- **NEVER edit target `.tex`, `.bib`, or figure files** inside the thesis repository from this workflow, and **NEVER modify `thesis-lens` source code** to customize one thesis.
- All workspace customization and review findings belong strictly in the external declarative overlay (`overlay.json` under `~/.cache/thesis-lens/<hash>/` or configured `overlay_file`), modified solely through:
  - `thesis_update_curation`
  - `thesis_upsert_reviews`
  - `thesis_update_review_status`

## Workflow 1: Curate Workspace (Organize Workbench Display)

When organizing a newly mounted thesis workbench:

1. Call `thesis_get_overview`, `thesis_list_figures`, and `thesis_get_diagnostics`.
2. Inspect document list, noisy word-cloud terms, figure captions, and pending-slot macros.
3. Call `thesis_update_curation` with a validated `patch`:
   - `file_roles`: classify non-body documents (`frontmatter`, `backmatter`, `hidden`) so the Overview budget table stays focused on body chapters.
   - `display_titles`: provide concise display titles where filenames or parsed headings are noisy.
   - `extra_stopwords` & `term_aliases`: strip template/domain filler words from word clouds and unify aliases.
   - `figure_tags`: assign concise semantic tags (e.g. `"Architecture"`, `"Measurement"`, `"Simulation"`, `"Layout"`) to figures.
   - `compare_presets`: group 2–4 comparable figures (same plot family, cross-chapter measurements, or baseline vs proposed) for one-click side-by-side typography and color-palette checks.
   - `todo_overrides`: attach readable short titles and priorities (`P0`–`P3`) to pending data slots.

## Workflow 2: Multimodal & Text Review Pass

When reviewing thesis quality (visual consistency, numerical consistency, prose clarity, structure, or blind-review hygiene):

1. **Check screen context first**: call `thesis_get_ui_context` if the author asks about "what I am looking at right now".
2. **Visual figure review**: call `thesis_inspect_figure(figure=..., dpi=180, include_image=true)` (use `dpi=300` for dense plots) to inspect rendered PNGs directly for font size consistency, axis labels, legend overlap, and color contrast alongside all in-text `\ref` contexts.
3. **Numerical & cross-chapter consistency**: call `thesis_list_tables`, `thesis_search`, and `thesis_get_chapter` (paginated with `offset`/`limit`) to verify numbers quoted in prose match table cells and figure captions.
4. **Record verifiable findings**: call `thesis_upsert_reviews` with concrete `target_type`, `target_id`, `category` (`visual`|`consistency`|`prose`|`structure`|`blind_review`), `severity` (`error`|`warn`|`suggestion`), actionable `summary`/`detail`, and an exact `evidence_quote` from the thesis.
5. **Show the author live**: when two or more figures should be compared visually or a specific discrepancy should be inspected, call `thesis_navigate` (e.g. `view="figures"`, `compare_figures=[...]`, or `open_reviews=true`) so the paired browser jumps directly to the evidence.
6. **Close resolved items**: after the author fixes an issue in LaTeX and the workbench reloads, re-verify via read tools and update status with `thesis_update_review_status(id=..., status="resolved")`.

## Tool Quick Reference

| Category | Tools |
|---|---|
| **Read Facts** | `thesis_get_overview`, `thesis_get_chapter`, `thesis_list_figures`, `thesis_inspect_figure`, `thesis_list_tables`, `thesis_search`, `thesis_get_diagnostics` |
| **Write External Overlay** | `thesis_update_curation`, `thesis_upsert_reviews`, `thesis_update_review_status` |
| **Paired Browser UI** | `thesis_navigate`, `thesis_get_ui_context` |
