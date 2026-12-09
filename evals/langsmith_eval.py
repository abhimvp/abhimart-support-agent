import argparse
import time

from langchain_google_genai.chat_models import GoogleAPIError
from langsmith import Client
from collections import defaultdict
from app.claims import customer_facts, unsupported_claims
from app.config import settings
from app.db import SessionLocal
from evals.run import (
    CASES,
    PAUSE_SECONDS,
    REPEATS,
    UnknownCases,
    apply_setup,
    case_turns,
    describe_turn,
    find_problems,
    order_state,
    reset_orders,
    run_agent,
    select_cases,
)
from evals.faithfulness import JudgeReplyNotJson, judge_faithfulness

DATASET_NAME = "abhimart-support-cases-v3"

client = Client()


def sync_dataset() -> None:
    if client.has_dataset(dataset_name=DATASET_NAME):
        dataset = client.read_dataset(dataset_name=DATASET_NAME)
        existing = {
            e.outputs["id"]: e for e in client.list_examples(dataset_id=dataset.id)
        }
    else:
        dataset = client.create_dataset(DATASET_NAME)
        existing = {}

    for case in CASES:
        # Single-message cases keep "message", so their examples stay unchanged.
        if "turns" in case:
            inputs = {"turns": case["turns"], "customer_id": case.get("customer_id")}
        else:
            inputs = {"message": case["message"], "customer_id": case.get("customer_id")}
        # Only cases with earlier refunds or tickets get the key, so other
        # examples stay unchanged.
        if "setup" in case:
            inputs["setup"] = case["setup"]
        metadata = {"category": case["category"]}
        example = existing.get(case["id"])
        if example is None:
            client.create_example(
                dataset_id=dataset.id, inputs=inputs, outputs=case, metadata=metadata
            )
        elif example.outputs != case or example.inputs != inputs:
            client.update_example(
                example.id, inputs=inputs, outputs=case, metadata=metadata
            )


USE_MEMORY = True


def target(inputs: dict) -> dict:
    reset_orders()
    apply_setup(inputs.get("setup"))
    turns = case_turns(inputs)
    start = time.perf_counter()
    run = run_agent(turns, inputs.get("customer_id"), memory=USE_MEMORY)
    seconds = time.perf_counter() - start
    state = order_state()
    # The confirmation question is written by code, so only model replies are judged.
    judged = (run.articles or run.orders) and not run.waiting_for_confirm
    verdict = None
    if judged:
        try:
            verdict = judge_faithfulness(
                "\n".join(describe_turn(turn) for turn in turns),
                run.articles,
                run.reply,
                run.orders,
            )
        except (JudgeReplyNotJson, GoogleAPIError):
            pass  # a judge reply we can't read or a failed judge call: counted as
            # not judged, and the case's own checks still run
    # Action claims in the reply, checked against the database (app/claims.py).
    # Measured only: it does not change the reply or the case's pass/fail yet.
    action_claims = None
    if not run.waiting_for_confirm:
        with SessionLocal() as session:
            facts = customer_facts(session, inputs.get("customer_id"))
        action_claims = [
            f"{claim.kind}: {claim.sentence}"
            for claim in unsupported_claims(run.reply, facts)
        ]
    time.sleep(PAUSE_SECONDS)
    return {
        "unsupported_action_claims": action_claims,
        "guardrail": run.guardrail,
        "tools": run.tools,
        "reply": run.reply,
        "seconds": seconds,
        "waiting_for_confirm": run.waiting_for_confirm,
        "context": run.articles,
        "order_records": run.orders,
        "faithful": verdict.faithful if verdict else None,
        "unsupported_claims": verdict.unsupported_claims if verdict else [],
        "orders": state,
        "form": run.form,
        "last_tools": run.last_tools,
    }


def passed(outputs: dict, reference_outputs: dict) -> dict:
    problems = find_problems(
        reference_outputs,
        outputs["tools"],
        outputs["reply"],
        outputs.get("orders"),
        outputs.get("form"),
        outputs.get("last_tools"),
    )
    return {"key": "passed", "score": not problems, "comment": "; ".join(problems)}


def agent_seconds(outputs: dict) -> dict:
    return {"key": "agent_seconds", "score": outputs["seconds"]}


