import argparse
import time
from functools import partial
from pathlib import Path

from sqlalchemy import delete

from app.chunking import by_heading, fixed_size, small_to_big, whole_document
from app.db import SessionLocal
from app.llm import get_embeddings
from app.models import HelpArticle, HelpChunk

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ["policies", "help_center"]
STRATEGIES = {
    "whole": whole_document,
    "heading": by_heading,
    "fixed120": partial(fixed_size, size=120, overlap=30),
    "fixed40": partial(fixed_size, size=40, overlap=10),
    "small_to_big": small_to_big,
}
# The free tier allows 100 embedded texts per minute, counted per text, not per call.
EMBED_BATCH_SIZE = 90


def embed_in_batches(texts: list[str], titles: list[str]) -> list[list[float]]:
    embeddings = get_embeddings()
    vectors = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        if start:
            time.sleep(60)
        vectors += embeddings.embed_documents(
            texts[start : start + EMBED_BATCH_SIZE],
            task_type="RETRIEVAL_DOCUMENT",
            titles=titles[start : start + EMBED_BATCH_SIZE],
        )
    return vectors


def load_documents() -> list[dict[str, str]]:
    documents = []
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).glob("*.md")):
            content = path.read_text(encoding="utf-8")
            title = content.splitlines()[0].removeprefix("# ").strip()
            documents.append(
                {"slug": f"{folder}/{path.stem}", "title": title, "content": content}
            )
    return documents


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Embed and store the help articles.")
    parser.add_argument("--strategy", choices=STRATEGIES, default="whole")
    args = parser.parse_args()

    documents = load_documents()
    split = STRATEGIES[args.strategy]
    chunks = [
        (doc, position, chunk)
        for doc in documents
        for position, chunk in enumerate(split(doc["content"]))
    ]

    texts = [doc["content"] for doc in documents] + [
        chunk.content for _, _, chunk in chunks
    ]
    titles = [doc["title"] for doc in documents] + [
        f"{doc['title']} - {chunk.heading}" if chunk.heading else doc["title"]
        for doc, _, chunk in chunks
    ]
    vectors = embed_in_batches(texts, titles)
    # Article embeddings are still used by search until it moves to chunks.
    article_vectors = vectors[: len(documents)]
    chunk_vectors = vectors[len(documents) :]

    articles = {
        doc["slug"]: HelpArticle(**doc, embedding=vector)
        for doc, vector in zip(documents, article_vectors)
    }
    for (doc, position, chunk), vector in zip(chunks, chunk_vectors):
        articles[doc["slug"]].chunks.append(
            HelpChunk(
                position=position,
                heading=chunk.heading,
                content=chunk.content,
                section=chunk.section or chunk.content,
                embedding=vector,
            )
        )

    with SessionLocal.begin() as session:
        session.execute(delete(HelpArticle))
        session.add_all(articles.values())
    print(
        f"Ingested {len(documents)} articles as {len(chunks)} chunks ({args.strategy})."
    )
