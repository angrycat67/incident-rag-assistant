"""Hybrid Qdrant retrieval and a separately selected, local lexical demo engine."""

from collections import Counter
from dataclasses import dataclass
from hashlib import blake2b
import math
import os
from pathlib import Path
import re

from app.ingestion.chunker import load_chunks
from app.ingestion.indexer import (DEFAULT_COLLECTION, DEFAULT_DATA, DENSE_MODEL, RERANKER_MODEL,
                                   SPARSE_MODEL, configure_model_cache)
from app.ingestion.timeline_parser import parse_timeline
from app.retrieval.graph_engine import ServiceGraph
from app.retrieval.scoring import age_days, align_timeline, cosine, domain_score
from app.schemas import ChunkPayload, ComparableCase


@dataclass
class SearchResult:
    cases: list[ComparableCase]
    chunks: list[ChunkPayload]
    cross_env_fallback_warning: bool
    low_precedent_warning: bool
    branch_cases: list[ComparableCase]


@dataclass
class Candidate:
    chunk: ChunkPayload
    vector: list[float]
    similarity: float
    relevance: float = 0


_STOP = set("a an and are as at be before by did does for from has have in into is it of on or our that the their then this to was we were while with during sandbox prod service services api".split())
_SERVICE_NAMES = re.compile(r"\b(?:gateway-api|checkout-api|auth-service|redis-session|payment-worker|postgres-orders)\b", re.I)


def _terms(text: str) -> list[str]:
    words = re.findall(r"[a-z]+\d*|\d{3}", _SERVICE_NAMES.sub(" ", text.lower()))
    return [word for word in words if word not in _STOP and len(word) > 1]


def _excerpt(chunk: ChunkPayload) -> str:
    child = chunk.child_text.partition("\n")[2].strip()
    return (child or chunk.parent_text)[:850]


def _distinct(candidates: list[Candidate]) -> list[Candidate]:
    selected = {}
    for item in candidates:
        selected.setdefault(item.chunk.doc_id, item)
    return list(selected.values())


class LocalEvidence:
    """Offline IDF-weighted lexical retrieval. Only the live engine uses neural models."""

    def __init__(self, data_dir: Path):
        self.chunks = load_chunks(data_dir / "synthetic_corpus")
        self.counts = {}
        frequencies: Counter = Counter()
        for chunk in self.chunks:
            counts = Counter(_terms(chunk.title + " " + _excerpt(chunk)))
            self.counts[chunk.chunk_id] = counts
            frequencies.update(counts.keys())
        self.idf = {term: math.log1p((len(self.chunks) - df + .5) / (df + .5)) for term, df in frequencies.items()}
        self.unknown_idf = math.log1p(len(self.chunks))
        self.vectors = {chunk.chunk_id: self.embed(f"{chunk.root_cause_class or ''} {chunk.title} {_excerpt(chunk)}")
                        for chunk in self.chunks}

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * 768
        for term, count in Counter(_terms(text)).items():
            number = int.from_bytes(blake2b(term.encode(), digest_size=8).digest(), "little")
            vector[number % len(vector)] += (1 + math.log(count)) * self.idf.get(term, self.unknown_idf)
        return vector

    def fetch(self, query: str, query_vector: list[float], env: str, services: list[str]) -> list[Candidate]:
        terms = set(_terms(query))
        total = sum(self.idf.get(term, self.unknown_idf) for term in terms)
        hits = []
        for chunk in self.chunks:
            if chunk.service not in services or chunk.env != env:
                continue
            counts = self.counts[chunk.chunk_id]
            vector = self.vectors[chunk.chunk_id]
            overlap = set(counts) & terms
            if not overlap:
                continue
            coverage = sum(self.idf[t] for t in overlap) / total if total else 0
            cos = max(0, cosine(vector, query_vector))
            # A short signature can be fully explained by a much longer ticket.
            similarity = max(cos, coverage)
            relevance = .75 * coverage + .25 * cos
            hits.append(Candidate(chunk, vector, similarity, relevance))
        hits.sort(key=lambda hit: hit.relevance, reverse=True)
        return _distinct(hits)[:25]

    def rerank(self, query: str, candidates: list[Candidate]) -> None:
        # Lexical scores are already normalized in fetch.
        return

    def linked(self, chunks: list[ChunkPayload], services: list[str]) -> list[ChunkPayload]:
        ids = {(chunk.env, chunk.doc_id) for chunk in chunks}
        replaced = {(chunk.env, chunk.supersedes_doc_id) for chunk in chunks if chunk.supersedes_doc_id}
        return [item for item in self.chunks if item.service in services and
                ((item.env, item.doc_id) in replaced or (item.env, item.supersedes_doc_id) in ids)]


