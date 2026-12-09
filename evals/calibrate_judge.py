"""Compare the judge with the human labels in faithfulness_calibration.json.

A model may judge the evals only after it agrees with the labels here. Pick the
model with JUDGE_MODEL, e.g. JUDGE_MODEL=gemma-4-31b-it.
"""

import json
from pathlib import Path

from langchain_google_genai.chat_models import GoogleAPIError

from app.config import settings
from evals.faithfulness import JudgeReplyNotJson, judge_faithfulness

ROOT = Path(__file__).resolve().parent.parent
ITEMS = json.loads(
    (Path(__file__).parent / "faithfulness_calibration.json").read_text(
        encoding="utf-8"
    )
)


def load_context(slugs: list[str]) -> str:
    return "\n\n".join(
        (ROOT / f"{slug}.md").read_text(encoding="utf-8") for slug in slugs
    )


def main() -> None:
    print(f"Judge model: {settings.judge_model}, {len(ITEMS)} labelled answers")
    agree = 0
    too_strict = []
    too_lenient = []
    no_verdict = []
    for item in ITEMS:
        try:
            verdict = judge_faithfulness(
                item["question"],
                load_context(item["context"]),
                item["answer"],
                "\n\n".join(item.get("order_records", [])),
            )
        except JudgeReplyNotJson as error:
            no_verdict.append((item["id"], f"not JSON: {error}"))
            print(f"  {item['id']}: no verdict (not JSON)", flush=True)
            continue
        except GoogleAPIError as error:
            # e.g. a 504 timeout on the model's side: note it and keep going
            no_verdict.append((item["id"], f"call failed: {str(error)[:120]}"))
            print(f"  {item['id']}: no verdict (call failed)", flush=True)
            continue
        matches = verdict.faithful == item["faithful"]
        print(f"  {item['id']}: {'agree' if matches else 'DISAGREE'}", flush=True)
        if matches:
            agree += 1
        elif item["faithful"]:
            too_strict.append((item["id"], verdict.unsupported_claims))
        else:
            too_lenient.append((item["id"], item["note"]))

    print(f"\nAgreement with human labels: {agree}/{len(ITEMS)}")
    print(f"\nJudge failed answers a human passed ({len(too_strict)}):")
    for item_id, claims in too_strict:
        print(f"  {item_id}: {claims}")
    print(f"\nJudge passed answers a human failed ({len(too_lenient)}):")
    for item_id, note in too_lenient:
        print(f"  {item_id}: {note}")
    if no_verdict:
        print(f"\nNo verdict, not counted either way ({len(no_verdict)}):")
        for item_id, text in no_verdict:
            print(f"  {item_id}: {text}")


if __name__ == "__main__":
    main()
