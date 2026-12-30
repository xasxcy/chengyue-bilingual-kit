import json
import sys
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import bilingual_kit as kit


class BilingualKitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ledger = self.root / "ledger.json"
        self.article = self.root / "sample.md"
        self.article.write_text(
            "# Software Singularity\n\n"
            "![System Architecture Diagram](https://example.test/arch.png)\n\n"
            "We are entering a new era of software development with AI Agent workflows.\n\n"
            "```python\nprint('ok')\n```\n\n"
            "The bottleneck is shifting from writing code to defining the right problem.\n",
            encoding="utf-8",
        )

    def sample_bundle(self):
        return {
            "digest": {
                "title_zh": "软件奇点",
                "one_liner": "软件开发瓶颈正从编码转向定义问题。",
                "key_points": ["要点1", "要点2", "要点3"],
                "summary_zh": "文章指出 AI 智能体正在重塑软件构建范式。",
                "tags": ["software-singularity", "agent-architecture", "engineering"],
            },
            "score": {
                "dimensions": {
                    "information_gain": {"score": 3, "reason": "清晰判断", "quote": "We are entering a new era"},
                    "evidence": {"score": 2, "reason": "论证成立", "quote": "AI Agent workflows"},
                    "depth": {"score": 3, "reason": "触及机制", "quote": "The bottleneck is shifting"},
                    "utility": {"score": 2, "reason": "指导实践", "quote": "defining the right problem"},
                    "signal_noise": {"score": 3, "reason": "密度高", "quote": "Software Singularity"},
                }
            },
            "glossary": {
                "analysis": {"domain": "AI 工程", "audience": "technical", "tone": "精准", "translation_notes": ["避免翻译腔"]},
                "summary": "本文讨论软件奇点时代 AI 智能体如何转移工程瓶颈。",
                "core_terms": {"Software Singularity": "软件奇点"},
                "glossary": {},
                "outline": [
                    {"heading": "新纪元", "point": "作者提出 AI 智能体开启了软件开发新纪元。"},
                    {"heading": "瓶颈转移", "point": "作者指出工程瓶颈已从编码转向问题定义。"},
                    {"heading": "核心启示", "point": "作者认为问题定义能力决定未来上限。"},
                ],
            },
            "translations": [
                "# 软件奇点",
                "我们正借由 AI 智能体工作流步入软件开发的新纪元。",
                "瓶颈正从编写代码转向定义正确的问题。",
            ],
        }

    def test_prepare_detects_passthrough_terms_and_images(self):
        prep = kit.prepare(file_path=self.article, title="Software Singularity", source_url="https://example.test/a", ledger_path=self.ledger)
        self.assertEqual(prep["status"], "ready")
        self.assertEqual(prep["translatable_count"], 3)
        self.assertEqual(prep["passthrough_count"], 2)
        self.assertEqual(prep["fixed_terms"], {"AI Agent": "AI 智能体", "Bottleneck": "瓶颈"})
        self.assertEqual(len(prep["image_localization_candidates"]), 1)

    def test_apply_strict_terms_and_publish_idempotently(self):
        prep = kit.prepare(file_path=self.article, title="Software Singularity", author="Boris", published_at="2026-12-21", source_url="https://example.test/a", ledger_path=self.ledger)
        out_md = self.root / "out.md"
        with patch.object(kit.subprocess, "run", return_value=CompletedProcess([], 0, '{"id":"rdr-bi-1"}')) as run:
            res = kit.apply_bundle(prep, self.sample_bundle(), strict_terms=True, output_path=out_md, publish=True, ledger_path=self.ledger)
        self.assertEqual(res["status"], "published")
        self.assertEqual(res["reader_document_id"], "rdr-bi-1")
        self.assertEqual(res["tier"], "A")
        self.assertEqual(res["term_misses"], {})
        text = out_md.read_text(encoding="utf-8")
        self.assertIn("软件奇点（Software Singularity）", text)
        self.assertIn("```python\nprint('ok')\n```", text)
        run.assert_called_once()

        # Idempotent second run
        with patch.object(kit.subprocess, "run") as run2:
            res2 = kit.apply_bundle(prep, self.sample_bundle(), strict_terms=True, publish=True, ledger_path=self.ledger)
        self.assertEqual(res2["status"], "already_published")
        run2.assert_not_called()

    def test_strict_terms_rejects_missed_fixed_term(self):
        prep = kit.prepare(file_path=self.article, title="Software Singularity", source_url="https://example.test/a", ledger_path=self.ledger)
        bad = self.sample_bundle()
        bad["translations"][1] = "我们正借由代理工作流步入软件开发的新纪元。"
        with self.assertRaises(ValueError):
            kit.apply_bundle(prep, bad, strict_terms=True, dry_run=True, ledger_path=self.ledger)

    def test_long_article_generates_chunk_plan(self):
        long_md = self.root / "long.md"
        long_md.write_text(
            "# Part One\n\n" + ("We build distributed systems with AI Agent guardrails. " * 300) + "\n\n## Part Two\n\n" + ("Latency and throughput matter in production. " * 300),
            encoding="utf-8",
        )
        prep = kit.prepare(file_path=long_md, max_chars=100000, ledger_path=self.ledger)
        self.assertGreaterEqual(prep["word_count"], 4000)
        self.assertGreater(len(prep["chunk_plan"]), 1)


if __name__ == "__main__":
    unittest.main()
