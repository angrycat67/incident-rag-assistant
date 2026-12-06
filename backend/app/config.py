import os
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
MODE = os.getenv("RAG_MODE", "demo").lower()
if MODE not in {"demo", "live"}:
    raise ValueError("RAG_MODE must be demo or live")

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
COLLECTION = os.getenv("QDRANT_COLLECTION", "incident_chunks")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
HALF_LIFE_DAYS = float(os.getenv("RECENCY_HALF_LIFE_DAYS", "90"))
FALLBACK_THRESHOLD = float(os.getenv("FALLBACK_THRESHOLD", "0.2"))
