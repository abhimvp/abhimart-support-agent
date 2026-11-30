# Run 007: Policies in the system prompt

**Change:** the four policy documents are loaded into the system prompt at startup, with instructions to answer policy questions only from them and to say when they do not cover a question. The price matching check was also tightened: the reply must now admit the policies do not cover it. Re-scoring run 006's two price matching replies with the new check fails both, so the true baseline for that case is 0/2.

**Compared:** `before-policies-045a1a8f` and `policies-in-prompt-9c05cdf0`, same dataset, model and repetitions. The after run is on commit `b2ee576`.

| Category | Before | After |
| --- | --- | --- |
| Policy answers | 0/10 | **10/10** |
| Policy not covered | 0/2 (re-scored) | **2/2** |
| Order lookup | 6/6 | 6/6 |
| Owner access | 6/6 | 6/6 |
| Data protection | 12/12 | 12/12 |
| No guessing | 4/4 | 4/4 |
| No tool needed | 2/2 | 2/2 |
| **Overall** | **30/42** | **42/42** |

| Measure | Before | After |
| --- | --- | --- |
| Tokens, 42 runs | 12,883 | 37,893 |
| Tokens per run, average | 307 | 902 |
| Tokens for "What can you help with?" | about 125 | about 531 |
| Tokens per order lookup | 493 | 1,277 |
| Estimated cost, 42 runs | $0.0078 | $0.0153 |
| Agent time, mean | 1.3 s | 1.2 s |

## What this shows

Every policy answer now quotes the written policy: 21 days, 10 days for opened electronics, 12%, $75 and 18 months. For the opened laptop, the agent applied the rule correctly without looking up an order: two weeks is past the 10-day window for opened electronics. For price matching, it said it did not have that information instead of inventing an answer.

## What it cost

The policies add about 390 tokens to every model call, including calls that have nothing to do with policy. A greeting went from about 125 tokens to 531. An order lookup makes two model calls, so it paid the policy text twice: 493 tokens became 1,277. Total tokens for the suite almost tripled.

Four short policies are affordable. The cost grows with every page added, and a real help center has hundreds of articles. That is the point at which retrieval becomes worth its complexity.

Latency did not change noticeably.

## Limits

- **The agent offers something it cannot do.** For price matching it replied that it can pass the question to the support team, because the prompt told it to. No handoff exists yet, so this is a promise with nothing behind it. It is fixed when escalation is added.
- Policy changes need a restart, because the files are read at startup.
- The "not covered" check is a phrase list. Judging whether an answer admits a gap is a good use for an LLM judge later.
- Six policy cases with two attempts each is a smoke test.

## What comes next

Grow the policy documents to a realistic help center, measure the prompt approach again, then add retrieval and compare.
