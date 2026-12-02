"""Tests for thesis-lens configuration, parser, table parser, assets, read-only invariant, and server."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, Tuple

import pytest

from thesis_lens.analytics import compute_analytics, compute_citation_analytics, query_kwic
from thesis_lens.checks import run_external_checks
from thesis_lens.config import load_config
from thesis_lens.git_history import compute_git_evolution
from thesis_lens.graph import compute_reference_graph
from thesis_lens.parser import parse_thesis, search_thesis_numbers_and_text
from thesis_lens.pdf_assets import AssetManager
from thesis_lens.server import ThesisLensServer
from thesis_lens.table_parser import normalize_latex_inline, parse_latex_table

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = REPO_ROOT / "examples" / "demo_thesis"
DEMO_CFG = DEMO_DIR / "thesis-lens.yaml"


def _snapshot_tree(root: Path) -> Dict[str, Tuple[int, int]]:
    state: Dict[str, Tuple[int, int]] = {}
    for p in sorted(root.rglob("*")):
        if "__pycache__" in p.parts:
            continue
        if p.is_file():
            st = p.stat()
            state[str(p.relative_to(root))] = (st.st_mtime_ns, st.st_size)
    return state


def test_config_loads_yaml_and_zero_config(tmp_path: Path) -> None:
    cfg = load_config(config_path=DEMO_CFG, cache_dir=tmp_path / "cache")
    assert cfg.name == "Demo Acoustic Metasurface Thesis"
    assert cfg.tex_root == (DEMO_DIR / "thesis").resolve()
    assert cfg.main_tex == "main.tex"
    assert "pendingdata" in cfg.todo_macros
    assert len(cfg.external_checks) == 1
    assert str(tmp_path / "cache") in str(cfg.cache_dir)

    # Zero-config pointing directly at thesis dir
    zcfg = load_config(root=DEMO_DIR / "thesis", cache_dir=tmp_path / "cache2")
    assert zcfg.main_tex == "main.tex"
    assert zcfg.tex_root == (DEMO_DIR / "thesis").resolve()
    assert zcfg.config_path is None


def test_parse_demo_thesis_counts_and_refs(tmp_path: Path) -> None:
    cfg = load_config(config_path=DEMO_CFG, cache_dir=tmp_path / "cache")
    am = AssetManager(cfg)
    snap = parse_thesis(cfg, am)

    s = snap["summary"]
    assert s["chapter_count"] == 3
    assert s["section_count"] == 6
    assert s["figure_count"] == 3
    assert s["figure_asset_count"] == 4
    assert s["multi_image_figure_count"] == 1
    assert s["orphan_figure_count"] == 1
    assert s["table_count"] == 3
    assert s["equation_count"] == 2
    assert s["bib_entry_count"] == 6
    assert s["cited_bib_count"] == 5
    assert s["uncited_bib_count"] == 1
    assert s["missing_cite_count"] == 0
    assert s["todo_count"] == 3

    # Verify multi-image figure and subcaptions
    multi_figs = [f for f in snap["figures"] if f["is_multi_image"]]
    assert len(multi_figs) == 1
    assert multi_figs[0]["asset_count"] == 2
    assert "(a)" in multi_figs[0]["assets"][0]["subcaption"]
    assert "(b)" in multi_figs[0]["assets"][1]["subcaption"]

    # Verify in-text \ref attachment and source attribution
    fig1 = snap["figures"][0]
    assert fig1["label"] == "fig:array_topology"
    assert fig1["ref_count"] >= 2
    assert fig1["has_source"] is True
    assert any(src["name"] == "array_topology.svg" for src in fig1["assets"][0]["sources"])
    assert fig1["assets"][0]["width_pt"] == 420.0
    assert fig1["assets"][0]["height_pt"] == 240.0

    # Verify orphan detection
    assert snap["orphan_figures"][0]["filename"] == "unused_draft_plot.pdf"


def test_table_parser_spans_siunitx_math_and_fallback() -> None:
    raw = r"""
    \begin{table}[htbp]
      \begin{tabular}{llcc}
        \toprule
        \multirow{2}{*}{Method} & \multicolumn{2}{c}{Band Metrics} & Gain \\
        \cmidrule(lr){2-3}
        & $f_0$ & $\eta$ (\%) & \SI{18.4}{\decibel} \\
        \midrule
        Baseline & \SI{2.0}{\kilo\hertz} & 84.2 & 13.5 \\
        Proposed & \SI{2.4}{\kilo\hertz} & 92.6 & 18.4 \\
        \bottomrule
      \end{tabular}
    \end{table}
    """
    parsed = parse_latex_table(raw)
    assert parsed["env"] == "tabular"
    assert len(parsed["header_rows"]) == 2
    assert len(parsed["body_rows"]) == 2
    assert parsed["has_complex_macros"] is False
    assert parsed["header_rows"][0][0]["rowspan"] == 2
    assert parsed["header_rows"][0][1]["colspan"] == 2
    assert "2.4 kHz" in parsed["body_rows"][1][1]["plain"]
    assert any(seg["type"] == "math" and seg["value"] == "f_0" for seg in parsed["header_rows"][1][0]["segments"])

    # Complex macro fallback must be honestly flagged
    complex_raw = r"""
    \begin{table}
      \begin{tabular}{lc}
        \toprule
        A & \customweirdmacro{X} \\
        \midrule
        1 & \rotatebox{90}{Vert} \\
        \bottomrule
      \end{tabular}
    \end{table}
    """
    complex_parsed = parse_latex_table(complex_raw)
    assert complex_parsed["has_complex_macros"] is True
    assert len(complex_parsed["fallback_reasons"]) >= 1


def test_global_numeric_and_prose_search(tmp_path: Path) -> None:
    cfg = load_config(config_path=DEMO_CFG, cache_dir=tmp_path / "cache")
    snap = parse_thesis(cfg, AssetManager(cfg))

    res = search_thesis_numbers_and_text(snap, "92.6")
    assert len(res["table_hits"]) >= 2
    assert len(res["prose_hits"]) >= 2
    assert res["total_hits"] == len(res["table_hits"]) + len(res["prose_hits"])

    tab_only = search_thesis_numbers_and_text(snap, "18.4", scope="tables")
    assert len(tab_only["table_hits"]) >= 3
    assert len(tab_only["prose_hits"]) == 0


def test_readonly_invariant_and_stale_detection(tmp_path: Path) -> None:
    # 1. Verify examples/demo_thesis is 100% untouched after full parse + render + checks
    before = _snapshot_tree(DEMO_DIR)
    cfg = load_config(config_path=DEMO_CFG, cache_dir=tmp_path / "ext_cache")
    am = AssetManager(cfg)
    snap = parse_thesis(cfg, am)
    for fig in snap["figures"]:
        for asset in fig["assets"]:
            out180, mime180 = am.render_asset(Path(asset["path"]), dpi=180)
            out300, mime300 = am.render_asset(Path(asset["path"]), dpi=300)
            assert mime180 == "image/png" and out180.stat().st_size > 0
            assert mime300 == "image/png" and out300.stat().st_size > 0
            assert str(tmp_path / "ext_cache") in str(out180)

    checks = run_external_checks(cfg)
    assert len(checks) == 1
    assert checks[0]["status"] == "pass"

    after = _snapshot_tree(DEMO_DIR)
    assert before == after

    # 2. Verify stale detection on an isolated copy
    copy_dir = tmp_path / "demo_copy"
    shutil.copytree(DEMO_DIR, copy_dir)
    svg_src = copy_dir / "figure_sources" / "array_topology.svg"
    pdf_out = copy_dir / "thesis" / "figures" / "array_topology.pdf"
    future_t = pdf_out.stat().st_mtime + 120
    os.utime(svg_src, (future_t, future_t))

    copy_cfg = load_config(config_path=copy_dir / "thesis-lens.yaml", cache_dir=tmp_path / "copy_cache")
    copy_snap = parse_thesis(copy_cfg, AssetManager(copy_cfg))
    fig1 = copy_snap["figures"][0]
    assert fig1["is_stale"] is True
    assert copy_snap["summary"]["stale_figure_count"] == 1


def test_server_endpoints_readonly_enforcement_and_sse(tmp_path: Path) -> None:
    copy_dir = tmp_path / "demo_srv"
    shutil.copytree(DEMO_DIR, copy_dir)
    cfg = load_config(config_path=copy_dir / "thesis-lens.yaml", cache_dir=tmp_path / "srv_cache")
    server = ThesisLensServer(cfg, host="127.0.0.1", port=0, watch=True, poll_interval=0.25)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{server.bound_port}"

    try:
        # GET endpoints
        with urllib.request.urlopen(f"{base}/api/health", timeout=5) as r:
            health = json.loads(r.read().decode("utf-8"))
            assert health["status"] == "ok" and health["read_only"] is True

        with urllib.request.urlopen(f"{base}/api/overview", timeout=5) as r:
            ov = json.loads(r.read().decode("utf-8"))
            assert ov["summary"]["figure_count"] == 3
            assert ov["summary"]["table_count"] == 3

        with urllib.request.urlopen(f"{base}/api/figures", timeout=5) as r:
            figs = json.loads(r.read().decode("utf-8"))
            asset_id = figs["figures"][0]["assets"][0]["asset_id"]

        with urllib.request.urlopen(f"{base}/api/figures/image?asset_id={asset_id}&dpi=180", timeout=10) as r:
            img_bytes = r.read()
            assert r.headers.get("Content-Type") == "image/png"
            assert img_bytes.startswith(b"\x89PNG\r\n\x1a\n")

        with urllib.request.urlopen(f"{base}/api/tables", timeout=5) as r:
            tabs = json.loads(r.read().decode("utf-8"))
            assert len(tabs["tables"]) == 3

        with urllib.request.urlopen(f"{base}/api/search?q=92.6", timeout=5) as r:
            sr = json.loads(r.read().decode("utf-8"))
            assert sr["total_hits"] >= 4

        with urllib.request.urlopen(f"{base}/api/checks", timeout=10) as r:
            chk = json.loads(r.read().decode("utf-8"))
            assert chk["checks"][0]["status"] == "pass"

        with urllib.request.urlopen(f"{base}/api/analytics?scope=all", timeout=10) as r:
            an = json.loads(r.read().decode("utf-8"))
            assert len(an["word_cloud"]["zh_terms"]) > 0
            assert len(an["chapter_tfidf"]) == 3
            assert len(an["similarity_matrix"]["matrix"]) == 3

        with urllib.request.urlopen(f"{base}/api/kwic?word=FEM&scope=all", timeout=5) as r:
            kw = json.loads(r.read().decode("utf-8"))
            assert kw["total_occurrences"] >= 2

        with urllib.request.urlopen(f"{base}/api/citations", timeout=5) as r:
            cits = json.loads(r.read().decode("utf-8"))
            assert cits["summary"]["entry_count"] == 6
            assert cits["summary"]["uncited_count"] == 1

        with urllib.request.urlopen(f"{base}/api/evolution", timeout=5) as r:
            evo = json.loads(r.read().decode("utf-8"))
            assert evo["available"] is False

        with urllib.request.urlopen(f"{base}/api/graph", timeout=5) as r:
            gr = json.loads(r.read().decode("utf-8"))
            assert gr["summary"]["total_labels"] >= 10
            assert gr["summary"]["cross_chapter_refs"] >= 1
            assert gr["summary"]["dangling_ref_count"] == 0

        # Strictly read-only: POST/PUT/DELETE must return 405 on all endpoints
        for endpoint in ("/api/overview", "/api/graph"):
            for method in ("POST", "PUT", "DELETE"):
                req = urllib.request.Request(f"{base}{endpoint}", method=method, data=b"{}")
                with pytest.raises(urllib.error.HTTPError) as exc_info:
                    urllib.request.urlopen(req, timeout=5)
                assert exc_info.value.code == 405

        # SSE stream: receives ready then reload after file edit
        received_events = []

        def _sse_reader() -> None:
            with urllib.request.urlopen(f"{base}/api/events", timeout=8) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if line.startswith("event:"):
                        ev = line.split(":", 1)[1].strip()
                        received_events.append(ev)
                        if ev == "reload":
                            break

        reader = threading.Thread(target=_sse_reader, daemon=True)
        reader.start()

        # Wait briefly for ready event, then edit a .tex file in the tmp copy
        deadline = time.time() + 3.0
        while "ready" not in received_events and time.time() < deadline:
            time.sleep(0.05)
        assert "ready" in received_events

        ch1 = copy_dir / "thesis" / "contents" / "ch01_intro.tex"
        ch1.write_text(ch1.read_text(encoding="utf-8") + "\n% sse test edit\n", encoding="utf-8")

        reader.join(timeout=4.0)
        assert "reload" in received_events
    finally:
        server.close()
        t.join(timeout=3.0)


def test_phase1_inline_math_search_and_escape_fixes(tmp_path: Path) -> None:
    # Verify \upmu, \rightarrow, \texorpdfstring, \textcircled, and \, spacing normalization
    sample = r"\texorpdfstring{双腔}{Dual} \textcircled{1} \quad (0.29\,V) $0.29\,\mathrm{V}\rightarrow 3.3\,\mathrm{V}$ $12.5\,\upmu\mathrm{W}$ $35.15\,\%$"
    segs, plain, notes = normalize_latex_inline(sample)
    assert notes == []
    assert "双腔" in plain and "Dual" not in plain
    assert "①" in plain
    assert "(0.29 V)" in plain
    assert "→" in plain and "ightarrow" not in plain
    assert "12.5 μW" in plain
    assert "35.15%" in plain
    # Math segment normalizes \upmu -> \mu for KaTeX
    math_vals = [s["value"] for s in segs if s["type"] == "math"]
    assert any(r"\mu" in mv and r"\upmu" not in mv for mv in math_vals)

    # Search for 35.15% must match both 35.15\,\% (ch01) and 35.15\% (ch02)
    cfg = load_config(config_path=DEMO_CFG, cache_dir=tmp_path / "cache")
    snap = parse_thesis(cfg, AssetManager(cfg))
    sr = search_thesis_numbers_and_text(snap, "35.15%")
    assert len(sr["prose_hits"]) >= 2
    assert all("ightarrow" not in s["text"] for s in snap["prose_sentences"])


def test_phase2_analytics_jieba_and_fallback_and_citations(tmp_path: Path) -> None:
    cfg = load_config(config_path=DEMO_CFG, cache_dir=tmp_path / "cache")
    snap = parse_thesis(cfg, AssetManager(cfg))

    an_jieba = compute_analytics(snap, cfg, scope="all", use_jieba=True)
    an_fallback = compute_analytics(snap, cfg, scope="all", use_jieba=False)

    assert an_jieba["word_cloud"]["tokenizer"] == "jieba"
    assert an_fallback["word_cloud"]["tokenizer"] == "fallback"
    assert len(an_jieba["word_cloud"]["zh_terms"]) > 0
    assert len(an_fallback["word_cloud"]["zh_terms"]) > 0
    assert an_jieba["word_cloud"]["custom_dict_size"] >= 3

    # Scope switching (abstract vs ch01)
    an_abs = compute_analytics(snap, cfg, scope="abstract", use_jieba=True)
    assert an_abs["word_cloud"]["scope"] == "abstract"
    assert len(an_abs["word_cloud"]["combined"]) > 0

    # TF-IDF & similarity matrix
    assert len(an_jieba["chapter_tfidf"]) == 3
    sim = an_jieba["similarity_matrix"]["matrix"]
    assert len(sim) == 3 and sim[0][0] == 1.0 and sim[1][1] == 1.0

    # Acronym lifecycle detects repeated expansion of FEM and unused AMR
    acr_by_name = {a["acronym"]: a for a in an_jieba["acronyms"]}
    assert "FEM" in acr_by_name
    assert acr_by_name["FEM"]["status"] == "repeated_expansion"
    assert acr_by_name["AMR"]["status"] == "unused"

    # KWIC query
    kw = query_kwic(snap, "FEM", scope="all")
    assert kw["total_occurrences"] >= 2
    assert len(kw["hits"]) >= 2

    # Citation analytics
    cits = compute_citation_analytics(snap)
    assert cits["summary"]["entry_count"] == 6
    assert cits["summary"]["cited_count"] == 5
    assert cits["summary"]["uncited_count"] == 1
    assert cits["uncited_entries"][0]["key"] == "unused2019archive"
    assert len(cits["year_histogram"]) >= 5


def test_phase2_git_evolution_on_temp_repo(tmp_path: Path) -> None:
    # 1. Non-git dir returns available=False gracefully
    nongit = tmp_path / "plain_thesis"
    shutil.copytree(DEMO_DIR, nongit)
    cfg_plain = load_config(config_path=nongit / "thesis-lens.yaml", cache_dir=tmp_path / "c1")
    evo_plain = compute_git_evolution(cfg_plain)
    assert evo_plain["available"] is False

    # 2. Initialized multi-commit repo returns accurate evolution timeline
    repo_dir = nongit / "thesis"
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", "initial draft"], check=True, capture_output=True, env=env)

    ch3 = repo_dir / "contents" / "ch03_experiments.tex"
    ch3.write_text(
        ch3.read_text(encoding="utf-8") + "\n新增一组宽带验证段落用于测试演化曲线增长。\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", "expand ch03"], check=True, capture_output=True, env=env)

    snap = parse_thesis(cfg_plain, AssetManager(cfg_plain))
    evo = compute_git_evolution(cfg_plain, current_summary=snap["summary"])
    assert evo["available"] is True
    assert evo["commit_count"] == 2
    assert evo["commits"][-1]["figure_count"] == 3
    assert evo["commits"][-1]["table_count"] == 3
    assert evo["commits"][-1]["estimated_chars"] == snap["summary"]["total_chars"]


def test_phase3_graph_orphans_dangling_and_tokenizer_cleanup(tmp_path: Path) -> None:
    copy_dir = tmp_path / "demo_graph"
    shutil.copytree(DEMO_DIR, copy_dir)

    # Inject an enumerate environment, an orphan equation label, and a dangling \ref
    ch3 = copy_dir / "thesis" / "contents" / "ch03_experiments.tex"
    ch3.write_text(
        ch3.read_text(encoding="utf-8")
        + "\n\\begin{enumerate}\n"
        + "\\item 参见第~\\ref{chap:intro} 章与不存在的~\\ref{fig:missing_target}。\n"
        + "\\end{enumerate}\n"
        + "\\begin{equation}\\label{eq:orphan_demo}\nE = mc^2\n\\end{equation}\n",
        encoding="utf-8",
    )

    cfg = load_config(config_path=copy_dir / "thesis-lens.yaml", cache_dir=tmp_path / "g_cache")
    snap = parse_thesis(cfg, AssetManager(cfg))
    gr = compute_reference_graph(snap)

    assert gr["summary"]["total_labels"] >= 14
    assert gr["summary"]["cross_chapter_refs"] >= 3
    assert gr["summary"]["dangling_ref_count"] == 1
    assert gr["dangling_refs"][0]["label"] == "fig:missing_target"

    orphan_keys = {o["label"] for o in gr["orphan_labels"]}
    assert "eq:orphan_demo" in orphan_keys
    # fig:array_topology is referenced in both ch01 and ch02 -> not orphan & has cross-chapter ref
    fig_node = next(n for n in gr["nodes"] if n["label"] == "fig:array_topology")
    assert fig_node["is_orphan"] is False
    assert fig_node["cross_incoming_count"] >= 1

    # Verify LaTeX env/label/cite noise does not pollute word cloud or TF-IDF
    an = compute_analytics(snap, cfg, scope="all", use_jieba=True)
    polluted = {"chap", "sec", "subsec", "enumerate", "itemize", "tabular", "figure", "table", "equation", "chen2022metasurface"}
    wc_words = {t["word"].lower() for t in an["word_cloud"]["combined"]}
    tfidf_words = {t["word"].lower() for ch in an["chapter_tfidf"] for t in ch["top_terms"]}
    assert polluted.isdisjoint(wc_words)
    assert polluted.isdisjoint(tfidf_words)


