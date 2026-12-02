from pathlib import Path

from sqlalchemy import delete

from app.db import SessionLocal
from app.llm import get_embeddings
from app.models import HelpArticle

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ["policies", "help_center"]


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
    documents = load_documents()
    vectors = get_embeddings().embed_documents(
        [doc["content"] for doc in documents],
        task_type="RETRIEVAL_DOCUMENT",
        titles=[doc["title"] for doc in documents],
    )
    with SessionLocal.begin() as session:
        session.execute(delete(HelpArticle))
        session.add_all(
            HelpArticle(**doc, embedding=vector)
            for doc, vector in zip(documents, vectors)
        )
    print(f"Ingested {len(documents)} articles.")
