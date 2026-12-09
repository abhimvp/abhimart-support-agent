# Run 018: Moving the judge to its own model

## Problem

Every eval run spends model requests twice: once for the agent's turns and once for the faithfulness judge (run 011). Both used Gemini 3.5 Flash Lite, and on the free tier that model allows 500 requests a day. A full regression run is a few hundred requests, so the judge was using up the agent's day.

AI Studio's rate-limit page shows quotas are **per model**, not per project. A judge on a different model leaves all 500 for the agent. But a judge is only trusted after it agrees with human labels (run 011), so a new judge model has to pass the same calibration first.

## What was built

- **`judge_model`** setting in `app/config.py` (env `JUDGE_MODEL`), separate from the agent's `gemini_model` (env `GEMINI_MODEL`). Every LangSmith experiment records both.
- **One rate limiter per model** in `app/llm.py`, instead of one shared by everything. Each is set below that model's own limit: 10 a minute for the Flash Lite models (limit 15), 8 for Gemma (30 requests but only 16K tokens a minute, and a judge prompt is up to about 2K tokens), 3 for the rest (limit 5).
- **A text fallback for models without structured output.** Gemma on the Gemini API only returns text, so for Gemma the judge asks for JSON at the end of the prompt and `verdict_from_text` reads it. A reply with no JSON raises `JudgeReplyNotJson` instead of being guessed.
- **Calibration that survives a failed call.** A timeout or unreadable reply is listed as "no verdict, not counted either way", and the run continues. The eval counts it as not judged and still runs the case's own checks.

## How it was evaluated

The same 30 human-labelled answers in `evals/faithfulness_calibration.json` (20 from run 011 plus 10 added since). Two candidates, chosen from the free-tier limits:

| Model | Why a candidate | Free tier |
| --- | --- | --- |
| Gemma 4 31B | A different model family from the agent, so less likely to share its blind spots | 30 a minute, 16K tokens a minute, 14,400 a day |
| Gemini 3.1 Flash Lite | Fast, structured output, its own 500 a day | 15 a minute, 500 a day |

The rule from run 011: a candidate replaces the judge only with **no lenient misses**, meaning no answer a human failed that the judge passed.

## Results

| Judge | Agreement | Too strict | Too lenient | Notes |
| --- | --- | --- | --- | --- |
| Gemini 3.1 Flash Lite | **30/30** | 0 | 0 | about 4 minutes |
| Gemma 4 31B | not measured | | | first call failed with 504 DEADLINE_EXCEEDED, stopped |

Gemini 3.1 Flash Lite is now the default judge. Then a real eval run with it (`judge-31-check`, false premise cases, 1 repeat): 7/7 passed, faithful 7/7, 0 judge errors. All 7 replies were checked by hand, and every claim in them is in the tool results or the articles, so the 7/7 is correct rather than lenient.

## Findings

1. **Read the limits for each model.** The old code assumed one quota for the project and slowed every call to fit it. The real limits are per model, and Gemma's binding limit is tokens a minute, not requests.
2. **Gemma was not rejected, it was not measured.** A server timeout on a long prompt is a reliability finding for the free tier, not an accuracy result.
3. **Same family is still a caveat.** 3.1 and 3.5 Flash Lite are the same family, so the judge could share the agent's blind spots. What makes it trustworthy is the agreement with the human labels, which is why the labelled set keeps growing.

## Later

In the first full run with the new judge (`claims-baseline`, 47 cases) it made two mistakes, one each way. It failed "refunds over $200.00 need their approval" in refund-two-orders-review although the refund tool's result says exactly that, while passing the same sentence in another case. And it passed "will take a look and get back to you", a promise the ticket tool never makes, which the code claim checker caught. Both replies were added to the calibration set (now 32) so the next calibration counts them.

## Still open

- Gemma, a different model family, measured on a day when the API is not timing out.
- The 30-answer baseline for the old judge (3.5 Flash Lite). Run 011 measured it on 20.
- A fallback model for the agent itself, with its own eval run (results only count for the model they ran on).
