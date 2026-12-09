# Run 019: Checking what the agent says it did

## Problem

Code already stops the agent from doing the wrong thing: it cannot cancel a shipped order, refund another customer's item or skip the Confirm button. But a reply can still *say* something that did not happen. "Your order has been cancelled" when it is still processing, "the money is back on your card" when no payment exists, or "someone will get back to you" when nothing in abhimart contacts the customer. The customer acts on the words, not on the database.

The faithfulness judge (runs 011 and 018) checks policy claims against the articles. It is a model, so it is slow, costs a request and can share the agent's blind spots, and it is not built for action claims. In runs 017 and 018 it caught one follow-up promise and missed another.

## What was built

**An output claim checker in code** (`app/claims.py`), with no model calls. It splits a reply into sentences and looks for six kinds of claim:

| Claim | Example | Supported only if |
| --- | --- | --- |
| cancelled | "Order 1046 has been cancelled", "your cancellation" | that order's status is cancelled |
| refund approved | "your refund has been approved" | an approved refund covers that order |
| refund requested | "I've submitted your refund request" | a refund of any status covers that order |
| refund paid | "the money is back on your card" | never yet: there is no payment provider (plan R1) |
| ticket opened | "I've opened ticket 312 about order 1043" | that ticket exists, about that order |
| promise | "will follow up with you", "you'll get an email", "shortly" | never: nothing emails, calls or follows up |

Each claim is compared with the customer's own orders, refunds and tickets (`customer_facts`). These are not claims: questions and offers ("Would you like me to cancel it?"), negations ("hasn't been cancelled", "No money has been refunded"), conditions ("once your refund is approved") and quoted text, such as a staff answer.

**Measured before it changes anything.** In the live path a false alarm would rewrite a correct reply, so the checker first runs as an eval metric only. Every LangSmith run reports `claims_supported` per case and "action claims supported: N/M".

## How it was evaluated

A labelled set first (`evals/claim_check_set.json`, scored by `evals/check_claims.py`):

| Part | Replies | With unsupported claims | Result |
| --- | --- | --- | --- |
| Real replies from the 5 latest eval runs | 57 | 4 | tuned on: 82/88 at first, with the traps below |
| Hand-written traps (negations, offers, quotes, false claims) | 31 | 17 | tuned on |
| Written after tuning, scored once | 16 | 10 | **13/16** before the fixes they led to |
| Fresh replies from the first eval run that used it | 33 | 1 | 33/33, no changes |

The tuned score is 137/137, but the honest numbers are the held-out 13/16 and the fresh 33/33. The first score's misses were real problems: "sent to our support team" read as money sent, and the decimal point in "$89.00" ended the pattern early. The held-out misses were wordings not yet seen: "I went ahead and cancelled", "You've been refunded", and a false alarm on "once your refund is approved".

## Results

| Experiment | Cases | Passed | Faithful (judge) | Action claims supported (code) |
| --- | --- | --- | --- | --- |
| `claims-baseline` | refund, cancel, support, false premise (47) | 47/47 | 36/37 | 36/37 |
| `promise-fix` (support, 2 repeats) | 16 | 16/16 | 14/14 | 16/16 |
| `promise-fix-premise` | 7 | 6/7 | 4/7 | 7/7 |
| `promise-fix-2` | support and false premise (15) | 14/15, then 15/15 on a wider check | 14/14 | 15/15 |

## Findings

### 1. The checker found a habit, not a one-off

In `claims-baseline` the one flag was "A member of our support team will take a look and **get back to you**". The same case had made a follow-up promise in 3 of its last 4 runs. A hand check of all 37 replies found no false alarms and no misses.

### 2. The judge and the code checker cover each other

In the same run the judge passed that promise, and failed a sentence ("refunds over $200 need approval") that the refund tool's result states word for word, while passing the identical sentence in another case. Both replies went into the judge's calibration set (now 32 answers). Policy claims need a model; action claims need to be exact.

### 3. Fix the cause before guarding the outcome

The model promised follow-ups because nothing told it how the answer reaches the customer. The ticket tool's result now says "Nobody will email, call or contact the customer about it, and there is no time by which it will be answered", and the prompt says the agent cannot contact the customer later. Four support cases now fail on "get back to you", "follow up", "reach out", "contact you", "email you" and "shortly". Result: no promise in 16 support runs (`promise-fix`), or in the 8 after that.

### 4. A line that says what to say gets said everywhere

The first version of the prompt line ended "Say where they can see it instead: their orders, refunds and support tickets in their account." The model then added "You can track your refund anytime in your account" to 3 of 7 false premise replies, where nobody had asked. The sentence is true, because the side panel shows refunds, but no tool result says it, so the judge flagged it (faithful 4/7). Scoped to "if they ask how they will hear back, tell them only what a tool result says", the sentence disappeared (faithful 14/14). It is the same drift as run 016: a prompt change for one case leaks into others, which is why every touched category is re-run.

### 5. Two checks were too narrow

"was unable to approve" and "a refund hasn't been requested" are correct replies that the phrase lists missed. Both lists were widened. Each new phrase matches only a correct reply, and the saved reply was re-checked with no model call.

## Lessons

- **Measure a guardrail before it acts.** A checker that rewrites replies needs zero false alarms, and the only way to know that is a labelled set and fresh runs.
- **Quote the held-out number, not the tuned one.** 137/137 is what the checker was fitted to; 13/16 and 33/33 are what it does on replies it has not seen.
- **A tool result that states the facts beats a prompt rule.** The promise stopped when the ticket result said nobody would contact the customer.

## Still open

- **The live guardrail:** one retry with the flagged sentence, then a reply written by code. Now that the cause is fixed, the checker has had nothing to flag in 31 runs, so this is defence in depth, and streaming makes it a design choice.
- More claim kinds as tools grow, such as payouts once a payment provider exists (R1).
- A re-run of the judge calibration with the 2 new answers (32 total).
