"""Publish the generated corpus to the configured local Qdrant instance."""

import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingestion.indexer import DEFAULT_COLLECTION, DEFAULT_DATA, build_index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--url", default=os.getenv("QDRANT_URL", "http://localhost:6333"))
    parser.add_argument("--collection", default=os.getenv("QDRANT_COLLECTION", DEFAULT_COLLECTION))
    args = parser.parse_args()
    count = build_index(args.data_dir, args.url, args.collection)
    print(f"Published {count} chunks to {args.collection} at {args.url}")
