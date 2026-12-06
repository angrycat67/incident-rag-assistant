"""Structure-preserving chunking of the synthetic Markdown and log corpus."""

import json
from pathlib import Path
import re
from typing import Iterator

from app.ingestion.timeline_parser import parse_timeline
from app.schemas import ChunkPayload


def _size(text: str) -> int:
    # Token approximation used for packing; indexing requires no extra tokenizer service.
    return len(re.findall(r"\w+|[^\w\s]", text))


def _atomic(text: str) -> bool:
    lines = text.lstrip().splitlines()
    return bool(lines and (lines[0].startswith(("```", "~~~", "Traceback (", "Exception in thread"))
        or any(re.match(r"^\s*(?:at \S+\(|File \"|\+?\d\d?:\d\d)", line) for line in lines)))


def _blocks(body: str) -> Iterator[str]:
    lines: list[str] = []
    fence = ""
    for line in body.splitlines():
        mark = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence:
            lines.append(line)
            if mark and mark.group(1).startswith(fence):
                yield "\n".join(lines)
                lines, fence = [], ""
        elif mark:
            if lines:
                yield "\n".join(lines)
            lines, fence = [line], mark.group(1)
        elif not line.strip() or line.startswith("## "):
            if lines:
                yield "\n".join(lines)
            lines = [line] if line.strip() else []
        else:
            lines.append(line)
    if lines:
        yield "\n".join(lines)


def _prose_parts(block: str, limit: int) -> Iterator[str]:
    if _atomic(block) or _size(block) <= limit:
        yield block
        return
    words, count = [], 0
    for word in block.split():
        tokens = _size(word)
        if words and count + tokens > limit:
            yield " ".join(words)
            words, count = [], 0
        words.append(word)
        count += tokens
    if words:
        yield " ".join(words)


def _groups(blocks: list[str], limit: int, overlap: int = 0) -> Iterator[str]:
    group: list[str] = []
    for block in blocks:
        for part in _prose_parts(block, limit):
            if group and _size("\n\n".join(group + [part])) > limit:
                yield "\n\n".join(group)
                tail: list[str] = []
                if overlap and not _atomic(group[-1]):
                    available = min(overlap, max(0, limit - _size(part)))
                    for token in reversed(group[-1].split()):
                        available -= _size(token)
                        if available < 0:
                            break
                        tail.append(token)
                group = [" ".join(reversed(tail))] if tail else []
            group.append(part)
    if group:
        yield "\n\n".join(group)


def chunk_file(path: Path) -> list[ChunkPayload]:
    raw = path.read_text(encoding="utf-8-sig")
    front = re.match(r"^---\n(.*?)\n---\n(.*)\Z", raw, re.S)
    if not front:
        raise ValueError(f"{path.name}: missing JSON front matter")
    meta = json.loads(front[1])
    body = front[2].strip()
    if not body:
        raise ValueError(f"{path.name}: empty document")
    prefix = "[DOC: {doc_id} | TYPE: {doc_type} | ENV: {env} | SERVICE: {service} | STATUS: {lifecycle_status}]".format(**meta)
    chunks: list[ChunkPayload] = []
    for parent_index, parent in enumerate(_groups(list(_blocks(body)), 1900), start=1):
        parent_id = f"{meta['doc_id']}:p{parent_index}"
        sections: list[list[str]] = []
        for block in _blocks(parent):
            if not sections or block.startswith("## "):
                sections.append([])
            sections[-1].append(block)
        index = 0
        for section in sections:
            for child in _groups(section, 350, overlap=50):
                index += 1
                chunks.append(ChunkPayload(**meta, chunk_id=f"{parent_id}:c{index}",
                    parent_id=parent_id, child_text=f"{prefix}\n{child}", parent_text=parent,
                    timeline_events=parse_timeline(parent, meta["service"])))
    return chunks


def load_chunks(corpus: Path) -> list[ChunkPayload]:
    chunks = [chunk for path in sorted(corpus.iterdir()) if path.suffix in {".md", ".log"} for chunk in chunk_file(path)]
    if not chunks:
        raise ValueError(f"No evidence documents found in {corpus}. Run scripts/generate_dataset.py.")
    if len({chunk.chunk_id for chunk in chunks}) != len(chunks):
        raise ValueError("Duplicate document or chunk ID in the corpus")
    return chunks
