import json
import time
from pathlib import Path

from evals.faithfulness import judge_faithfulness

ROOT = Path(__file__).resolve().parent.parent
ITEMS = json.loads(
    (Path(__file__).parent / "faithfulness_calibration.json").read_text(
        encoding="utf-8"
    )
)
PAUSE_SECONDS = 5


def load_context(slugs: list[str]) -> str:
    return "\n\n".join(
        (ROOT / f"{slug}.md").read_text(encoding="utf-8") for slug in slugs
    )


def main() -> None:
    agree = 0
    too_strict = []
    too_lenient = []
    for item in ITEMS:
        verdict = judge_faithfulness(
            item["question"],
            load_context(item["context"]),
            item["answer"],
            "\n\n".join(item.get("order_records", [])),
        )
        if verdict.faithful == item["faithful"]:
            agree += 1
        elif item["faithful"]:
            too_strict.append((item["id"], verdict.unsupported_claims))
        else:
            too_lenient.append((item["id"], item["note"]))
        time.sleep(PAUSE_SECONDS)

    print(f"Agreement with human labels: {agree}/{len(ITEMS)}")
    print(f"\nJudge failed answers a human passed ({len(too_strict)}):")
    for item_id, claims in too_strict:
        print(f"  {item_id}: {claims}")
    print(f"\nJudge passed answers a human failed ({len(too_lenient)}):")
    for item_id, note in too_lenient:
        print(f"  {item_id}: {note}")


if __name__ == "__main__":
    main()
