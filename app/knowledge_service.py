import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.llm import get_embeddings
from app.models import HelpArticle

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


def search_articles(
    session: Session, question: str, top_k: int = DEFAULT_TOP_K
) -> list[SearchResult]:
    vector = get_embeddings().embed_query(question, task_type="RETRIEVAL_QUERY")
    return nearest_articles(session, vector, top_k)


if __name__ == "__main__":
    with SessionLocal() as session:
        for result in search_articles(session, sys.argv[1]):
            print(f"{result.distance:.3f}  {result.slug}")
