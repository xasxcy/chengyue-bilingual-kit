#!/usr/bin/env python3
"""Zero-dependency host-agent bilingual translation & Readwise Reader publishing kit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"
DEFAULT_MAX_CHARS = 40_000
DEFAULT_LEDGER = Path(os.getenv("BILINGUAL_KIT_LEDGER", str(Path.home() / ".chengyue-bilingual-kit" / "ledger.json")))
BODY_MARKER = "<!-- chengyue:comparison-body -->"
PIPELINE_VERSION = "bilingual-kit-v2"

ENGLISH_STOPWORDS = frozenset(
    "the and of to is that in for with on as are this be by from at it an or we you not have has can will which was were but into about more their they its than also if when what how use using".split()
)
DIMENSIONS = ("information_gain", "evidence", "depth", "utility", "signal_noise")
CONTENT_TYPES = {"opinion", "analysis", "research", "news", "release", "experience", "tutorial", "resource_list", "other"}
TIER_THRESHOLDS = {"S": 68.0, "A": 56.0, "B": 44.0, "C": 32.0}


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def split_paragraphs(text: str) -> list[str]:
    """Keep fenced code and standalone images atomic before prose splitting."""
    text = re.sub(r"(?m)^(.+)\n(=+|-+)\s*$", r"# \1\n", text)
    parts: list[str] = []
    cursor = 0
    fence = re.compile(r"(?ms)^(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^\1\s*$")
    for match in fence.finditer(text):
        parts.extend(part.strip() for part in re.split(r"\n\s*\n", text[cursor:match.start()].strip()) if part.strip())
        parts.append(match.group(0).strip())
        cursor = match.end()
    parts.extend(part.strip() for part in re.split(r"\n\s*\n", text[cursor:].strip()) if part.strip())
    return parts


def _name_only(block: str) -> bool:
    value = block.strip()
    if not value or value.startswith("#") or re.search(r"[.!?]$", value):
        return False
    value = re.sub(r"(?m)^\s*(?:[-+*]|\d+[.)])\s*", "", value)
    value = value.replace("*", "").replace("_", "").replace("`", "")
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9'’.-]*", value)
    significant = [token for token in tokens if token.lower() not in {"and", "or", "vs", "via"}]
    return (
        1 <= len(significant) <= 8
        and all(any(char.isupper() or char.isdigit() for char in token) for token in significant)
        and not re.search(r"\b(?:is|are|was|were|use|uses|requires|install|run|do|does)\b", value, re.I)
    )


def _passthrough(block: str) -> bool:
    value = block.strip()
    return (
        re.match(r"^(?:`{3,}|~{3,})", value) is not None
        or re.fullmatch(r"!\[[^\]]*\]\([^\n)]+\)", value) is not None
        or re.fullmatch(r"[-*_]{3,}", value) is not None
        or re.fullmatch(r"<?https?://\S+>?", value) is not None
        or re.fullmatch(r"(?:\[[^\]]+\]\(https?://[^)]+\)\s*)+", value) is not None
        or _name_only(value)
    )


def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.I)


def fixed_terms_for(source: str, terms_file: Path | None = None) -> dict[str, str]:
    path = terms_file or (PROMPTS / "glossary-terms.md")
    if not path.is_file():
        return {}
    terms: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"\s*-\s+(.+?)\s+=\s+(.+?)\s*", line)
        if match and _term_pattern(match.group(1)).search(source):
            terms[match.group(1)] = match.group(2)
    return terms


def english_evidence(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"```.*?```|`[^`]*`|https?://\S+", " ", text, flags=re.S)
    words = re.findall(r"[A-Za-z]+", cleaned.lower())
    if not words:
        return {"english": False, "ratio": 0.0}
    hits = sum(word in ENGLISH_STOPWORDS for word in words)
    ratio = hits / len(words)
    return {"english": ratio >= 0.02, "ratio": round(ratio, 4), "hits": hits, "words": len(words)}


def find_image_localization_candidates(source: str) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", source):
        alt, url = match.group(1).strip(), match.group(2).strip()
        if url in seen or "profile_images/" in url:
            continue
        seen.add(url)
        hint = (
            "likely contains source-language diagram/chart/screenshot text"
            if re.search(r"chart|diagram|graph|table|framework|cover|screenshot|figure|infographic|slide|plot", f"{alt} {url}", re.I)
            else "check whether embedded image text needs Chinese localization"
        )
        candidates.append({"alt": alt, "url": url, "note": hint})
    return candidates


def build_chunk_plan(units: list[dict[str, Any]], max_words: int = 1000) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    current_indices: list[int] = []
    current_words = 0
    current_heading = ""
    for unit in units:
        if unit["passthrough"]:
            continue
        text = unit["text"]
        words = len(re.findall(r"[A-Za-z0-9']+", text))
        is_heading = text.lstrip().startswith("#")
        if is_heading and current_indices and current_words >= max_words // 2:
            chunks.append({"chunk_index": len(chunks), "section_heading": current_heading, "start_index": current_indices[0], "end_index": current_indices[-1], "paragraph_indices": current_indices, "words": current_words})
            current_indices, current_words = [], 0
        if is_heading:
            current_heading = text.lstrip("# ").splitlines()[0][:80]
        if current_indices and current_words + words > max_words:
            chunks.append({"chunk_index": len(chunks), "section_heading": current_heading, "start_index": current_indices[0], "end_index": current_indices[-1], "paragraph_indices": current_indices, "words": current_words})
            current_indices, current_words = [], 0
        current_indices.append(unit["index"])
        current_words += words
    if current_indices:
        chunks.append({"chunk_index": len(chunks), "section_heading": current_heading, "start_index": current_indices[0], "end_index": current_indices[-1], "paragraph_indices": current_indices, "words": current_words})
    return chunks


def _load_ledger(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"publications": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("publications"), dict) else {"publications": {}}
    except (OSError, json.JSONDecodeError):
        return {"publications": {}}


def _save_ledger(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _fetch_reader_source(reader_id: str) -> dict[str, Any]:
    detail_cp = subprocess.run(["readwise", "--json", "reader-get-document-details", "--document-id", reader_id], check=True, capture_output=True, text=True)
    detail = json.loads(detail_cp.stdout)
    list_cp = subprocess.run(
        ["readwise", "--json", "reader-list-documents", "--id", reader_id, "--response-fields", '["title","author","source_url","url","published_date"]'],
        check=False, capture_output=True, text=True,
    )
    meta = {}
    if list_cp.returncode == 0:
        try:
            res = json.loads(list_cp.stdout).get("results", [])
            meta = res[0] if res else {}
        except json.JSONDecodeError:
            meta = {}
    return {
        "source_key": reader_id,
        "reader_id": reader_id,
        "title": detail.get("title") or meta.get("title") or reader_id,
        "author": detail.get("author") or meta.get("author") or "",
        "published_at": str(detail.get("published_date") or meta.get("published_date") or "")[:10],
        "source_url": detail.get("source_url") or meta.get("source_url") or meta.get("url") or f"https://read.readwise.io/read/{reader_id}",
        "content": str(detail.get("content") or ""),
    }


def prepare(
    *,
    reader_id: str | None = None,
    file_path: Path | None = None,
    title: str | None = None,
    author: str | None = None,
    published_at: str | None = None,
    source_url: str | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
    ledger_path: Path = DEFAULT_LEDGER,
) -> dict[str, Any]:
    if max_chars <= 0:
        return {"status": "rejected", "reason": "invalid_max_chars"}
    if reader_id:
        src = _fetch_reader_source(reader_id)
    elif file_path:
        raw = file_path.read_text(encoding="utf-8")
        key = hashlib.sha256((source_url or str(file_path.resolve())).encode("utf-8")).hexdigest()[:16]
        src = {
            "source_key": key,
            "reader_id": None,
            "title": title or file_path.stem,
            "author": author or "",
            "published_at": published_at or "",
            "source_url": source_url or "",
            "content": raw,
        }
    else:
        raise ValueError("either --reader-id or --file is required")

    ledger = _load_ledger(ledger_path)
    existing = ledger["publications"].get(src["source_key"])
    if existing:
        return {
            "status": "already_published",
            "reason": "already_published",
            "source_key": src["source_key"],
            "title": src["title"],
            "reader_document_id": existing.get("reader_document_id"),
            "virtual_url": existing.get("virtual_url"),
        }

    text = src["content"].strip()
    if not text:
        return {"status": "rejected", "reason": "content_unavailable", "source_key": src["source_key"]}
    if len(text) > max_chars:
        return {"status": "rejected", "reason": "too_long", "chars": len(text), "source_key": src["source_key"]}
    cjk_ratio = sum("\u4e00" <= ch <= "\u9fff" for ch in text) / len(text)
    if cjk_ratio > 0.30:
        return {"status": "rejected", "reason": "cjk_ratio", "cjk_ratio": round(cjk_ratio, 4), "source_key": src["source_key"]}
    evidence = english_evidence(text)
    if not evidence["english"]:
        return {"status": "rejected", "reason": "not_english", "english": evidence, "source_key": src["source_key"]}

    paragraphs = split_paragraphs(text)
    units = [{"index": i, "passthrough": _passthrough(p), "text": p} for i, p in enumerate(paragraphs)]
    word_count = len(re.findall(r"[A-Za-z0-9']+", text))
    return {
        "status": "ready",
        "pipeline_version": PIPELINE_VERSION,
        "source_key": src["source_key"],
        "reader_id": src["reader_id"],
        "title": src["title"],
        "author": src["author"],
        "published_at": src["published_at"],
        "source_url": src["source_url"],
        "chars": len(text),
        "word_count": word_count,
        "english": evidence,
        "fixed_terms": fixed_terms_for(text),
        "chunk_plan": build_chunk_plan(units) if word_count >= 4000 else [],
        "image_localization_candidates": find_image_localization_candidates(text),
        "translatable_count": sum(1 for u in units if not u["passthrough"]),
        "passthrough_count": sum(1 for u in units if u["passthrough"]),
        "prompts": {name: str(PROMPTS / f"{name}.md") for name in ("glossary", "translate", "critique", "digest", "score")},
        "paragraphs": units,
    }


def _text_pairs(value: Any) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ValueError("glossary/core_terms must be an object of string pairs")
    return {k.strip(): v.strip() for k, v in value.items() if k.strip() and v.strip()}


def _outline(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or not 3 <= len(value) <= 7:
        return []
    out = []
    for entry in value:
        if not isinstance(entry, dict) or not isinstance(entry.get("heading"), str) or not isinstance(entry.get("point"), str):
            return []
        heading, point = " ".join(entry["heading"].split()), " ".join(entry["point"].split())
        if not heading or not point:
            return []
        out.append({"heading": heading[:40], "point": point[:300]})
    return out


def _validate_translation_pair(original: str, translated: str, summary: str | None) -> None:
    norm_orig = re.sub(r"\s+", " ", original).strip().lower()
    norm_res = re.sub(r"\s+", " ", translated).strip().lower()
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", translated))
    if norm_orig == norm_res or cjk_count < 2:
        raise ValueError("translation is unchanged or lacks Chinese text")
    if "<source_text" in norm_res or "<page_summary" in norm_res:
        raise ValueError("translation leaked context tags")
    if len(translated) > max(800, len(original) * 4):
        raise ValueError("translation expanded abnormally")
    if summary and len(summary) > 40 and summary[:40].lower() in norm_res:
        raise ValueError("translation copied page context")


def _annotate_core_terms(pairs: list[tuple[str, str | None]], core_terms: dict[str, str]) -> list[tuple[str, str | None]]:
    result = list(pairs)
    for target in dict.fromkeys(core_terms.values()):
        terms = [term for term, val in core_terms.items() if val == target]
        for idx, (orig, trans) in enumerate(result):
            if trans is None or target not in trans:
                continue
            found = next((m.group(0) for term in terms if (m := _term_pattern(term).search(orig))), None)
            if not found:
                continue
            if found.lower() not in trans.lower():
                result[idx] = (orig, trans.replace(target, f"{target}（{found}）", 1))
            break
    return result


def _term_misses(pairs: list[tuple[str, str | None]], glossary: dict[str, str]) -> dict[str, int]:
    misses: dict[str, int] = {}
    for term, preferred in glossary.items():
        missed = sum(
            len(re.findall(re.escape(term), orig, re.I))
            for orig, trans in pairs
            if trans is not None and re.search(re.escape(term), orig, re.I) and preferred not in trans
        )
        if missed:
            misses[term] = missed
    return misses


def _compute_tier(raw_score: Any) -> tuple[str | None, float | None]:
    if not raw_score:
        return None, None
    calls = raw_score if isinstance(raw_score, list) else [raw_score]
    scores = []
    for call in calls:
        dims = call.get("dimensions") if isinstance(call, dict) else None
        if not isinstance(dims, dict):
            raise ValueError("score requires dimensions object")
        total = 0
        sn = 0
        for name in DIMENSIONS:
            entry = dims.get(name)
            if not isinstance(entry, dict) or entry.get("score") not in range(5):
                raise ValueError(f"dimension {name} requires integer score 0..4")
            quote = entry.get("quote")
            val = min(entry["score"], 2) if not (isinstance(quote, str) and quote.strip()) else entry["score"]
            if name == "signal_noise":
                sn = val
            total += val
        mapped = 20.0 + 3.5 * total
        if sn == 0:
            mapped = min(mapped, 49.0)
        scores.append(mapped)
    final = round(sum(scores) / len(scores), 1)
    for tier, threshold in TIER_THRESHOLDS.items():
        if final >= threshold:
            return tier, final
    return "D", final


def _validate_tags(raw_tags: Any) -> list[str]:
    if not isinstance(raw_tags, list):
        return []
    out: list[str] = []
    for item in raw_tags:
        if not isinstance(item, str) or not item.strip():
            continue
        cleaned = item.strip().lower() if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", item.strip().lower()) else item.strip()
        if any(ch in cleaned for ch in "\\/\x00\n\r"):
            raise ValueError(f"unsafe tag: {cleaned!r}")
        if cleaned not in out:
            out.append(cleaned)
    return out


def apply_bundle(
    prepared: dict[str, Any],
    bundle: dict[str, Any],
    *,
    strict_terms: bool = False,
    dry_run: bool = False,
    output_path: Path | None = None,
    publish: bool = False,
    ledger_path: Path = DEFAULT_LEDGER,
) -> dict[str, Any]:
    units = prepared.get("paragraphs")
    if not isinstance(units, list) or not units:
        raise ValueError("prepared JSON missing paragraphs")
    raw_glossary = bundle.get("glossary")
    if not isinstance(raw_glossary, dict):
        raise ValueError("bundle.glossary must be an object")
    summary = raw_glossary.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("bundle.glossary.summary must be non-empty")
    summary = summary.strip()
    extracted = _text_pairs(raw_glossary.get("glossary"))
    core_terms = _text_pairs(raw_glossary.get("core_terms"))
    outline = _outline(raw_glossary.get("outline"))
    fixed = prepared.get("fixed_terms") or {}
    glossary = {**extracted, **core_terms, **fixed}
    core_terms = {k: glossary[k] for k in core_terms}

    translatable_indices = [u["index"] for u in units if not u["passthrough"]]
    raw_trans = bundle.get("translations")
    if isinstance(raw_trans, list):
        if len(raw_trans) != len(translatable_indices):
            raise ValueError(f"translations count ({len(raw_trans)}) != translatable count ({len(translatable_indices)})")
        by_index = dict(zip(translatable_indices, raw_trans))
    elif isinstance(raw_trans, dict):
        by_index = {int(k): v for k, v in raw_trans.items()}
        missing = [i for i in translatable_indices if i not in by_index]
        if missing:
            raise ValueError(f"missing translations for indices: {missing[:10]}")
    else:
        raise ValueError("bundle.translations must be a list or index-keyed object")

    pairs: list[tuple[str, str | None]] = []
    for u in units:
        if u["passthrough"]:
            pairs.append((u["text"], None))
            continue
        val = by_index[u["index"]]
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"paragraph {u['index']} translation is empty")
        _validate_translation_pair(u["text"], val.strip(), summary)
        pairs.append((u["text"], val.strip()))

    pairs = _annotate_core_terms(pairs, core_terms)
    misses = _term_misses(pairs, glossary)
    if strict_terms and misses:
        raise ValueError(f"strict term consistency gate failed; term_misses={json.dumps(misses, ensure_ascii=False)}")

    digest = bundle.get("digest") if isinstance(bundle.get("digest"), dict) else {}
    one_liner = str(digest.get("one_liner") or summary).strip()
    summary_zh = str(digest.get("summary_zh") or summary).strip()
    topic_tags = _validate_tags(digest.get("tags"))
    tier, score_val = _compute_tier(bundle.get("score"))
    reader_tags = ["cy/bilingual"] + ([f"cy/tier/{tier.lower()}"] if tier else []) + [f"cy/topic/{t}" for t in topic_tags]

    title = prepared.get("title") or prepared.get("source_key") or "Untitled"
    overview = (
        ["## 结构化摘要", *(f"- **{entry['heading']}**：{entry['point']}" for entry in outline)]
        if outline
        else ["## 摘要", summary_zh]
    )
    body_lines = [f"# 【对照】{title}", "", "## 一句话结论", one_liner, "", *overview, "", "## 正文对照", BODY_MARKER, ""]
    for orig, trans in pairs:
        body_lines.extend([orig, ""] if trans is None else [orig, "", trans, ""])
    body = "\n".join(body_lines)
    full_md = (
        "---\n"
        "complete: true\n"
        f"pipeline_version: {PIPELINE_VERSION}\n"
        f"term_misses: {json.dumps(misses, ensure_ascii=False)}\n"
        f"tags: {json.dumps(topic_tags, ensure_ascii=False)}\n"
        f"outline: {json.dumps(outline, ensure_ascii=False)}\n"
        "---\n\n" + body
    )

    reader_doc_id = None
    status = "dry-run" if dry_run else "rendered"
    if not dry_run and output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(full_md, encoding="utf-8")

    if publish and not dry_run:
        source_key = prepared["source_key"]
        ledger = _load_ledger(ledger_path)
        existing = ledger["publications"].get(source_key)
        if existing:
            return {
                "status": "already_published",
                "source_key": source_key,
                "reader_document_id": existing.get("reader_document_id"),
                "tags": reader_tags,
            }
        virtual_url = f"https://chengyue.local/bilingual#{source_key}"
        summary_field = one_liner + (" " + " ".join(f"{e['heading']}：{e['point']}" for e in outline) if outline else f" {summary_zh}")
        cmd = [
            "readwise", "--json", "reader-create-document",
            "--url", virtual_url,
            "--markdown", body,
            "--title", f"【对照】{title}",
            "--summary", summary_field[:2000],
            "--tags", json.dumps(reader_tags),
        ]
        if prepared.get("source_url"):
            cmd += ["--notes", f"原文：{prepared['source_url']}"]
        if prepared.get("author"):
            cmd += ["--author", str(prepared["author"])]
        if prepared.get("published_at"):
            cmd += ["--published-date", str(prepared["published_at"])]
        cp = subprocess.run(cmd, check=True, capture_output=True, text=True)
        try:
            resp = json.loads(cp.stdout)
            reader_doc_id = str(resp.get("id") or resp.get("document_id") or "unknown")
        except json.JSONDecodeError:
            reader_doc_id = "unknown"
        ledger["publications"][source_key] = {
            "virtual_url": virtual_url,
            "reader_document_id": reader_doc_id,
            "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "published_at": _now(),
        }
        _save_ledger(ledger_path, ledger)
        status = "published"

    return {
        "status": status,
        "source_key": prepared.get("source_key"),
        "title": title,
        "complete": True,
        "tier": tier,
        "score": score_val,
        "tags": reader_tags,
        "term_misses": misses,
        "outline_count": len(outline),
        "output_path": str(output_path) if output_path else None,
        "reader_document_id": reader_doc_id,
        "image_localization_candidates": prepared.get("image_localization_candidates", []),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bilingual_kit.py", description="Host-agent bilingual translation kit for Readwise Reader.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare", help="Extract paragraphs, passthrough blocks, fixed terms, and chunk plan.")
    src_group = p_prep.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--reader-id")
    src_group.add_argument("--file", type=Path)
    p_prep.add_argument("--title")
    p_prep.add_argument("--author")
    p_prep.add_argument("--published-at")
    p_prep.add_argument("--url")
    p_prep.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    p_prep.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    p_prep.add_argument("--output", type=Path)

    p_apply = sub.add_parser("apply", help="Validate, render, and optionally publish an agent-produced bilingual bundle.")
    p_apply.add_argument("--prepared", type=Path, required=True)
    p_apply.add_argument("--input", required=True, help="Bundle JSON path or '-' for stdin")
    p_apply.add_argument("--output", type=Path)
    p_apply.add_argument("--strict-terms", action="store_true")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.add_argument("--publish", action="store_true")
    p_apply.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)

    args = parser.parse_args(argv)
    if args.command == "prepare":
        res = prepare(
            reader_id=args.reader_id,
            file_path=args.file,
            title=args.title,
            author=args.author,
            published_at=args.published_at,
            source_url=args.url,
            max_chars=args.max_chars,
            ledger_path=args.ledger,
        )
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({k: v for k, v in res.items() if k != "paragraphs"} | {"output": str(args.output)}, ensure_ascii=False))
        else:
            print(json.dumps(res, ensure_ascii=False))
        return 0

    prepared_data = json.loads(args.prepared.read_text(encoding="utf-8"))
    raw_bundle = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    res = apply_bundle(
        prepared_data,
        json.loads(raw_bundle),
        strict_terms=args.strict_terms,
        dry_run=args.dry_run,
        output_path=args.output,
        publish=args.publish,
        ledger_path=args.ledger,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