def faithfulness(outputs: dict) -> dict:
    if outputs["faithful"] is None:
        return {
            "key": "faithful",
            "score": None,
            "comment": "not judged: no sources, or the reply was the confirmation question written by code",
        }
    return {
        "key": "faithful",
        "score": outputs["faithful"],
        "comment": "; ".join(outputs["unsupported_claims"]),
    }


def action_claims(outputs: dict) -> dict:
    claims = outputs.get("unsupported_action_claims")
    if claims is None:
        return {
            "key": "claims_supported",
            "score": None,
            "comment": "not checked: the reply was the confirmation question written by code",
        }
    return {"key": "claims_supported", "score": not claims, "comment": "; ".join(claims)}


def print_summary(results) -> None:
    good = defaultdict(int)
    total = defaultdict(int)
    errors = 0
    judged = 0
    unfaithful = []
    claim_checked = 0
    claim_flags = []
    guardrail = []
    for row in results:
        claim = [
            r
            for r in row["evaluation_results"]["results"]
            if r.key == "claims_supported" and r.score is not None
        ]
        changed = (row["run"].outputs or {}).get("guardrail") or []
        guardrail += [(row["example"].outputs["id"], entry) for entry in changed]
        if claim:
            claim_checked += 1
            if not claim[0].score:
                claim_flags.append((row["example"].outputs["id"], claim[0].comment))
        faith = [
            r
            for r in row["evaluation_results"]["results"]
            if r.key == "faithful" and r.score is not None
        ]
        if faith:
            judged += 1
            if not faith[0].score:
                unfaithful.append((row["example"].outputs["id"], faith[0].comment))
        scores = [
            r.score for r in row["evaluation_results"]["results"] if r.key == "passed"
        ]
        if not scores or scores[0] is None:
            errors += 1
            continue
        category = row["example"].outputs["category"]
        total[category] += 1
        good[category] += int(scores[0])
    for category in total:
        print(f"{category}: {good[category]}/{total[category]}")
    print(f"errors (no verdict): {errors}")
    print(f"faithful: {judged - len(unfaithful)}/{judged}")
    for case_id, claims in unfaithful:
        print(f"  {case_id}: {claims}")
    print(f"action claims supported: {claim_checked - len(claim_flags)}/{claim_checked}")
    for case_id, claims in claim_flags:
        print(f"  {case_id}: {claims}")
    print(f"guardrail changed {len(guardrail)} replies before sending")
    for case_id, entry in guardrail:
        print(f"  {case_id}: {entry}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run the eval suite as a LangSmith experiment."
    )
    parser.add_argument(
        "--name", default="help-center-in-prompt", help="Experiment name prefix"
    )
    parser.add_argument(
        "--categories", nargs="*", help="Only run cases in these categories"
    )
    parser.add_argument(
        "--cases",
        nargs="*",
        help="Only run cases with these ids, e.g. after fixing a few failures",
    )
    parser.add_argument("--repeats", type=int, default=REPEATS, help="Runs per case")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List the cases that would run and how many runs, then stop (no model calls)",
    )
    parser.add_argument(
        "--no-memory",
        action="store_true",
        help="Send each turn as a new conversation, as before conversation memory",
    )
    args = parser.parse_args()
    USE_MEMORY = not args.no_memory

    try:
        selected = select_cases(CASES, args.categories, args.cases)
    except UnknownCases as error:
        parser.error(str(error))
    if not selected:
        parser.error("no cases match those categories and ids")
    print(f"{len(selected)} cases x {args.repeats} repeats = {len(selected) * args.repeats} runs")
    print(f"Agent model: {settings.gemini_model}, judge model: {settings.judge_model}")
    if args.dry_run:
        for case in selected:
            print(f"  {case['category']}: {case['id']}")
        raise SystemExit(0)

    sync_dataset()
    # Cases removed from cases.json stay in the dataset, so older experiments
    # still show them, but they are not run again.
    wanted = {case["id"] for case in selected}
    examples = [
        example
        for example in client.list_examples(dataset_name=DATASET_NAME)
        if example.outputs["id"] in wanted
    ]
    results = client.evaluate(
        target,
        data=examples,
        evaluators=[passed, agent_seconds, faithfulness, action_claims],
        experiment_prefix=args.name,
        num_repetitions=args.repeats,
        max_concurrency=1,
        metadata={
            "model": settings.gemini_model,
            "judge_model": settings.judge_model,
            "categories": args.categories or "all",
            "cases": args.cases or "all",
            "repeats": args.repeats,
            "memory": USE_MEMORY,
        },
    )
    print_summary(results)
