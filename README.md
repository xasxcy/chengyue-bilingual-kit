# Chengyue Bilingual Kit

Portable, host-agent-first English-to-Chinese bilingual reading skill and zero-dependency CLI toolkit for [Readwise Reader](https://readwise.io/read).

Designed so **any AI Personal Assistant (PA)** — whether a cloud assistant with Readwise MCP/tools (no shell) or a local/sandboxed coding agent with Python + `readwise` CLI — can turn long English articles into publication-grade side-by-side Chinese/English Reader documents without calling an external translation API endpoint.

## Two Ways to Use

### Mode A: Pure Skill Mode (Cloud PAs / No Shell)
Point your PA at:
- `skills/chengyue-bilingual/SKILL.md`
- `prompts/glossary-terms.md`, `prompts/glossary.md`, `prompts/translate.md`, `prompts/critique.md`, `prompts/digest.md`, `prompts/score.md`

The PA reads the article via its Readwise Reader integration, runs the 5-step quality workflow directly in-context, and publishes the rendered bilingual Markdown back to Readwise Reader.

### Mode B: Verified CLI Mode (Local / Sandboxed Agents with Python 3.10+ & `readwise` CLI)
Clone the repo or download the standalone archive (`dist/chengyue-bilingual-kit.zip` or from GitHub Releases):

```bash
# 1. Fetch a Reader document (or local markdown file), split paragraphs, detect passthrough blocks,
#    match fixed glossary terms, compute chunk plan (>4000 words), and flag image localization candidates.
python3 bin/bilingual_kit.py prepare --reader-id <READER_DOCUMENT_ID> --output /tmp/prepared.json
# Or from a local markdown file:
python3 bin/bilingual_kit.py prepare --file article.md --title "My Article" --url "https://example.com/a" --output /tmp/prepared.json

# 2. Host agent produces /tmp/bundle.json (analysis, glossary, outline, translations, optional digest & score).

# 3. Validate strictly (zero term drift, paragraph count, Chinese quality gate) in dry-run mode:
python3 bin/bilingual_kit.py apply --prepared /tmp/prepared.json --input /tmp/bundle.json --strict-terms --dry-run

# 4. Render canonical Markdown and publish idempotently to Readwise Reader:
python3 bin/bilingual_kit.py apply --prepared /tmp/prepared.json --input /tmp/bundle.json --strict-terms --output /tmp/bilingual.md --publish
```

## Five-Point Quality Workflow (v2)

1. **Pre-Translation Style & Audience Analysis**: Define domain, audience, tone, and sentence/idiom strategy before translating; rewrite in idiomatic Chinese rather than literal word-for-word translation.
2. **Optional Refined Self-Critique Pass (S/A Tier)**: For high-value articles, run an independent QA pass (`prompts/critique.md`) checking omissions, translationese, terminology drift, and cross-paragraph reference continuity before publishing.
3. **Expanded Fixed Glossary + Strict Zero-Drift Gate**: Cross-article fixed terms (`prompts/glossary-terms.md`) override article-local terms; first Chinese occurrence of each core concept is automatically glossed with its English original (`核心概念（Core Term）`); `--strict-terms` rejects any drift (`term_misses != {}`).
4. **Long-Form Rolling Chunk Context**: Articles ≥ 4,000 words automatically get a heading-aware `chunk_plan` so agents pass shared style analysis, glossary, and section position across chunks without losing voice consistency.
5. **Embedded Image Localization Notice**: Automatically lists embedded diagrams, charts, or screenshots that may still contain English text without mutating source images.

## Repository Layout

```text
skills/chengyue-bilingual/SKILL.md   # Portable cross-platform Agent Skill
prompts/                             # Translation, glossary, critique, digest, scoring & PA daily prompts
prompts/pa-daily-prompts.md          # Daily PA prompt templates (cognitive expansion / Reader digest / Notion subscriptions)
bin/bilingual_kit.py                 # Zero-dependency Python 3.10+ CLI (stdlib + readwise CLI)
tests/test_bilingual_kit.py          # Offline unit test suite
dist/chengyue-bilingual-kit.zip      # Ready-to-download bundle for PAs without git
```

## Running Tests

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

## License

MIT
