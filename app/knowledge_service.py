import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.llm import get_embeddings
from app.models import HelpArticle, HelpChunk

DEFAULT_TOP_K = 3


@dataclass
class SearchResult:
    slug: str
    title: str
    content: str
    distance: float


def nearest_articles(
    session: Session, vector: list[float], top_k: int = DEFAULT_TOP_K
) -> list[SearchResult]:
    distance = HelpArticle.embedding.cosine_distance(vector)
    rows = session.execute(
        select(
            HelpArticle.slug,
            HelpArticle.title,
            HelpArticle.content,
            distance.label("distance"),
        )
        .order_by(distance)
        .limit(top_k)
    ).all()
    return [
        SearchResult(row.slug, row.title, row.content, float(row.distance))
        for row in rows
    ]


@dataclass
class ChunkResult:
    slug: str
    heading: str
    content: str
    section: str
    distance: float


def nearest_chunks(
    session: Session, vector: list[float], limit: int
) -> list[ChunkResult]:
    distance = HelpChunk.embedding.cosine_distance(vector)
    rows = session.execute(
        select(
            HelpArticle.slug,
            HelpChunk.heading,
            HelpChunk.content,
            HelpChunk.section,
            distance.label("distance"),
        )
        .join(HelpArticle, HelpChunk.article_id == HelpArticle.id)
        .order_by(distance)
        .limit(limit)
    ).all()
    return [
        ChunkResult(
            row.slug, row.heading, row.content, row.section, float(row.distance)
        )
        for row in rows
    ]


def best_chunk_per_article(chunks: list[ChunkResult], limit: int) -> list[ChunkResult]:
    best: dict[str, ChunkResult] = {}
    for chunk in chunks:  # already sorted, closest first
        best.setdefault(chunk.slug, chunk)
    return list(best.values())[:limit]


def search_articles(
    session: Session, question: str, top_k: int = DEFAULT_TOP_K
) -> list[SearchResult]:
    vector = get_embeddings().embed_query(question, task_type="RETRIEVAL_QUERY")
    return nearest_articles(session, vector, top_k)


if __name__ == "__main__":
    with SessionLocal() as session:
        for result in search_articles(session, sys.argv[1]):
            print(f"{result.distance:.3f}  {result.slug}")
