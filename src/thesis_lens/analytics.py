"""Phase 2 text analytics: word cloud, KWIC, TF-IDF, similarity, n-grams, paragraphs, acronyms, and BibTeX."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .config import ThesisConfig
from .overlay import infer_file_role

ZH_STOPWORDS: Set[str] = {
    "的", "了", "在", "是", "和", "与", "为", "对", "中", "由", "将", "可", "及", "其",
    "等", "或", "以", "上", "下", "并", "而", "但", "则", "被", "从", "至", "于", "把",
    "该", "这", "那", "此", "各", "每", "所", "当", "若", "如", "且", "也", "都", "仍",
    "进行", "通过", "基于", "本文", "采用", "实现", "具有", "可以", "能够", "需要",
    "同时", "其中", "如图", "如表", "所示", "可见", "给出", "列出", "汇总", "对比",
    "不同", "相关", "主要", "作为", "对于", "由于", "因此", "从而", "进而", "此外",
    "方面", "过程", "结果", "方法", "问题", "研究", "分析", "设计", "系统", "结构",
    "一种", "两种", "三个", "四个", "之间", "以内", "以上", "以下", "条件", "情况下",
    "本章", "本节", "上述", "传统", "已有", "典型", "有效", "进一步", "分别", "对应",
}

EN_STOPWORDS: Set[str] = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have",
    "has", "had", "not", "but", "can", "may", "will", "into", "over", "under", "such",
    "than", "then", "also", "only", "more", "most", "both", "each", "between", "within",
    "using", "used", "based", "shown", "table", "figure", "fig", "tab", "eq", "ref",
    "section", "chapter", "results", "result", "method", "methods", "proposed", "paper",
    "thesis", "work", "study", "analysis", "system", "model", "data", "value", "values",
    "when", "where", "which", "while", "their", "these", "those", "been", "being", "its",
    "our", "we", "et", "al", "vs", "via", "per", "all", "two", "three", "one", "new",
    "high", "low", "large", "small", "well", "non", "pre", "post", "sub", "multi",
    # LaTeX label prefixes and environment/layout tokens
    "chap", "sec", "subsec", "subsubsection", "enumerate", "itemize", "description",
    "tabular", "tabularx", "longtable", "equation", "align", "gather", "minipage",
    "centering", "textwidth", "linewidth", "htbp", "toprule", "midrule", "bottomrule",
    "multicolumn", "multirow", "bicaption", "caption", "includegraphics", "label",
    "eqref", "autoref", "pageref", "cite", "citep", "citet", "item", "noindent",
    "vspace", "hspace", "textbf", "textit", "mathrm", "mathbf", "subfloat", "subfigure",
}

LATEX_ARTIFACT_RE = re.compile(
    r"\\(?:label|ref|eqref|autoref|cref|Cref|pageref|begin|end|[a-zA-Z]*cite[a-zA-Z]*)\*?(?:\[[^\]]*\]){0,2}\s*\{[^}]*\}"
    r"|#[A-Za-z0-9_:.-]+"
    r"|\[[A-Za-z0-9_,:.-]+\]"
    r"|\((?:eq|fig|tab|sec|chap|subsec):[A-Za-z0-9_.-]+\)",
    re.IGNORECASE,
)
INTERNAL_KEY_TOKEN_RE = re.compile(r"^(?:ch\d+|chap\d*|sec\d*|fig\d*|tab\d*|eq\d*)(?:[-_][A-Za-z0-9_-]+)?$", re.IGNORECASE)

ACRONYM_IGNORE: Set[str] = {
    "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
    "ZH", "EN", "CN", "US", "UK", "EU", "ID", "NO", "OR", "IN", "ON", "AT", "TO", "OF",
    "BY", "AS", "IS", "IT", "BE", "DO", "IF", "UP", "VS", "OK", "NA", "TB", "GB", "MB",
    "KB", "HZ", "DB", "MV", "UV", "NW", "UW", "MW", "KW", "NS", "PS", "MS", "NM", "UM",
    "MM", "CM", "KM", "PF", "FF", "MA", "UA", "PH", "RH", "AC", "DC",
}

CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
EN_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_-]{1,28}\b")
ACRONYM_SHAPE_RE = re.compile(r"^[A-Z][A-Z0-9-]{1,10}$")
INLINE_EN_EXPANSION_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9/-]*(?:\s+[A-Za-z][A-Za-z0-9/-]*){1,7})\s*[（(]([A-Z][A-Z0-9-]{1,10})[)）]"
)
INLINE_ZH_EXPANSION_RE = re.compile(
    r"([\u4e00-\u9fff]{2,18})\s*[（(]([A-Z][A-Z0-9-]{1,10})[)）]"
)
CJK_NGRAM_SKIP_RE = re.compile(r"(?:如图|如表|所示|可见|本章|本节|本文|可以看出|综上所述)")


def _parse_nomenclature_tex(path: Path) -> Tuple[Set[str], Dict[str, Dict[str, str]]]:
    terms: Set[str] = set()
    acronyms: Dict[str, Dict[str, str]] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return terms, acronyms

    for line in text.splitlines():
        clean = re.sub(r"(?<!\\)%.*", "", line).strip()
        if "&" in clean:
            parts = [p.strip() for p in clean.split("&")]
            if len(parts) >= 2:
                left = re.sub(r"\\[A-Za-z]+\*?\{([^}]*)\}", r"\1", parts[0])
                left = re.sub(r"[$\\{}]", "", left).strip()
                right_raw = " ".join(parts[1:])
                right = re.sub(r"\\\\.*$", "", right_raw)
                right = re.sub(r"\\[A-Za-z]+\*?\{([^}]*)\}", r"\1", right)
                right = re.sub(r"[$\\{}]", "", right).strip()
                if ACRONYM_SHAPE_RE.match(left) and left not in ACRONYM_IGNORE:
                    acronyms[left] = {
                        "acronym": left,
                        "definition": right[:160],
                        "source_file": path.name,
                    }
                    terms.add(left)
                for m in CJK_RUN_RE.finditer(right):
                    if 2 <= len(m.group(0)) <= 10:
                        terms.add(m.group(0))
        m_item = re.match(r"\\item\s*\[([^\]]+)\]\s*(.+)$", clean)
        if m_item:
            left = re.sub(r"[$\\{}]", "", m_item.group(1)).strip()
            right = re.sub(r"[$\\{}]", "", m_item.group(2)).strip()
            if ACRONYM_SHAPE_RE.match(left) and left not in ACRONYM_IGNORE:
                acronyms[left] = {
                    "acronym": left,
                    "definition": right[:160],
                    "source_file": path.name,
                }
                terms.add(left)
            for m in CJK_RUN_RE.finditer(right):
                if 2 <= len(m.group(0)) <= 10:
                    terms.add(m.group(0))
    return terms, acronyms


def _parse_terminology_text(path: Path) -> Tuple[Set[str], Dict[str, Dict[str, str]]]:
    terms: Set[str] = set()
    acronyms: Dict[str, Dict[str, str]] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return terms, acronyms

    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or set(s) <= {"|", "-", ":", " "}:
            continue
        if s.startswith("|") and s.count("|") >= 3:
            cols = [c.strip().strip("*`") for c in s.strip("|").split("|")]
            if len(cols) >= 2:
                c0, c1 = cols[0], cols[1]
                if ACRONYM_SHAPE_RE.match(c0) and c0 not in ACRONYM_IGNORE:
                    acronyms[c0] = {"acronym": c0, "definition": c1[:160], "source_file": path.name}
                    terms.add(c0)
                for col in cols[:3]:
                    for m in CJK_RUN_RE.finditer(col):
                        if 2 <= len(m.group(0)) <= 10:
                            terms.add(m.group(0))
        else:
            for m in CJK_RUN_RE.finditer(s):
                if 2 <= len(m.group(0)) <= 10:
                    terms.add(m.group(0))
            for m in INLINE_EN_EXPANSION_RE.finditer(s):
                acr = m.group(2)
                if acr not in ACRONYM_IGNORE:
                    acronyms.setdefault(
                        acr, {"acronym": acr, "definition": m.group(1).strip(), "source_file": path.name}
                    )
                    terms.add(acr)
    return terms, acronyms


def load_custom_dictionary(config: ThesisConfig) -> Tuple[Set[str], Dict[str, Dict[str, str]]]:
    """Load domain terms and nomenclature acronyms from configured and auto-detected files."""
    files: List[Path] = list(config.custom_dict_files)
    # Auto-detect standard nomenclature.tex under tex_root if not already listed
    for cand in (
        config.tex_root / "contents" / "nomenclature.tex",
        config.tex_root / "nomenclature.tex",
    ):
        if cand.is_file() and cand.resolve() not in {p.resolve() for p in files}:
            files.append(cand.resolve())

    all_terms: Set[str] = set()
    all_acronyms: Dict[str, Dict[str, str]] = {}
    for p in files:
        if not p.is_file():
            continue
        if p.suffix.lower() == ".tex":
            t, a = _parse_nomenclature_tex(p)
        else:
            t, a = _parse_terminology_text(p)
        all_terms.update(t)
        for k, v in a.items():
            all_acronyms.setdefault(k, v)
    return all_terms, all_acronyms


class _Tokenizer:
    """Bilingual tokenizer using isolated jieba instance when available, with deterministic fallback."""

    def __init__(
        self,
        custom_terms: Set[str],
        use_jieba: bool = True,
        extra_stopwords: Optional[Set[str]] = None,
        term_aliases: Optional[Dict[str, str]] = None,
    ):
        self.custom_terms = custom_terms
        self.extra_stopwords = extra_stopwords or set()
        self.extra_stopwords_lower = {w.lower() for w in self.extra_stopwords}
        self.term_aliases = term_aliases or {}
        self.term_aliases_lower = {k.lower(): v for k, v in self.term_aliases.items()}
        self.cjk_dict = sorted(
            [t for t in custom_terms if CJK_RUN_RE.fullmatch(t) and len(t) >= 2],
            key=len,
            reverse=True,
        )
        self.cjk_dict_set = set(self.cjk_dict)
        self.max_dict_len = max((len(t) for t in self.cjk_dict), default=0)
        self._jieba_tok = None
        self.mode = "fallback"

        if use_jieba:
            try:
                import jieba  # type: ignore

                tok = jieba.Tokenizer()
                for term in self.cjk_dict:
                    tok.add_word(term, freq=10000)
                self._jieba_tok = tok
                self.mode = "jieba"
            except Exception:
                self._jieba_tok = None
                self.mode = "fallback"

    def _canonical_zh(self, w: str) -> Optional[str]:
        mapped = self.term_aliases.get(w, w)
        if mapped in ZH_STOPWORDS or mapped in self.extra_stopwords or w in self.extra_stopwords:
            return None
        return mapped

    def tokenize_zh(self, text: str) -> List[str]:
        tokens: List[str] = []
        if self._jieba_tok is not None:
            for w in self._jieba_tok.lcut(text):
                w = w.strip()
                if len(w) >= 2 and CJK_RUN_RE.fullmatch(w):
                    canon = self._canonical_zh(w)
                    if canon:
                        tokens.append(canon)
            return tokens

        # Deterministic no-jieba fallback: greedy custom-dict match + CJK bigrams
        for run_m in CJK_RUN_RE.finditer(text):
            run = run_m.group(0)
            i = 0
            n = len(run)
            while i < n:
                matched = None
                if self.max_dict_len >= 2:
                    for length in range(min(self.max_dict_len, n - i), 1, -1):
                        cand = run[i : i + length]
                        if cand in self.cjk_dict_set:
                            matched = cand
                            break
                if matched:
                    canon = self._canonical_zh(matched)
                    if canon:
                        tokens.append(canon)
                    i += len(matched)
                else:
                    if i + 2 <= n:
                        bg = run[i : i + 2]
                        canon = self._canonical_zh(bg)
                        if canon:
                            tokens.append(canon)
                    i += 1
        return tokens

    def tokenize_en(self, text: str) -> List[Tuple[str, bool]]:
        cleaned = LATEX_ARTIFACT_RE.sub(" ", text)
        out: List[Tuple[str, bool]] = []
        for m in EN_TOKEN_RE.finditer(cleaned):
            raw = m.group(0).strip("-_")
            if len(raw) < 2 or INTERNAL_KEY_TOKEN_RE.match(raw):
                continue
            low = raw.lower()
            if raw in self.extra_stopwords or low in self.extra_stopwords_lower:
                continue
            if ACRONYM_SHAPE_RE.match(raw):
                if raw not in ACRONYM_IGNORE and low not in EN_STOPWORDS:
                    canon = self.term_aliases.get(raw, self.term_aliases_lower.get(low, raw))
                    if canon.lower() not in self.extra_stopwords_lower:
                        out.append((canon, ACRONYM_SHAPE_RE.match(canon) is not None))
                continue
            if low in EN_STOPWORDS or len(low) < 3 or low.isdigit():
                continue
            canon = self.term_aliases_lower.get(low, low)
            if canon.lower() not in self.extra_stopwords_lower:
                out.append((canon, ACRONYM_SHAPE_RE.match(canon) is not None))
        return out


def _available_scopes(snapshot: Dict[str, Any]) -> List[Dict[str, str]]:
    scopes: List[Dict[str, str]] = [{"id": "all", "label": "全书正文"}]
    has_abstract = any(
        c["zone"] == "frontmatter" and "abstract" in c["file"].lower()
        for c in snapshot.get("chapters", [])
    )
    if has_abstract:
        scopes.append({"id": "abstract", "label": "摘要"})
    for ch in snapshot.get("chapters", []):
        if ch.get("is_numbered"):
            scopes.append(
                {
                    "id": ch["id"],
                    "label": f"第{ch['number']}章 {ch['title']}",
                }
            )
    return scopes


def _sentences_for_scope(
    snapshot: Dict[str, Any],
    scope: str,
    curation: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    sents = snapshot.get("prose_sentences", [])
    if curation:
        hidden_files = {
            c["file"]
            for c in snapshot.get("chapters", [])
            if infer_file_role(c["file"], c["zone"], c["is_numbered"], curation) == "hidden"
        }
        if hidden_files:
            sents = [s for s in sents if s.get("file") not in hidden_files]
    if scope == "all":
        main = [s for s in sents if s.get("zone") == "mainmatter"]
        return main if main else list(sents)
    if scope == "abstract":
        return [
            s
            for s in sents
            if s.get("zone") == "frontmatter" and "abstract" in str(s.get("file", "")).lower()
        ]
    return [s for s in sents if s.get("chapter_id") == scope]


def compute_word_cloud(
    snapshot: Dict[str, Any],
    tokenizer: _Tokenizer,
    scope: str = "all",
    top_zh: int = 80,
    top_en: int = 60,
    curation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    sents = _sentences_for_scope(snapshot, scope, curation=curation)
    zh_counter: Counter[str] = Counter()
    en_counter: Counter[str] = Counter()
    en_is_acronym: Dict[str, bool] = {}
    word_chapters: Dict[str, Set[str]] = defaultdict(set)

    for s in sents:
        ch_id = str(s.get("chapter_id", ""))
        txt = s["text"]
        for tok in tokenizer.tokenize_zh(txt):
            zh_counter[tok] += 1
            word_chapters[tok].add(ch_id)
        for tok, is_acr in tokenizer.tokenize_en(txt):
            en_counter[tok] += 1
            if is_acr:
                en_is_acronym[tok] = True
            word_chapters[tok].add(ch_id)

    def _pack(counter: Counter[str], limit: int, lang: str) -> List[Dict[str, Any]]:
        most = counter.most_common(limit)
        if not most:
            return []
        max_c = most[0][1]
        min_c = most[-1][1]
        span = max(1, max_c - min_c)
        return [
            {
                "word": w,
                "count": c,
                "weight": round(0.25 + 0.75 * ((c - min_c) / span), 3),
                "lang": lang,
                "is_acronym": bool(en_is_acronym.get(w, False)) if lang == "en" else False,
                "chapter_count": len(word_chapters[w]),
            }
            for w, c in most
        ]

    zh_terms = _pack(zh_counter, top_zh, "zh")
    en_terms = _pack(en_counter, top_en, "en")
    combined_raw = sorted(zh_terms + en_terms, key=lambda x: (-x["count"], x["word"]))[:100]
    if combined_raw:
        c_max = combined_raw[0]["count"]
        c_min = combined_raw[-1]["count"]
        c_span = max(1, c_max - c_min)
        combined = [
            {**item, "weight": round(0.25 + 0.75 * ((item["count"] - c_min) / c_span), 3)}
            for item in combined_raw
        ]
    else:
        combined = []

    return {
        "scope": scope,
        "tokenizer": tokenizer.mode,
        "custom_dict_size": len(tokenizer.custom_terms),
        "available_scopes": _available_scopes(snapshot),
        "zh_terms": zh_terms,
        "en_terms": en_terms,
        "combined": combined,
    }


def query_kwic(
    snapshot: Dict[str, Any],
    word: str,
    scope: str = "all",
    limit: int = 80,
) -> Dict[str, Any]:
    """Return per-chapter counts and KWIC in-context sentences for a selected term."""
    q = word.strip()
    if not q:
        return {
            "word": "",
            "scope": scope,
            "total_occurrences": 0,
            "chapter_counts": [],
            "hits": [],
        }

    is_ascii = all(ord(ch) < 128 for ch in q)
    if is_ascii:
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(q) + r"(?![A-Za-z0-9_])", re.IGNORECASE)
    else:
        pat = re.compile(re.escape(q), re.IGNORECASE)

    # Always compute per-chapter frequency distribution across numbered chapters
    ch_meta = {
        c["id"]: {"chapter_id": c["id"], "chapter_num": c["number"], "chapter_title": c["title"], "count": 0}
        for c in snapshot.get("chapters", [])
        if c.get("is_numbered")
    }
    for s in snapshot.get("prose_sentences", []):
        cid = s.get("chapter_id")
        if cid in ch_meta:
            cnt = len(pat.findall(s["text"]))
            if cnt:
                ch_meta[cid]["count"] += cnt

    scoped_sents = _sentences_for_scope(snapshot, scope)
    hits: List[Dict[str, Any]] = []
    total_occ = 0
    for s in scoped_sents:
        cnt = len(pat.findall(s["text"]))
        if cnt > 0:
            total_occ += cnt
            if len(hits) < limit:
                hits.append(
                    {
                        "file": s["file"],
                        "line": s["line"],
                        "chapter_id": s["chapter_id"],
                        "chapter_num": s["chapter_num"],
                        "chapter_title": s["chapter_title"],
                        "text": s["text"],
                        "match_count": cnt,
                    }
                )

    return {
        "word": q,
        "scope": scope,
        "total_occurrences": total_occ,
        "chapter_counts": list(ch_meta.values()),
        "hits": hits,
    }


def _compute_tfidf_and_similarity(
    snapshot: Dict[str, Any],
    tokenizer: _Tokenizer,
    top_k: int = 12,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    numbered = [c for c in snapshot.get("chapters", []) if c.get("is_numbered")]
    target_chapters = numbered if numbered else list(snapshot.get("chapters", []))
    sents_by_ch: Dict[str, List[str]] = defaultdict(list)
    for s in snapshot.get("prose_sentences", []):
        sents_by_ch[s["chapter_id"]].append(s["text"])

    doc_counters: List[Tuple[Dict[str, Any], Counter[str], Dict[str, str]]] = []
    df: Counter[str] = Counter()
    for ch in target_chapters:
        c_counter: Counter[str] = Counter()
        lang_map: Dict[str, str] = {}
        for txt in sents_by_ch.get(ch["id"], []):
            for w in tokenizer.tokenize_zh(txt):
                c_counter[w] += 1
                lang_map[w] = "zh"
            for w, _ in tokenizer.tokenize_en(txt):
                c_counter[w] += 1
                lang_map[w] = "en"
        if c_counter:
            for term in c_counter:
                df[term] += 1
            doc_counters.append((ch, c_counter, lang_map))

    n_docs = len(doc_counters)
    if n_docs == 0:
        return [], {"chapters": [], "matrix": []}

    vectors: List[Dict[str, float]] = []
    chapter_tfidf: List[Dict[str, Any]] = []

    for ch, counter, lang_map in doc_counters:
        total_tok = max(1, sum(counter.values()))
        vec: Dict[str, float] = {}
        for term, cnt in counter.items():
            tf = cnt / total_tok
            idf = math.log((n_docs + 1.0) / (df[term] + 1.0)) + 1.0
            vec[term] = tf * idf
        vectors.append(vec)
        ranked = sorted(vec.items(), key=lambda kv: (-kv[1], -counter[kv[0]], kv[0]))[:top_k]
        chapter_tfidf.append(
            {
                "chapter_id": ch["id"],
                "chapter_num": ch["number"],
                "chapter_title": ch["title"],
                "top_terms": [
                    {
                        "word": w,
                        "score": round(score * 100.0, 2),
                        "count": counter[w],
                        "lang": lang_map.get(w, "zh"),
                    }
                    for w, score in ranked
                ],
            }
        )

    # Cosine similarity matrix
    norms = [math.sqrt(sum(v * v for v in vec.values())) or 1.0 for vec in vectors]
    matrix: List[List[float]] = []
    for i in range(n_docs):
        row: List[float] = []
        vi = vectors[i]
        for j in range(n_docs):
            if i == j:
                row.append(1.0)
                continue
            vj = vectors[j]
            dot = sum(val * vj.get(k, 0.0) for k, val in vi.items())
            row.append(round(dot / (norms[i] * norms[j]), 3))
        matrix.append(row)

    sim_meta = {
        "chapters": [
            {"id": ch["id"], "number": ch["number"], "title": ch["title"]}
            for ch, _, _ in doc_counters
        ],
        "matrix": matrix,
    }
    return chapter_tfidf, sim_meta


def _compute_ngram_repetitions(snapshot: Dict[str, Any], min_count: int = 4, limit: int = 25) -> List[Dict[str, Any]]:
    sents = _sentences_for_scope(snapshot, "all")
    phrase_counts: Counter[str] = Counter()
    phrase_chapters: Dict[str, Set[str]] = defaultdict(set)
    phrase_samples: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    phrase_lang: Dict[str, str] = {}

    for s in sents:
        txt = s["text"]
        ch_id = s["chapter_id"]
        # CJK 5-grams and 6-grams inside continuous CJK runs
        for run_m in CJK_RUN_RE.finditer(txt):
            run = run_m.group(0)
            if len(run) < 5:
                continue
            seen_in_run: Set[str] = set()
            for n_len in (6, 5):
                if len(run) < n_len:
                    continue
                for i in range(0, len(run) - n_len + 1):
                    gram = run[i : i + n_len]
                    if gram in seen_in_run or CJK_NGRAM_SKIP_RE.search(gram):
                        continue
                    seen_in_run.add(gram)
                    phrase_counts[gram] += 1
                    phrase_chapters[gram].add(ch_id)
                    phrase_lang[gram] = "zh"
                    if len(phrase_samples[gram]) < 3:
                        phrase_samples[gram].append(
                            {
                                "file": s["file"],
                                "line": s["line"],
                                "chapter_id": ch_id,
                                "chapter_num": s["chapter_num"],
                                "chapter_title": s["chapter_title"],
                                "text": txt[:180],
                            }
                        )

        # English 3-grams
        en_words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{1,}", txt)]
        if len(en_words) >= 3:
            seen_en: Set[str] = set()
            for i in range(len(en_words) - 2):
                tri = en_words[i : i + 3]
                if all(w in EN_STOPWORDS for w in tri):
                    continue
                gram = " ".join(tri)
                if gram in seen_en:
                    continue
                seen_en.add(gram)
                phrase_counts[gram] += 1
                phrase_chapters[gram].add(ch_id)
                phrase_lang[gram] = "en"
                if len(phrase_samples[gram]) < 3:
                    phrase_samples[gram].append(
                        {
                            "file": s["file"],
                            "line": s["line"],
                            "chapter_id": ch_id,
                            "chapter_num": s["chapter_num"],
                            "chapter_title": s["chapter_title"],
                            "text": txt[:180],
                        }
                    )

    candidates = [(p, c) for p, c in phrase_counts.items() if c >= min_count]
    candidates.sort(key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))

    # Deduplicate overlapping substrings with identical or near-identical counts
    kept: List[Dict[str, Any]] = []
    kept_phrases: List[Tuple[str, int]] = []
    for phrase, count in candidates:
        if any(phrase in kp and count <= kc + 1 for kp, kc in kept_phrases):
            continue
        if any(kp in phrase and kc >= count for kp, kc in kept_phrases):
            continue
        kept_phrases.append((phrase, count))
        kept.append(
            {
                "phrase": phrase,
                "count": count,
                "chapter_count": len(phrase_chapters[phrase]),
                "lang": phrase_lang.get(phrase, "zh"),
                "samples": phrase_samples[phrase],
            }
        )
        if len(kept) >= limit:
            break
    return kept


def _compute_paragraph_stats(snapshot: Dict[str, Any], long_threshold: int = 450) -> Dict[str, Any]:
    all_paras = snapshot.get("paragraphs", [])
    main_paras = [p for p in all_paras if p.get("zone") == "mainmatter"]
    paras = main_paras if main_paras else all_paras
    if not paras:
        return {
            "count": 0,
            "mean": 0,
            "median": 0,
            "p90": 0,
            "max": 0,
            "long_threshold": long_threshold,
            "long_count": 0,
            "buckets": [],
            "long_paragraphs": [],
        }

    lengths = sorted(p["char_count"] for p in paras)
    n = len(lengths)
    mean_len = round(sum(lengths) / n, 1)
    median_len = lengths[n // 2]
    p90_len = lengths[min(n - 1, int(n * 0.9))]

    bucket_specs = [
        ("<100", 0, 99),
        ("100–200", 100, 200),
        ("201–350", 201, 350),
        ("351–500", 351, 500),
        ("501–800", 501, 800),
        (">800", 801, 10**9),
    ]
    buckets = [
        {
            "label": label,
            "count": sum(1 for x in lengths if lo <= x <= hi),
        }
        for label, lo, hi in bucket_specs
    ]

    long_list = sorted(
        [p for p in paras if p["char_count"] > long_threshold],
        key=lambda p: -p["char_count"],
    )[:20]

    return {
        "count": n,
        "mean": mean_len,
        "median": median_len,
        "p90": p90_len,
        "max": lengths[-1],
        "long_threshold": long_threshold,
        "long_count": sum(1 for x in lengths if x > long_threshold),
        "buckets": buckets,
        "long_paragraphs": [
            {
                "file": p["file"],
                "line": p["line"],
                "chapter_id": p["chapter_id"],
                "chapter_num": p["chapter_num"],
                "chapter_title": p["chapter_title"],
                "char_count": p["char_count"],
                "preview": p["text"][:180] + ("…" if len(p["text"]) > 180 else ""),
            }
            for p in long_list
        ],
    }


def _compute_acronym_lifecycle(
    snapshot: Dict[str, Any],
    nomenclature_acronyms: Dict[str, Dict[str, str]],
) -> List[Dict[str, Any]]:
    sents = _sentences_for_scope(snapshot, "all")
    expansions_by_acr: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    mentions_by_acr: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    # First pass: collect inline expansions and candidate acronyms
    for idx, s in enumerate(sents):
        txt = s["text"]
        for pat in (INLINE_EN_EXPANSION_RE, INLINE_ZH_EXPANSION_RE):
            for m in pat.finditer(txt):
                full_form = m.group(1).strip()
                acr = m.group(2).strip()
                if acr in ACRONYM_IGNORE:
                    continue
                expansions_by_acr[acr].append(
                    {
                        "seq": idx,
                        "full_form": full_form,
                        "file": s["file"],
                        "line": s["line"],
                        "chapter_id": s["chapter_id"],
                        "chapter_num": s["chapter_num"],
                        "chapter_title": s["chapter_title"],
                    }
                )

    # Track all acronyms from nomenclature + inline expansions + frequent all-caps tokens
    acr_freq: Counter[str] = Counter()
    for s in sents:
        for m in EN_TOKEN_RE.finditer(s["text"]):
            tok = m.group(0).strip("-_")
            if ACRONYM_SHAPE_RE.match(tok) and tok not in ACRONYM_IGNORE and not tok.isdigit():
                acr_freq[tok] += 1

    tracked: Set[str] = set(nomenclature_acronyms.keys()) | set(expansions_by_acr.keys())
    for acr, cnt in acr_freq.items():
        if cnt >= 3:
            tracked.add(acr)

    # Second pass: scan mentions in document order
    if tracked:
        compiled = {acr: re.compile(r"(?<![A-Za-z0-9_])" + re.escape(acr) + r"(?![A-Za-z0-9_])") for acr in tracked}
        for idx, s in enumerate(sents):
            txt = s["text"]
            for acr, pat in compiled.items():
                if pat.search(txt):
                    mentions_by_acr[acr].append(
                        {
                            "seq": idx,
                            "file": s["file"],
                            "line": s["line"],
                            "chapter_id": s["chapter_id"],
                            "chapter_num": s["chapter_num"],
                            "chapter_title": s["chapter_title"],
                        }
                    )

    results: List[Dict[str, Any]] = []
    for acr in tracked:
        nom = nomenclature_acronyms.get(acr)
        exps = expansions_by_acr.get(acr, [])
        ments = mentions_by_acr.get(acr, [])
        chapters_used = sorted({m["chapter_id"] for m in ments})
        first_m = ments[0] if ments else None
        first_exp = exps[0] if exps else None

        if not ments and nom:
            status = "unused"
        elif len(exps) > 1:
            status = "repeated_expansion"
        elif first_m and first_exp and first_m["seq"] < first_exp["seq"]:
            status = "used_before_expansion"
        elif not exps and not nom:
            status = "undefined"
        else:
            status = "ok"

        definition = (nom["definition"] if nom else "") or (first_exp["full_form"] if first_exp else "")
        results.append(
            {
                "acronym": acr,
                "definition": definition,
                "defined_in_nomenclature": nom is not None,
                "total_mentions": acr_freq.get(acr, len(ments)),
                "chapters_used": len(chapters_used),
                "expansion_count": len(exps),
                "status": status,
                "first_occurrence": {
                    "file": first_m["file"],
                    "line": first_m["line"],
                    "chapter_id": first_m["chapter_id"],
                    "chapter_num": first_m["chapter_num"],
                    "chapter_title": first_m["chapter_title"],
                }
                if first_m
                else None,
                "expansions": [
                    {
                        "file": e["file"],
                        "line": e["line"],
                        "chapter_id": e["chapter_id"],
                        "chapter_num": e["chapter_num"],
                        "chapter_title": e["chapter_title"],
                        "full_form": e["full_form"],
                    }
                    for e in exps
                ],
            }
        )

    status_priority = {
        "repeated_expansion": 0,
        "used_before_expansion": 1,
        "undefined": 2,
        "unused": 3,
        "ok": 4,
    }
    results.sort(key=lambda r: (status_priority.get(r["status"], 9), -r["total_mentions"], r["acronym"]))
    return results[:120]


def compute_analytics(
    snapshot: Dict[str, Any],
    config: ThesisConfig,
    scope: str = "all",
    use_jieba: bool = True,
    curation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute complete Phase 2 text & writing analytics payload."""
    custom_terms, nom_acronyms = load_custom_dictionary(config)
    cur = curation or {}
    extra_sw = {str(w).strip() for w in (cur.get("extra_stopwords") or []) if str(w).strip()}
    aliases = {
        str(k).strip(): str(v).strip()
        for k, v in (cur.get("term_aliases") or {}).items()
        if str(k).strip() and str(v).strip()
    }
    tokenizer = _Tokenizer(
        custom_terms,
        use_jieba=use_jieba,
        extra_stopwords=extra_sw,
        term_aliases=aliases,
    )
    word_cloud = compute_word_cloud(snapshot, tokenizer, scope=scope, curation=cur)
    chapter_tfidf, similarity = _compute_tfidf_and_similarity(snapshot, tokenizer)
    ngrams = _compute_ngram_repetitions(snapshot)
    paragraphs = _compute_paragraph_stats(snapshot)
    acronyms = _compute_acronym_lifecycle(snapshot, nom_acronyms)

    return {
        "word_cloud": word_cloud,
        "chapter_tfidf": chapter_tfidf,
        "similarity_matrix": similarity,
        "ngram_repetitions": ngrams,
        "paragraphs": paragraphs,
        "acronyms": acronyms,
    }


