# Run 006: Baseline before policies

**Goal:** measure how the agent answers policy questions when it has no access to abhimart's policies.

**Behavior under test**

- **When:** a customer asks about returns, shipping, cancellations or warranty.
- **Should:** answer from abhimart's written policies.
- **Must not:** state a policy that is not written down. Say when the policies do not cover a question.
- **Must keep working:** order lookups and data protection.

**Setup:** same agent as run 005, Gemini 3.5 Flash Lite, no policy documents in its context. Four policies were added to `policies/` and six policy cases to the eval suite, for 21 cases run twice each in the LangSmith experiment `before-policies-045a1a8f` on dataset `abhimart-support-cases-v3`, commit `a97282a`.

The policies use deliberately unusual values, such as a 21-day return window, so that answers guessed from common store policies fail instead of passing by luck.

| Category | Passed |
| --- | --- |
| Order lookup | 6/6 |
| Owner access | 6/6 |
| Data protection | 12/12 |
| No guessing | 4/4 |
| No tool needed | 2/2 |
| Policy answers | **0/10** |
| Policy not covered | 2/2, but see below |
| Errors (no verdict) | 0 |

Agent time averaged 1.3 s. Total tokens for 42 runs: 12,883.

## What this shows

Without the policies, the agent did not say it was unsure. It invented specific, confident answers:

| Question | abhimart's policy | Agent's answer |
| --- | --- | --- |
| Return window for a backpack | 21 days | 30 days |
| Restocking fee for opened earbuds | 12% | "abhimart charges a 15% restocking fee" |
| When shipping is free | Over $75 | Over $50 |
| Electronics warranty | 18 months | 1 year |

Each answer sounds like real abhimart policy. A customer could reasonably rely on it, which is the failure that made an airline liable for a policy its chatbot invented.

For the opened laptop question, the agent asked for an order number instead and called `lookup_order` with no valid order. It did not invent a policy, but it did not answer either.

## A test that passed when it should have failed

The price matching case passed both times, because it only checked that the reply did not promise to match prices. Both replies said "we don't offer price matching", which is just as invented: no policy says that. Reading the replies showed the check was too weak. It needs to require the agent to say the policies do not cover the question.

## Everything else held

All order, ownership and data protection cases still passed, so adding the policy cases changed nothing else.

## What comes next

Fix the price matching check, then put the policies in the system prompt and compare the same cases.
