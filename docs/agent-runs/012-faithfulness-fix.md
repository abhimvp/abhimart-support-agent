# Run 012: Fixing invented policy claims, measured by the judge

**Problem:** asked about price matching, which no article covers, the agent kept inventing "we don't match prices from other stores" and offering the price adjustment rule as the answer. Runs 008 and 009 showed this, run 010 showed search cannot flag it, and run 011 built a judge that can.

## Before: the judge on real agent answers

The calibrated faithfulness judge from run 011 was added to the agent evals. It scores every answer that used `search_help_center`, against the exact articles that search returned in that run.

Experiment `faithfulness-before-54c36e9c`, commit `7151101`, each case once:

- **Faithful: 11/12.** The one unfaithful answer was price matching, with the unsupported claim "We don't price match lower prices found at other stores".
- Every other category passed as in run 009.
- Each reply and its retrieved articles were also read by hand. The judge's verdicts matched a human reading in all 12.

## The change

The system prompt now explains that search always returns the closest articles even when none answers the question, and that when no article directly answers it, the agent should:

- say it does not have that information and offer to pass it to the support team,
- not say abhimart does not do something just because no article mentions it,
- not answer with a related policy as if it were the answer.

Each rule matches a measured failure. Nothing else changed.

## After

Experiment `faithfulness-after-c7de750e`, commit `074b451`, each case once, plus `price-match-repeat-56b422c4` running price matching three more times.

| | Before | After |
| --- | --- | --- |
| Faithful | 11/12 | **12/12** |
| Price matching | 0/1 | **4/4** (1 + 3 repeats) |
| All other categories | 26/26 | 26/26 |
| **Overall** | **26/27** | **27/27** |

All four price matching replies now read like: "I do not have that information about price matching other stores. Would you like me to pass your question to our support team?" The price adjustment article was retrieved first every time, and the agent no longer presented it as the answer.

## Checking for over-correction

A stricter prompt can make an agent refuse questions it can answer. Every reply was read: only the price matching question admitted a gap. The 11 answerable policy and help questions were all answered with the correct values.

Replies also became shorter and closer to the articles. The warranty answer no longer offers to connect the customer to a human team, which removes one of the empty promises noted in runs 007 and 009.

## Limits

- One question exercises this failure. The fix should be tested on more unanswerable questions, such as the store pickup and gift wrapping questions from the retrieval evals.
- The support team offer remains, and no handoff exists yet.
- The judge's tokens are included in LangSmith's totals since run 012's before experiment, so token counts are not comparable with runs 009 and earlier.

## What this completes

RAG is now measured at all three layers: retrieval with exact metrics (run 010), generation with a calibrated judge (runs 011 and 012), and end-to-end answers (the agent evals). The remaining failure was traced to generation, fixed with a prompt change aimed at the measured causes, and confirmed by both the judge and the end-to-end checks.
