---
name: chengyue-bilingual
description: Convert English articles from Readwise Reader (or Markdown files) into high-fidelity side-by-side Chinese/English bilingual Reader documents directly via the host AI agent, with terminology consistency, structured outline, optional refined self-critique, and idempotent publishing.
---

# Bilingual Reading Workflow (Host-Agent Direct Mode · v2)

Use this skill whenever the user asks to translate an English article into a side-by-side Chinese/English bilingual edition and publish it to Readwise Reader.

This workflow runs **directly in the host AI agent** (no external translation LLM API endpoint required) and works in two environments:
- **Verified CLI Mode** (preferred when Python 3.10+ and `readwise` CLI are available): uses `bin/bilingual_kit.py` for deterministic splitting, passthrough protection, core-term glossing, strict zero-drift checks, and idempotent Reader publishing.
- **Pure Skill Mode** (for cloud PAs with Readwise MCP/API tools and no shell): follows the exact same 5-step quality rules and Markdown output contract below directly in-context.

---

## Five Quality Rules (v2)

1. **Pre-Translation Style & Audience Analysis (`prompts/glossary.md`)**
   - Before translating, classify `domain`, `audience` (`technical` / `general` / `business` / `academic`), `tone`, and 1–3 `translation_notes` (sentence splitting, idiom/metaphor handling, proper-noun retention).
   - **Rewrite, do not translate word-for-word** (`prompts/translate.md`): produce natural, idiomatic Simplified Chinese that reads like a skilled native writer wrote it, avoiding translationese and tangled passive clauses while preserving 100% factual accuracy and Markdown structure.
2. **Optional Refined Self-Critique Pass (`prompts/critique.md`)**
   - Default (`normal` mode): single-pass high-craft translation after analysis.
   - High-value articles (`refined` mode — S/A tier or user-requested deep read): run an independent QA critique pass checking omissions, translationese, terminology drift, and cross-paragraph reference continuity, then apply fixes before publishing.
3. **Fixed Glossary + Core Term Glossing + Zero-Drift Gate (`prompts/glossary-terms.md`)**
   - Precedence: **cross-article fixed terms** (`prompts/glossary-terms.md`) > **article `core_terms`** (1–6 key concepts from title/headings/author coinage) > **article `glossary`**.
   - Every core concept's **first Chinese occurrence** must include the English source term in full-width parentheses, e.g. `软件奇点（software singularity）` (done automatically by `bilingual_kit.py`).
   - Always aim for `term_misses == {}` (enforce with `--strict-terms` in CLI mode).
4. **Long-Form Rolling Context (`word_count >= 4000`)**
   - For long articles (≥ 4,000 English words), translate in heading-aware rolling chunks (use `chunk_plan` from `prepare`), passing the shared `analysis`, effective glossary, and current section heading into every chunk to prevent tone or terminology drift.
5. **Embedded Image Localization Notice**
   - Identify embedded images (`![alt](url)`) that likely contain source-language text (charts, diagrams, screenshots, covers). List them at the end of your reply as "possible image localization candidates" — **never modify or drop original images**.

---

## Verified CLI Mode (Local / Sandboxed Agents)

### Step 1: Prepare

```bash
python3 bin/bilingual_kit.py prepare --reader-id <READER_DOCUMENT_ID> --output /tmp/prepared.json
```
*(Or `--file path/to/article.md --title "..." --url "https://..."` for local Markdown.)*

Inspect `/tmp/prepared.json`:
- If `status == "already_published"` → stop and return the existing Reader bilingual document ID (do not duplicate).
- If `status == "rejected"` (`cjk_ratio` / `not_english` / `too_long`) → report the reason and stop.
- Read `paragraphs` (only translate items with `passthrough == false`), `fixed_terms`, `word_count`, `chunk_plan`, and `image_localization_candidates`.

### Step 2: Produce `bundle.json`

Read the prompt specs in `prompts/` (`glossary.md`, `translate.md`, `critique.md`, `digest.md`, `score.md`) and produce `/tmp/bundle.json`:

