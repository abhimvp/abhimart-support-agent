from dataclasses import dataclass


@dataclass
class Chunk:
    heading: str
    content: str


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