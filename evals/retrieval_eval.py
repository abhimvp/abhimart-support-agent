import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from app.db import SessionLocal
from app.knowledge_service import (
    best_chunk_per_article,
    nearest_chunks,
)
from app.llm import get_embeddings
from sqlalchemy import func, select
from app.models import HelpChunk

# Enough chunks that, after keeping one per article, at least 5 articles remain.
CHUNKS_TO_FETCH = 50
CASES = json.loads(
    (Path(__file__).parent / "retrieval_cases.json").read_text(encoding="utf-8")
)
K_VALUES = [1, 3, 5]


def score(relevant: set[str], ranked: list[str], k: int) -> dict[str, float]:
    top = ranked[:k]
    found = [slug for slug in top if slug in relevant]
    first = next((i for i, slug in enumerate(ranked, 1) if slug in relevant), None)
    return {
        "hit": float(bool(found)),
        "recall": len(found) / len(relevant),
        "precision": len(found) / k,
        "mrr": 1 / first if first and first <= k else 0.0,
    }


def main() -> None:
    vectors = get_embeddings().embed_documents(
        [case["question"] for case in CASES], task_type="RETRIEVAL_QUERY"
    )
    with SessionLocal() as session:
        chunk_count = session.scalar(select(func.count()).select_from(HelpChunk))
        results = [
            best_chunk_per_article(
                nearest_chunks(session, vector, CHUNKS_TO_FETCH), max(K_VALUES)
            )
            for vector in vectors
        ]
    print(f"Searching {chunk_count} chunks\n")

    answerable = [
        (case, found) for case, found in zip(CASES, results) if case["relevant"]
    ]
    unanswerable = [
        (case, found) for case, found in zip(CASES, results) if not case["relevant"]
    ]

    print(f"{len(answerable)} answerable questions, {len(unanswerable)} unanswerable\n")
    print("k  hit rate  recall  precision  MRR")
    for k in K_VALUES:
        scores = [
            score(set(case["relevant"]), [r.slug for r in found], k)
            for case, found in answerable
        ]
        print(
            f"{k}  {mean(s['hit'] for s in scores):.2f}      {mean(s['recall'] for s in scores):.2f}"
            f"    {mean(s['precision'] for s in scores):.2f}       {mean(s['mrr'] for s in scores):.2f}"
        )

    # The agent receives each matched chunk's section, not the chunk itself.
    words = [sum(len(r.section.split()) for r in found[:3]) for found in results]
    print(
        f"\nWords sent to the agent at k=3: average {mean(words):.0f}, max {max(words)}"
    )

    print("\nHit rate at k=3 by question type")
    by_type = defaultdict(list)
    for case, found in answerable:
        by_type[case["type"]].append(
            score(set(case["relevant"]), [r.slug for r in found], 3)["hit"]
        )
    for question_type, hits in by_type.items():
        print(f"  {question_type}: {sum(hits):.0f}/{len(hits)}")

    print("\nMisses at k=3")
    for case, found in answerable:
        top = [r.slug for r in found[:3]]
        missing = [slug for slug in case["relevant"] if slug not in top]
        if missing:
            print(f"  {case['question']}\n    wanted {missing}, got {top}")

    print("\nClosest distance: correct matches vs unanswerable questions")
    correct = [
        found[0].distance
        for case, found in answerable
        if found[0].slug in case["relevant"]
    ]
    if correct:
        print(f"  correct top results: {min(correct):.3f} to {max(correct):.3f}")
    for case, found in unanswerable:
        print(
            f"  '{case['question']}': closest {found[0].slug} at {found[0].distance:.3f}"
        )


if __name__ == "__main__":
    main()
