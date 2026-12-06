import json
from pathlib import Path
import tempfile
import unittest

from app.ingestion.chunker import chunk_file
from app.ingestion.timeline_parser import parse_timeline
from app.retrieval.hybrid_search import HybridSearch
from app.retrieval.scoring import age_days, align_timeline, domain_score


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.data = Path(self.folder.name)
        self.corpus = self.data / "synthetic_corpus"
        self.corpus.mkdir()
        nodes = [
            {"service": service, "team": "on-call", "tier": "tier-1", "depends_on": deps}
            for service, deps in [("checkout-api", ["auth-service"]), ("auth-service", []), ("payment-worker", [])]
        ]
        (self.data / "service_map.json").write_text(json.dumps({"nodes": nodes}), encoding="utf-8")

    def document(self, doc_id, service="auth-service", env="sandbox", kind="ticket", body="Connection pool timeout.",
                 **overrides):
        meta = dict(doc_id=doc_id, title="Pool timeout", doc_type=kind, env=env, service=service, related_services=[],
                    created_at="2025-01-01", last_updated="2026-12-01", lifecycle_status="active",
                    supersedes_doc_id=None, root_cause_class="pool", fix_applied=None, action_polarity=None)
        meta.update(overrides)
        file = self.corpus / (doc_id + ".md")
        file.write_text("---\n" + json.dumps(meta) + "\n---\n" + body, encoding="utf-8")
        return file

    def test_code_block_preserved_and_child_ids_stable(self):
        block = "```text\n" + "\n".join("stack trace " * 10 for _ in range(25)) + "\n```"
        path = self.document("T", body="## Evidence\n" + "long prose " * 220 + "\n\n" + block)
        chunks = chunk_file(path)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(sum(block in c.child_text for c in chunks), 1)
        self.assertTrue(all(c.child_text.startswith("[DOC: T | TYPE: ticket") for c in chunks))
        self.assertEqual([c.chunk_id for c in chunks], [c.chunk_id for c in chunk_file(path)])

    def test_scope_and_explicitly_labelled_fallback(self):
        self.document("T1")
        self.document("T2", service="checkout-api")
        self.document("P", env="prod")
        self.document("P2", env="prod", service="payment-worker")
        engine = HybridSearch(data_dir=self.data)
        primary = engine.search("checkout-api", "pool timeout")
        self.assertFalse(primary.cross_env_fallback_warning)
        self.assertEqual({case.doc_id for case in primary.cases}, {"T1", "T2"})
        fallback = engine.search("payment-worker", "pool timeout")
        self.assertTrue(fallback.cross_env_fallback_warning)
        self.assertTrue(all(c.is_cross_env_fallback for c in fallback.cases))
        novel = engine.search("payment-worker", "marzipan xylophone")
        self.assertTrue(novel.cross_env_fallback_warning)
        self.assertTrue(novel.low_precedent_warning)
        self.assertEqual((novel.cases, novel.chunks), ([], []))

    def test_superseded_runbook_retained_with_age_flag(self):
        self.document("RB", kind="runbook", last_updated="2024-01-01", lifecycle_status="deprecated")
        self.document("PM", kind="postmortem", supersedes_doc_id="RB")
        engine = HybridSearch(data_dir=self.data)
        result = engine.search("checkout-api", "pool timeout")
        self.assertEqual({c.doc_id for c in result.chunks}, {"RB", "PM"})
        old = next(c for c in result.cases if c.doc_id == "RB")
        self.assertTrue(old.is_stale_runbook)
        self.assertGreater(old.recency_days, 540)

    def test_alignment_and_feedback_multiplication(self):
        raw = "00:00 checkout-api HTTP 504\n+02m15s auth-service pool exhausted\n+03m30s auth-service timeout"
        events = parse_timeline(raw, "checkout-api")
        self.assertEqual([e.delta_t_sec for e in events], [0, 135, 210])
        alignment, sequence = align_timeline(events[:2], events)
        self.assertAlmostEqual(alignment, 2/3)
        self.assertEqual([row.matched for row in sequence], [True, True, False])
        self.assertAlmostEqual(domain_score(1, 90, 1, 0, [1, 0], [[1, 0]], 90), .5 * .85 * .2)
        self.assertEqual(age_days("2999-01-01"), 0)