```json
{
  "digest": {
    "title_zh": "中文标题",
    "one_liner": "一句话结论",
    "key_points": ["要点1", "要点2", "要点3"],
    "summary_zh": "约200字中文摘要",
    "tags": ["topic-one", "topic-two", "topic-three"],
    "content_type": "analysis",
    "reference_only": false,
    "reference_reason": "观点与机制分析，适合通读。"
  },
  "score": {
    "dimensions": {
      "information_gain": {"score": 3, "reason": "...", "quote": "verbatim quote"},
      "evidence": {"score": 2, "reason": "...", "quote": "verbatim quote"},
      "depth": {"score": 3, "reason": "...", "quote": "verbatim quote"},
      "utility": {"score": 2, "reason": "...", "quote": "verbatim quote"},
      "signal_noise": {"score": 3, "reason": "...", "quote": "verbatim quote"}
    },
    "overall_tier": "A",
    "goal_relevance": "...",
    "preference_relevance": "...",
    "verification_risk": null
  },
  "glossary": {
    "analysis": {
      "domain": "...",
      "audience": "technical",
      "tone": "...",
      "translation_notes": ["..."]
    },
    "summary": "2–3句上下文摘要",
    "core_terms": {"Core Concept": "核心概念"},
    "glossary": {"term": "译法"},
    "outline": [
      {"heading": "10字内短标题", "point": "1–2句第三人称中文概括"}
    ]
  },
  "translations": {
    "0": "第0段中文译文",
    "1": "第1段中文译文"
  }
}
```

### Step 3: Validate & Publish

```bash
# Dry-run quality & strict zero-drift check
python3 bin/bilingual_kit.py apply \
  --prepared /tmp/prepared.json \
  --input /tmp/bundle.json \
  --strict-terms --dry-run

# Render Markdown and publish idempotently to Readwise Reader
python3 bin/bilingual_kit.py apply \
  --prepared /tmp/prepared.json \
  --input /tmp/bundle.json \
  --strict-terms \
  --output /tmp/bilingual.md \
  --publish
```

---

## Pure Skill Mode (Cloud PAs Without Shell)

If you have Readwise Reader tools/MCP but no shell:
1. Check Reader first for an existing document tagged `cy/bilingual` matching this article's title/source; if already published, return it instead of duplicating.
2. Fetch the full English Markdown body. Skip non-English articles (CJK ratio > 30%) or articles exceeding 40,000 characters unless explicitly authorized.
3. Follow the 5 quality rules above (`prompts/glossary-terms.md`, `glossary.md`, `translate.md`, and `critique.md` for S/A tier).
4. Render the final Markdown in the exact Reader contract:

```markdown
# 【对照】<Original Title>

## 一句话结论
<One-sentence takeaway in Chinese>

## 结构化摘要
- **<短标题 1>**：<1–2句第三人称中文概括>
- **<短标题 2>**：<1–2句第三人称中文概括>
...

## 正文对照
<!-- chengyue:comparison-body -->

<Original Paragraph 1>

<Chinese Translation 1>

<Original Paragraph 2>

<Chinese Translation 2>
```

*(Keep fenced code blocks, standalone images, horizontal rules, bare URLs, and proper-name-only lines once without duplicating them.)*

5. Create the document in Readwise Reader with:
   - **Title**: `【对照】<Original Title>`
   - **URL**: unique virtual URL `https://chengyue.local/bilingual#<source-id-or-hash>` (so it does not collide with the original Reader URL)
   - **Tags**: `cy/bilingual`, `cy/tier/<s|a|b|c|d>`, plus `cy/topic/<kebab-tag>`
   - **Notes**: `原文：<Original Source URL>`
   - **Author & Published Date**: copied from the original article metadata
   - **Summary**: `<一句话结论> + <结构化摘要合并文本>`

6. Report: published Reader document ID/URL, title, tier, tags, term check result, and any `image_localization_candidates`.
