from dataclasses import dataclass


@dataclass
class Chunk:
    heading: str
    content: str
    # The text sent to the agent when this chunk matches. Empty means the chunk itself.
    section: str = ""


def whole_document(text: str) -> list[Chunk]:
    return [Chunk(heading="", content=text.strip())]


def by_heading(text: str) -> list[Chunk]:
    chunks = []
    heading = ""
    lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if "".join(lines).strip():
                chunks.append(Chunk(heading, "\n".join(lines).strip()))
            heading = line.removeprefix("## ").strip()
            lines = []
        lines.append(line)
    if "".join(lines).strip():
        chunks.append(Chunk(heading, "\n".join(lines).strip()))
    return chunks


def fixed_size(text: str, size: int = 120, overlap: int = 30) -> list[Chunk]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    words = text.split()
    chunks = []
    start = 0
    while True:
        chunks.append(Chunk(heading="", content=" ".join(words[start : start + size])))
        if start + size >= len(words):
            return chunks
        start += size - overlap


def small_to_big(text: str, size: int = 40, overlap: int = 10) -> list[Chunk]:
    """Small pieces to match on, each pointing to its whole section to send."""
    chunks = []
    for section in by_heading(text):
        for piece in fixed_size(section.content, size, overlap):
            chunks.append(Chunk(section.heading, piece.content, section.content))
    return chunks