class QdrantEvidence:
    def __init__(self, url: str, collection: str):
        configure_model_cache()
        from fastembed import TextEmbedding
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        from qdrant_client import QdrantClient

        self.client = QdrantClient(url=url, timeout=90)
        self.collection = collection
        threads = min(4, os.cpu_count() or 1)
        self.encoder = TextEmbedding(model_name=DENSE_MODEL, threads=threads)
        self.reranker = TextCrossEncoder(model_name=RERANKER_MODEL, threads=threads)

    def embed(self, text: str) -> list[float]:
        return next(self.encoder.query_embed(text)).tolist()

    @staticmethod
    def _scope(env: str, services: list[str]):
        from qdrant_client import models

        return models.Filter(must=[
            models.FieldCondition(key="env", match=models.MatchValue(value=env)),
            models.FieldCondition(key="service", match=models.MatchAny(any=services)),
        ])

    def fetch(self, query: str, query_vector: list[float], env: str, services: list[str]) -> list[Candidate]:
        from qdrant_client import models

        scope = self._scope(env, services)
        points = self.client.query_points(
            collection_name=self.collection,
            # Reuse the BGE query embedding for raw cosine, RRF and any fallback.
            # Loading another BGE session in the client would double CPU memory.
            prefetch=[
                models.Prefetch(query=query_vector, using="dense", filter=scope, limit=25),
                models.Prefetch(query=models.Document(text=query, model=SPARSE_MODEL), using="sparse",
                                filter=scope, limit=25),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=scope, limit=25, with_payload=True, with_vectors=["dense"],
        ).points
        result = []
        for point in points:
            vector = point.vector["dense"]
            result.append(Candidate(ChunkPayload.model_validate(point.payload), vector, cosine(query_vector, vector), point.score))
        return _distinct(result)

    def rerank(self, query: str, candidates: list[Candidate]) -> None:
        if candidates:
            logits = self.reranker.rerank(query, [item.chunk.child_text for item in candidates])
            for candidate, logit in zip(candidates, logits, strict=True):
                candidate.relevance = 1 / (1 + math.exp(-min(60, max(-60, float(logit)))))

    def linked(self, chunks: list[ChunkPayload], services: list[str]) -> list[ChunkPayload]:
        from qdrant_client import models

        linked = []
        for env in {c.env for c in chunks}:
            selected = [c for c in chunks if c.env == env]
            ids = [c.doc_id for c in selected]
            superseded = [c.supersedes_doc_id for c in selected if c.supersedes_doc_id]
            scope = self._scope(env, services)
            scope.should = [models.FieldCondition(key="supersedes_doc_id", match=models.MatchAny(any=ids))]
            if superseded:
                scope.should.append(models.FieldCondition(key="doc_id", match=models.MatchAny(any=superseded)))
            points, _ = self.client.scroll(self.collection, scroll_filter=scope, limit=100, with_payload=True)
            linked.extend(ChunkPayload.model_validate(point.payload) for point in points)
        return linked


class HybridSearch:
    def __init__(self, mode: str = "demo", data_dir: Path = DEFAULT_DATA, qdrant_url: str = "http://localhost:6333",
                 collection: str = DEFAULT_COLLECTION, half_life_days: float = 90, fallback_threshold: float = .2):
        if half_life_days <= 0 or not 0 <= fallback_threshold <= 1:
            raise ValueError("Invalid ranking thresholds")
        self.graph = ServiceGraph(Path(data_dir) / "service_map.json")
        self.half_life = half_life_days
        self.threshold = fallback_threshold
        if mode == "live":
            self.source = QdrantEvidence(qdrant_url, collection)
        elif mode == "demo":
            self.source = LocalEvidence(Path(data_dir))
        else:
            raise ValueError("Unknown retrieval mode")

    def embed(self, text: str) -> list[float]:
        return self.source.embed(text)

    def search(self, service: str, symptoms: str, logs: str = "",
               ruled_out_embeddings: list[list[float]] | None = None) -> SearchResult:
        hops = self.graph.hops(service)
        services = list(hops)
        query = f"{symptoms}\n{logs}".strip()
        vector = self.embed(query)
        def qualified(env: str) -> list[Candidate]:
            hits = self.source.fetch(query, vector, env, services)
            return [hit for hit in hits if hit.similarity > 0 and hit.similarity >= self.threshold]

        candidates = qualified("sandbox")
        used_fallback = len(candidates) < 2
        if used_fallback:
            candidates.extend(qualified("prod"))
            candidates.sort(key=lambda item: item.relevance, reverse=True)
        candidates = candidates[:20]
        self.source.rerank(query, candidates)
        timeline = parse_timeline(logs, service)
        ranked = []
        for item in candidates:
            chunk = item.chunk
            days = age_days(chunk.last_updated)
            alignment, sequence = align_timeline(timeline, chunk.timeline_events)
            score = domain_score(item.relevance, days, hops[chunk.service], alignment, item.vector,
                                 ruled_out_embeddings or [], self.half_life)
            case = ComparableCase(doc_id=chunk.doc_id, title=chunk.title, env=chunk.env, doc_type=chunk.doc_type,
                service=chunk.service, chunk_id=chunk.chunk_id, evidence_excerpt=_excerpt(chunk),
                final_score=score, recency_days=days, last_updated=chunk.last_updated,
                is_stale_runbook=chunk.doc_type == "runbook" and days > 540,
                is_cross_env_fallback=chunk.env == "prod", root_cause_class=chunk.root_cause_class,
                fix_applied=chunk.fix_applied, timeline_alignment_pct=round(alignment * 100), aligned_sequence=sequence)
            ranked.append((case, chunk))
        ranked.sort(key=lambda pair: pair[0].final_score, reverse=True)
        top = ranked[:5]
        cases = [case for case, _ in top]
        evidence = {chunk.doc_id: chunk for _, chunk in top}
        # Multiple witnesses of the same cause can fill the case viewer. Keep a
        # representative of other supported causes for the investigation tree.
        branch_cases: list[ComparableCase] = []
        causes: set[str] = set()
        for case, chunk in ranked:
            if len(causes) >= 3:
                break
            if chunk.root_cause_class and chunk.root_cause_class not in causes:
                causes.add(chunk.root_cause_class)
                branch_cases.append(case)
                evidence[chunk.doc_id] = chunk
        # Follow explicit supersession links even if recency pushed an obsolete runbook below rank five.
        for witness in self.source.linked(list(evidence.values()), services):
            evidence.setdefault(witness.doc_id, witness)
        low = not top or top[0][0].final_score < .45 or max((c.similarity for c in candidates), default=0) < .78
        return SearchResult(cases, list(evidence.values()), used_fallback, low, branch_cases)
