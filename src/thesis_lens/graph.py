"""Cross-reference (\\label <-> \\ref/\\eqref/\\autoref/\\pageref) dependency graph builder."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List


def compute_reference_graph(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Build cross-reference dependency graph, chapter flow weights, orphan labels, and dangling refs."""
    chapters_raw: List[Dict[str, Any]] = snapshot.get("chapters", [])
    labels_raw: List[Dict[str, Any]] = snapshot.get("labels_defined", [])
    ref_events: List[Dict[str, Any]] = snapshot.get("ref_events", [])

    # Deduplicate defined labels while preserving first definition
    labels_by_key: Dict[str, Dict[str, Any]] = {}
    ordered_labels: List[Dict[str, Any]] = []
    for item in labels_raw:
        key = item["label"]
        if key not in labels_by_key:
            labels_by_key[key] = item
            ordered_labels.append(item)

    incoming_by_label: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    outgoing_by_chapter: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    dangling_by_label: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    chapter_edge_counts: Dict[tuple, int] = defaultdict(int)
    chapter_edge_kinds: Dict[tuple, Counter] = defaultdict(Counter)
    chapter_out_total: Counter = Counter()
    chapter_in_total: Counter = Counter()
    chapter_cross_out: Counter = Counter()
    chapter_cross_in: Counter = Counter()

    cross_chapter_refs = 0
    same_chapter_refs = 0

    for ev in ref_events:
        target = ev["target"]
        src_ch = ev["chapter_id"]
        target_def = labels_by_key.get(target)
        if target_def is None:
            dangling_by_label[target].append(
                {
                    "file": ev["file"],
                    "line": ev["line"],
                    "chapter_id": src_ch,
                    "chapter_num": ev["chapter_num"],
                    "chapter_title": ev["chapter_title"],
                    "section_title": ev["section_title"],
                    "cmd": ev.get("cmd", "ref"),
                    "snippet": ev["snippet"],
                }
            )
            continue

        dst_ch = target_def["chapter_id"]
        kind = target_def["kind"]
        is_cross = src_ch != dst_ch
        if is_cross:
            cross_chapter_refs += 1
            chapter_cross_out[src_ch] += 1
            chapter_cross_in[dst_ch] += 1
        else:
            same_chapter_refs += 1

        chapter_out_total[src_ch] += 1
        chapter_in_total[dst_ch] += 1
        pair = (src_ch, dst_ch)
        chapter_edge_counts[pair] += 1
        chapter_edge_kinds[pair][kind] += 1

        incoming_by_label[target].append(
            {
                "file": ev["file"],
                "line": ev["line"],
                "chapter_id": src_ch,
                "chapter_num": ev["chapter_num"],
                "chapter_title": ev["chapter_title"],
                "section_title": ev["section_title"],
                "cmd": ev.get("cmd", "ref"),
                "is_cross_chapter": is_cross,
                "snippet": ev["snippet"],
            }
        )
        outgoing_by_chapter[src_ch].append(
            {
                "target": target,
                "target_kind": kind,
                "target_title": target_def["title"],
                "target_number": target_def.get("number", ""),
                "target_chapter_id": dst_ch,
                "target_chapter_num": target_def["chapter_num"],
                "target_chapter_title": target_def["chapter_title"],
                "file": ev["file"],
                "line": ev["line"],
                "section_title": ev["section_title"],
                "cmd": ev.get("cmd", "ref"),
                "is_cross_chapter": is_cross,
                "snippet": ev["snippet"],
            }
        )

    # Assemble nodes
    by_kind_counts: Counter = Counter()
    labels_per_chapter: Counter = Counter()
    nodes: List[Dict[str, Any]] = []
    orphan_labels: List[Dict[str, Any]] = []

    for item in ordered_labels:
        key = item["label"]
        kind = item["kind"]
        by_kind_counts[kind] += 1
        labels_per_chapter[item["chapter_id"]] += 1
        inc = incoming_by_label.get(key, [])
        cross_inc = sum(1 for r in inc if r["is_cross_chapter"])
        is_orphan = len(inc) == 0
        node = {
            "id": key,
            "label": key,
            "kind": kind,
            "number": item.get("number", ""),
            "title": item["title"],
            "file": item["file"],
            "line": item["line"],
            "chapter_id": item["chapter_id"],
            "chapter_num": item["chapter_num"],
            "chapter_title": item["chapter_title"],
            "section_title": item["section_title"],
            "incoming_count": len(inc),
            "cross_incoming_count": cross_inc,
            "is_orphan": is_orphan,
            "incoming_refs": inc[:50],
        }
        nodes.append(node)
        if is_orphan:
            orphan_labels.append(
                {
                    "label": key,
                    "kind": kind,
                    "number": item.get("number", ""),
                    "title": item["title"],
                    "file": item["file"],
                    "line": item["line"],
                    "chapter_id": item["chapter_id"],
                    "chapter_num": item["chapter_num"],
                    "chapter_title": item["chapter_title"],
                    "section_title": item["section_title"],
                }
            )

    # Assemble chapter summaries (all chapters participating in labels or refs)
    chapters_out: List[Dict[str, Any]] = []
    seen_ch: set = set()
    for c in chapters_raw:
        cid = c["id"]
        if cid in seen_ch:
            continue
        if (
            c.get("is_numbered")
            or labels_per_chapter.get(cid, 0) > 0
            or chapter_out_total.get(cid, 0) > 0
            or chapter_in_total.get(cid, 0) > 0
        ):
            seen_ch.add(cid)
            chapters_out.append(
                {
                    "id": cid,
                    "number": c["number"],
                    "title": c["title"],
                    "file": c["file"],
                    "label_count": labels_per_chapter.get(cid, 0),
                    "outgoing_refs": chapter_out_total.get(cid, 0),
                    "incoming_refs": chapter_in_total.get(cid, 0),
                    "cross_outgoing": chapter_cross_out.get(cid, 0),
                    "cross_incoming": chapter_cross_in.get(cid, 0),
                }
            )

    chapter_edges = [
        {
            "source": src,
            "target": dst,
            "count": cnt,
            "is_cross_chapter": src != dst,
            "by_kind": dict(chapter_edge_kinds[(src, dst)]),
        }
        for (src, dst), cnt in sorted(chapter_edge_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    dangling_refs = [
        {
            "label": key,
            "count": len(locs),
            "locations": locs[:25],
        }
        for key, locs in sorted(dangling_by_label.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]

    return {
        "summary": {
            "total_labels": len(nodes),
            "total_refs": len(ref_events),
            "resolved_refs": cross_chapter_refs + same_chapter_refs,
            "cross_chapter_refs": cross_chapter_refs,
            "same_chapter_refs": same_chapter_refs,
            "orphan_label_count": len(orphan_labels),
            "dangling_ref_count": len(dangling_refs),
            "by_kind": {
                "figure": by_kind_counts.get("figure", 0),
                "table": by_kind_counts.get("table", 0),
                "equation": by_kind_counts.get("equation", 0),
                "chapter": by_kind_counts.get("chapter", 0),
                "section": by_kind_counts.get("section", 0),
                "other": by_kind_counts.get("other", 0),
            },
        },
        "chapters": chapters_out,
        "chapter_edges": chapter_edges,
        "nodes": nodes,
        "outgoing_by_chapter": {k: v[:100] for k, v in outgoing_by_chapter.items()},
        "orphan_labels": orphan_labels,
        "dangling_refs": dangling_refs,
    }
