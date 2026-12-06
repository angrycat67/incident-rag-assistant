import asyncio
import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool

from app import config
from app.ingestion.indexer import build_index
from app.reasoning.escalation import compile_report, render_markdown
from app.reasoning.llm_client import InferenceUnavailable, StructuredLLM
from app.reasoning.tree_generator import generate_tree, retain_decisions
from app.retrieval.conflict_detector import detect_conflicts
from app.retrieval.hybrid_search import HybridSearch
from app.schemas import (ChunkPayload, EscalationRequest, FeedbackRequest, IncidentContext,
                         InvestigateRequest, InvestigationNode, WorkspaceState)

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)


@dataclass
class Session:
    state: WorkspaceState
    sources: dict[str, ChunkPayload]
    rejected_vectors: list[list[float]] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


sessions: dict[str, Session] = {}
_engine_lock = Lock()
_ingest_lock = asyncio.Lock()


@lru_cache(maxsize=1)
def _engine() -> HybridSearch:
    return HybridSearch(mode=config.MODE, data_dir=config.DATA_DIR, qdrant_url=config.QDRANT_URL,
                        collection=config.COLLECTION, half_life_days=config.HALF_LIFE_DAYS,
                        fallback_threshold=config.FALLBACK_THRESHOLD)


def engine() -> HybridSearch:
    with _engine_lock:
        return _engine()


@lru_cache(maxsize=1)
def service_map() -> list[dict]:
    return json.loads((config.DATA_DIR / "service_map.json").read_text(encoding="utf-8"))["nodes"]


def lookup(session_id: str) -> Session:
    session = sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "This investigation is unavailable. Start a new investigation.")
    return session


def investigate(session_id: str, request: InvestigateRequest, prior: list[InvestigationNode],
                rejected_vectors: list[list[float]]) -> tuple[WorkspaceState, dict[str, ChunkPayload]]:
    retriever = engine()
    topology = retriever.graph.context(request.service)
    context = IncidentContext(**topology, symptoms=request.symptoms, logs=request.logs)
    result = retriever.search(request.service, request.symptoms, request.logs, rejected_vectors)
    llm = StructuredLLM() if config.MODE == "live" else None
    alerts = detect_conflicts(result.chunks, llm)
    # The case viewer keeps its top five. Branch generation also sees best distinct alternatives.
    ranked = {case.doc_id: case for case in [*result.cases, *result.branch_cases]}
    branches = generate_tree(context, list(ranked.values()), result.chunks, alerts, prior, llm)
    tree = retain_decisions(branches, prior)
    cross_env = result.cross_env_fallback_warning or any(
        citation.env == "prod" for root in tree for node in [root, *root.sub_hypotheses]
        for citation in node.citations
    )
    state = WorkspaceState(session_id=session_id, mode=config.MODE, incident_context=context,
                           comparable_cases=result.cases, conflict_alerts=alerts,
                           investigation_tree=tree,
                           cross_env_fallback_warning=cross_env, low_precedent_warning=result.low_precedent_warning)
    return state, {chunk.chunk_id: chunk for chunk in result.chunks}


async def run_investigation(*args):
    try:
        return await run_in_threadpool(investigate, *args)
    except InferenceUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        logger.exception("Investigation failed")
        detail = ("Check the Qdrant index, embedding models and Ollama service." if config.MODE == "live"
                  else "Check that the synthetic corpus and service map are installed.")
        raise HTTPException(503, "Investigation unavailable. " + detail) from exc


@router.get("/health")
async def health():
    return {"status": "ok", "mode": config.MODE,
            "model": config.OLLAMA_MODEL if config.MODE == "live" else None}


@router.get("/services")
async def services():
    return {"services": service_map()}


@router.post("/ingest")
async def ingest():
    """Publish the configured local corpus. A running investigation keeps its own sources."""
    if config.MODE != "live":
        raise HTTPException(409, "Index ingestion is available in live mode.")
    if _ingest_lock.locked():
        raise HTTPException(409, "An index build is already running.")
    async with _ingest_lock:
        try:
            count = await run_in_threadpool(build_index, config.DATA_DIR, config.QDRANT_URL, config.COLLECTION)
        except Exception as exc:
            logger.exception("Index build failed")
            raise HTTPException(503, "Index build failed. Check Qdrant, model availability, and the corpus.") from exc
        return {"collection": config.COLLECTION, "indexed_chunks": count}


@router.post("/investigate", response_model=WorkspaceState)
async def start(request: InvestigateRequest):
    if not any(n["service"] == request.service for n in service_map()):
        raise HTTPException(422, "Select a service from the sandbox service map.")
    session_id = uuid4().hex
    state, sources = await run_investigation(session_id, request, [], [])
    sessions[session_id] = Session(state=state, sources=sources)
    return state


@router.get("/sessions/{session_id}", response_model=WorkspaceState)
async def restore(session_id: str):
    return lookup(session_id).state


@router.get("/sessions/{session_id}/sources/{chunk_id}", response_model=ChunkPayload)
async def source(session_id: str, chunk_id: str):
    chunk = lookup(session_id).sources.get(chunk_id)
    if chunk is None:
        raise HTTPException(404, "This chunk was not retrieved for this investigation.")
    return chunk


@router.post("/feedback", response_model=WorkspaceState)
async def feedback(request: FeedbackRequest):
    session = lookup(request.session_id)
    async with session.lock:
        old = session.state
        prior = [node.model_copy(deep=True) for node in old.investigation_tree]
        node = next((n for root in prior for n in [root, *root.sub_hypotheses]
                     if n.node_id == request.node_id), None)
        if node is None:
            raise HTTPException(409, "This branch changed. Reload the investigation to review its current checks.")
        if node.status != "pending":
            if (node.status, node.operator_notes, node.pasted_output) == (
                request.decision, request.operator_notes, request.pasted_output
            ):
                return old
            raise HTTPException(409, "This check already has a recorded decision.")
        node.status = request.decision
        node.operator_notes = request.operator_notes
        node.pasted_output = request.pasted_output
        vectors = list(session.rejected_vectors)
        if request.decision == "ruled_out":
            try:
                vectors.append(await run_in_threadpool(engine().embed, f"{node.root_cause_class} {node.hypothesis}"))
            except Exception as exc:
                logger.exception("Could not embed feedback")
                raise HTTPException(503, "Could not score this decision. Your previous investigation is available.") from exc
        state, sources = await run_investigation(old.session_id, old.incident_context, prior, vectors)
        session.sources.update(sources)
        session.rejected_vectors = vectors
        session.state = state
        return state


@router.post("/escalate")
async def escalate(request: EscalationRequest):
    state = lookup(request.session_id).state
    suffix = "md" if request.format == "markdown" else "json"
    headers = {"Content-Disposition": f'attachment; filename="incident-{state.session_id[:8]}.{suffix}"'}
    if request.format == "json":
        return JSONResponse(compile_report(state), headers=headers)
    return PlainTextResponse(render_markdown(state), media_type="text/markdown", headers=headers)