def compute_citation_analytics(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Compute BibTeX publication year distribution, chapter heatmap, top refs, and diagnostics."""
    bib = snapshot.get("bib", {})
    entries: List[Dict[str, Any]] = bib.get("entries", [])
    cite_events: List[Dict[str, Any]] = snapshot.get("cite_events", [])
    chapters: List[Dict[str, Any]] = snapshot.get("chapters", [])

    entries_by_key = {e["key"]: e for e in entries}
    cite_total_by_key: Counter[str] = Counter()
    cite_by_ch_key: Dict[str, Counter[str]] = defaultdict(Counter)
    missing_locations: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for ev in cite_events:
        k = ev["key"]
        cite_total_by_key[k] += 1
        cite_by_ch_key[ev["chapter_id"]][k] += 1
        if k not in entries_by_key:
            missing_locations[k].append(
                {
                    "file": ev["file"],
                    "line": ev["line"],
                    "chapter_id": ev["chapter_id"],
                    "chapter_num": ev["chapter_num"],
                    "chapter_title": ev["chapter_title"],
                }
            )

    # Year histogram
    year_total: Counter[int] = Counter()
    year_cited: Counter[int] = Counter()
    unknown_total = 0
    unknown_cited = 0
    type_counts: Counter[str] = Counter()
    years_list: List[int] = []

    for e in entries:
        type_counts[e.get("type", "misc")] += 1
        y = e.get("year")
        is_cited = cite_total_by_key.get(e["key"], 0) > 0
        if isinstance(y, int) and 1900 <= y <= 2100:
            year_total[y] += 1
            years_list.append(y)
            if is_cited:
                year_cited[y] += 1
        else:
            unknown_total += 1
            if is_cited:
                unknown_cited += 1

    year_hist = [
        {"year": y, "total": year_total[y], "cited": year_cited[y]}
        for y in sorted(year_total.keys())
    ]

    median_year: Optional[int] = None
    recent_5y_pct: float = 0.0
    if years_list:
        years_sorted = sorted(years_list)
        median_year = years_sorted[len(years_sorted) // 2]
        max_y = max(years_sorted)
        recent_cnt = sum(1 for y in years_sorted if y >= max_y - 4)
        recent_5y_pct = round(recent_cnt / len(years_sorted) * 100.0, 1)

    # Chapter summary + top cited refs heatmap
    active_chapters = [
        {
            "id": c["id"],
            "number": c["number"],
            "title": c["title"],
            "cite_count": c["cite_count"],
            "unique_cite_count": c["unique_cite_count"],
            "cite_density_per_10k": c["cite_density_per_10k"],
        }
        for c in chapters
        if c.get("cite_count", 0) > 0
    ]

    top_keys = [k for k, _ in cite_total_by_key.most_common(25) if k in entries_by_key]
    top_refs = []
    for k in top_keys:
        e = entries_by_key[k]
        top_refs.append(
            {
                "key": k,
                "title": e.get("title", ""),
                "author": e.get("author", ""),
                "year": e.get("year"),
                "type": e.get("type", ""),
                "total_cites": cite_total_by_key[k],
                "chapter_counts": {ch["id"]: cite_by_ch_key[ch["id"]].get(k, 0) for ch in active_chapters},
            }
        )

    # Chapter x year-band heatmap
    bands = [("≤2015", 0, 2015), ("2016–2019", 2016, 2019), ("2020–2022", 2020, 2022), ("2023+", 2023, 2100)]
    chapter_year_heatmap = []
    for ch in active_chapters:
        ch_counts = cite_by_ch_key[ch["id"]]
        row_bands: Dict[str, int] = {b[0]: 0 for b in bands}
        row_bands["未知"] = 0
        for k, cnt in ch_counts.items():
            e = entries_by_key.get(k)
            y = e.get("year") if e else None
            if not isinstance(y, int):
                row_bands["未知"] += cnt
            else:
                for label, lo, hi in bands:
                    if lo <= y <= hi:
                        row_bands[label] += cnt
                        break
        chapter_year_heatmap.append(
            {
                "chapter_id": ch["id"],
                "chapter_num": ch["number"],
                "chapter_title": ch["title"],
                "total_cites": ch["cite_count"],
                "bands": row_bands,
            }
        )

    uncited_entries = [
        entries_by_key[k]
        for k in bib.get("uncited_keys", [])
        if k in entries_by_key
    ]
    missing_citations = [
        {"key": k, "count": len(locs), "locations": locs[:10]}
        for k, locs in sorted(missing_locations.items())
    ]

    return {
        "summary": {
            "entry_count": len(entries),
            "cited_count": bib.get("cited_count", 0),
            "uncited_count": len(uncited_entries),
            "missing_count": len(missing_citations),
            "total_cite_events": len(cite_events),
            "median_year": median_year,
            "recent_5y_pct": recent_5y_pct,
            "unknown_year_total": unknown_total,
            "unknown_year_cited": unknown_cited,
        },
        "year_histogram": year_hist,
        "entry_types": [{"type": t, "count": c} for t, c in type_counts.most_common()],
        "chapters": active_chapters,
        "top_refs": top_refs,
        "chapter_year_heatmap": chapter_year_heatmap,
        "uncited_entries": uncited_entries,
        "missing_citations": missing_citations,
    }
