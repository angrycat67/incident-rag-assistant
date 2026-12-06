import logging
from collections.abc import Iterable

from app.retrieval.scoring import age_days
from app.schemas import ChunkPayload, Citation

logger = logging.getLogger(__name__)


def excerpt(chunk: ChunkPayload) -> str:
    text = chunk.child_text
    if text.startswith("[DOC:") and "]" in text:
        text = text.split("]", 1)[1]
    return text.strip()[:420]


def grounded_citations(ids: Iterable[str], sources: dict[str, ChunkPayload]) -> list[Citation]:
    citations = []
    for chunk_id in dict.fromkeys(ids):
        chunk = sources.get(chunk_id)
        if chunk is None:
            logger.warning("Dropped ungrounded citation %r", chunk_id)
            continue
        citations.append(Citation(chunk_id=chunk_id, doc_id=chunk.doc_id, title=chunk.title,
                                  excerpt=excerpt(chunk), env=chunk.env, last_updated=chunk.last_updated,
                                  lifecycle_status=chunk.lifecycle_status,
                                  is_stale_runbook=chunk.doc_type == "runbook" and age_days(chunk.last_updated) > 540))
    return citations
