from itertools import combinations
from typing import Literal

from pydantic import Field, create_model

from app.reasoning.evidence import grounded_citations
from app.reasoning.llm_client import StructuredLLM
from app.schemas import ChunkPayload, ConflictAlert


Classification = Literal["consistent", "conditional", "conflicting"]


def detect_conflicts(chunks: list[ChunkPayload], llm: StructuredLLM | None) -> list[ConflictAlert]:
    by_doc: dict[str, ChunkPayload] = {}
    for chunk in chunks:
        by_doc.setdefault(chunk.doc_id, chunk)
    sources = {c.chunk_id: c for c in chunks}
    pairs: dict[tuple[str, str], tuple[str, str]] = {}

    for a, b in combinations(by_doc.values(), 2):
        key = tuple(sorted((a.doc_id, b.doc_id)))
        for older, newer in ((a, b), (b, a)):
            if newer.supersedes_doc_id == older.doc_id:
                pairs[key] = ("conflicting", f"{newer.doc_id} supersedes {older.doc_id}. "
                              "The earlier runbook records guidance that the newer review withdrew.")
        if key in pairs or a.service != b.service or not a.root_cause_class or a.root_cause_class != b.root_cause_class:
            continue
        if a.action_polarity and b.action_polarity and a.action_polarity != b.action_polarity:
            pairs[key] = ("conflicting", f"These sources record opposing guidance for {a.service}.")
        elif a.fix_applied and b.fix_applied and a.fix_applied != b.fix_applied:
            pairs[key] = ("conditional", f"These sources record different responses to {a.root_cause_class} on {a.service}.")

    top = list(by_doc.values())[:5]
    if llm and len(top) > 1:
        # Bind labels to real pairs by position. The critic only generates classifications.
        comparisons = list(combinations([c.doc_id for c in top], 2))
        size = len(comparisons)
        schema = create_model("FixComparisons", labels=(list[Classification],
                              Field(min_length=size, max_length=size)))
        assessment = llm.ask(schema, "Compare the historical fixes in the listed pairs, in order. "
                             "Use consistent for compatible responses or unrelated causes, conditional "
                             "for responses that apply in different conditions, and conflicting for "
                             "contradictory guidance about the same issue.",
                             {"pairs_in_order": comparisons, "documents": [
                                 dict(doc_id=c.doc_id, service=c.service, cause=c.root_cause_class,
                                      recorded_fix=c.fix_applied, text=c.parent_text[-1000:]) for c in top]})
        for pair, classification in zip(comparisons, assessment.labels, strict=True):
            key = tuple(sorted(pair))
            if classification == "consistent":
                continue
            if key not in pairs or pairs[key][0] == "conditional":
                pairs[key] = (classification, "The source comparison identified differing historical guidance. "
                              "Verify the observed symptom sequence before drawing a conclusion.")

    return [ConflictAlert(classification=kind, description=description, doc_ids=list(ids),
                          citations=grounded_citations([by_doc[i].chunk_id for i in ids], sources))
            for ids, (kind, description) in pairs.items()]
