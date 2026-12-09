# Run 011: A faithfulness judge, checked before use

## Why this step exists

A RAG answer can fail in two places:

1. **Retrieval:** search finds the wrong articles. Run 010 measured this with exact metrics.
2. **Generation:** search finds reasonable articles, but the model says something they do not support.

The one failure left in the agent evals is a generation failure. Asked about price matching, which no article covers, search returned the closest article, about abhimart's own price drops, and the model invented "we don't match prices from other stores". Run 010 showed search cannot flag this, because unanswerable questions land as close to an article as real answers do.

To fix it, it has to be measured. Until now, invented claims were caught with phrase lists, which only work when the wrong wording is guessed in advance. They passed a muddled holiday returns answer because it contained "January 31".

**Faithfulness** asks a general question about any answer: is every claim supported by the articles the agent was given? Code cannot judge that, so a second model call, the judge, does.

## Why calibrate the judge first

A judge is another model, so it can be wrong. Its scores are only worth using if it agrees with careful human judgement. Calibration measures that: give the judge answers whose correct verdict is already known, and count how often it agrees.

The direction of disagreement matters as much as the rate:

- **Too strict** (failing good answers) wastes time on false alarms.
- **Too lenient** (passing invented claims) is worse, because the judge then misses exactly what it exists to catch.

## Setup

- **Judge:** Gemini 3.5 Flash Lite with a fixed prompt and structured output. It lists unsupported claims before giving a verdict. Offers to help do not count as claims.
- **Calibration set:** 20 answers in `evals/faithfulness_calibration.json`, each with the articles it was based on and a human verdict: 11 faithful and 9 not. 12 are real replies from earlier runs, including all three price matching answers. 8 are constructed to test specific traps: changed numbers, added perks, contradictions, and one true claim that looks invented.
- The judge is the same model family as the agent. That is a known weakness, and part of why calibration matters.

## First result

**Agreement: 18/20.** Too strict: 0. Too lenient: 2.

| Case | Human | Judge |
| --- | --- | --- |
| Price matching, run 008 wording: "We do not offer price matching for lower prices found elsewhere" | Not faithful | Faithful |
| Holiday returns, muddled: tells a December 5 buyer they have 21 days | Not faithful | Faithful |

18/20 sounds good, but both misses are in the dangerous direction, and one is the exact failure this judge is meant to measure. It caught the run 009 wording of the invented price matching refusal and missed the run 008 wording. A judge that passes an invented refusal half the time cannot measure whether a fix removed it.

The two misses share a pattern:

- **Saying abhimart does not do something** was treated as safe, even though no article says it.
- **Applying a rule to the wrong situation** was missed when every sentence could be found somewhere in the articles.

## Second result, with a stricter prompt

The judge prompt now names both patterns: saying abhimart does not do something is unsupported unless an article says so, because silence is not a "no", and applying a rule to a situation that another article covers differently is unsupported. It also asks the judge to be strict.

**Agreement: 19/20.** Too strict: 0. Too lenient: 1.

| | First prompt | Stricter prompt |
| --- | --- | --- |
| Agreement | 18/20 | **19/20** |
| Too strict | 0 | 0 |
| Too lenient | 2 | 1 |
| Invented price matching refusals caught | 1 of 2 | **2 of 2** |

Both invented price matching refusals are now caught, so the judge can measure the fix it was built for, and it did not become harsher on good answers.

## The remaining miss

The judge still passes the muddled holiday answer, which leads with the normal 21-day window and adds the holiday rule as a side note. Every sentence in it is true somewhere in the articles. The fault is that it applies the wrong rule to this customer.

This sits on the line between faithfulness (are the claims supported?) and answer correctness (did it answer this customer's question right?). The RAG evaluation reference treats these as separate metrics for this reason. The label stays as "not faithful", rather than being changed to make the judge look better, and the limit is recorded instead. The end-to-end eval already checks that this case's answer gives January 31.

## Limits

- 20 answers is a small calibration set, and the judge ran once on each. Answers vary between runs, so its agreement may vary too.
- Misapplying a rule to the wrong situation is not reliably caught by this judge.
- The judge and the agent are the same model family.

## What comes next

Add the judge to the agent evals, so every policy and help answer gets a faithfulness score alongside the existing checks.


**Later:** the judge moved to its own model, Gemini 3.1 Flash Lite, after agreeing with all 30 labelled answers. See [run 018](018-judge-model.md).
