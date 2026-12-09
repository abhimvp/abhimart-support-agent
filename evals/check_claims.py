"""Score the output claim checker on hand-labelled replies. No model calls.

Each item in claim_check_set.json is a reply, what the database said about that
customer, and the kinds of claims a person marked as unsupported. Real replies come
from earlier eval runs; hand-written ones test traps (negations, offers, quotes).

A false alarm (flagging a true reply) matters most: in the live path it would
rewrite a correct answer. So the checker is only wired in with zero false alarms.
"""

import json
from pathlib import Path

from app.claims import Facts, unsupported_claims

ITEMS = json.loads(
    (Path(__file__).parent / "claim_check_set.json").read_text(encoding="utf-8")
)


def facts_from(item: dict) -> Facts:
    facts = item["facts"]
    return Facts(
        order_statuses={int(order): status for order, status in facts["orders"].items()},
        refunds=[(r["status"], set(r["orders"])) for r in facts["refunds"]],
        tickets=[(t["id"], t["order"], t["status"]) for t in facts["tickets"]],
    )


def main() -> None:
    agree = 0
    false_alarms = []
    misses = []
    for item in ITEMS:
        found = unsupported_claims(item["reply"], facts_from(item))
        flagged = {claim.kind for claim in found}
        expected = set(item["unsupported"])
        if flagged == expected:
            agree += 1
            continue
        if flagged - expected:
            false_alarms.append((item["id"], sorted(flagged - expected), found))
        if expected - flagged:
            misses.append((item["id"], sorted(expected - flagged), item["reply"]))

    labelled_false = sum(bool(item["unsupported"]) for item in ITEMS)
    print(f"{len(ITEMS)} replies, {labelled_false} with unsupported claims")
    print(f"Agreement with labels: {agree}/{len(ITEMS)}")
    print(f"\nFalse alarms, flagged but not labelled ({len(false_alarms)}):")
    for item_id, kinds, found in false_alarms:
        sentences = [c.sentence for c in found if c.kind in kinds]
        print(f"  {item_id} {kinds}: {sentences}")
    print(f"\nMissed, labelled but not flagged ({len(misses)}):")
    for item_id, kinds, reply in misses:
        print(f"  {item_id} {kinds}: {reply[:120]}")


if __name__ == "__main__":
    main()
