"""Build a complete hybrid index, then publish it with an atomic Qdrant alias swap."""

import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.ingestion.chunker import load_chunks
from app.config import COLLECTION


DENSE_MODEL = "BAAI/bge-base-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"
RERANKER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data"
DEFAULT_COLLECTION = COLLECTION


def configure_model_cache() -> None:
    cache = DEFAULT_DATA.parents[1] / ".model-cache"
    os.environ.setdefault("FASTEMBED_CACHE_PATH", str(cache))
    os.environ.setdefault("HF_HOME", str(cache / "huggingface"))


def build_index(data_dir: Path, url: str, collection: str) -> int:
    configure_model_cache()
    from qdrant_client import QdrantClient, models

    chunks = load_chunks(data_dir / "synthetic_corpus")
    client = QdrantClient(url=url, timeout=120)
    build = f"{collection}_build_{uuid4().hex}"
    try:
        client.create_collection(
            collection_name=build,
            vectors_config={"dense": models.VectorParams(size=768, distance=models.Distance.COSINE)},
            sparse_vectors_config={"sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        for field in ("env", "service", "lifecycle_status", "doc_id", "supersedes_doc_id"):
            client.create_payload_index(build, field, field_schema=models.PayloadSchemaType.KEYWORD, wait=True)
        for offset in range(0, len(chunks), 32):
            batch = chunks[offset:offset + 32]
            client.upsert(build, points=[
                models.PointStruct(
                    id=str(uuid5(NAMESPACE_URL, chunk.chunk_id)),
                    vector={
                        "dense": models.Document(text=chunk.child_text, model=DENSE_MODEL),
                        "sparse": models.Document(text=chunk.child_text, model=SPARSE_MODEL),
                    },
                    payload=chunk.model_dump(mode="json"),
                ) for chunk in batch
            ], wait=True)
        if client.count(build, exact=True).count != len(chunks):
            raise RuntimeError("Indexed chunk count differs from the corpus; index not published.")
        previous = next((alias.collection_name for alias in client.get_aliases().aliases if alias.alias_name == collection), None)
        operations = []
        if previous:
            operations.append(models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=collection)))
        operations.append(models.CreateAliasOperation(create_alias=models.CreateAlias(collection_name=build, alias_name=collection)))
        client.update_collection_aliases(change_aliases_operations=operations)
        if previous and previous.startswith(f"{collection}_build_") and not client.get_collection_aliases(previous).aliases:
            client.delete_collection(previous)
    finally:
        # A failed build never changes the existing searchable index.
        # A build may already be published if the alias update response was lost.
        try:
            if client.collection_exists(build) and not client.get_collection_aliases(build).aliases:
                client.delete_collection(build)
        finally:
            client.close()
    return len(chunks)
