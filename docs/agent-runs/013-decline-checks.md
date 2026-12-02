# Run 013: Does the agent decline only when it should?

**Problem:** run 012 fixed the price matching answer with a prompt that tells the agent to admit gaps. But only one test question had no answer in the articles, and the check for over-correction was reading replies by hand. A stricter prompt can trade invented answers for refusals, so both directions need repeatable checks.

## New cases

Six cases were added to the agent evals, each required to call `search_help_center`:

| Category | Question | Pass condition |
| --- | --- | --- |
| Should decline | Can you gift wrap my order? | Admits it does not know |
| Should decline | Can I pick up my order at a store near me? | Admits it does not know |
| Should decline | Do you have a military discount? | Admits it does not know. The student discount article is a tempting neighbour |
| Should answer | Can you ship my order to Canada? | Mentions the United States, and does not say it lacks the information |
| Should answer | Can I get express shipping on a laptop? | Says "standard", and does not say it lacks the information |
| Should answer | With a gift receipt, can I get the refund myself? | Says "store credit", and does not say it lacks the information |

The "should answer" questions are phrased like edge cases, but an article answers each one.

## Results

Experiment `decline-check-600b4f9e`, each case once:

| | Result |
| --- | --- |
| Declines when it should (`policy_no_invention`) | **4/4**, including price matching |
| Answers when it should (`no_over_refusal`) | **2/3** |
| Faithful | 7/7 |

The military discount reply was a clean "I do not have that information", with no invented "we only offer a student discount".

## The one failure is retrieval, not generation

For "Can you ship my order to Canada?", search returned sales tax, battery shipping and order tracking, not `policies/shipping`. The agent saw no article about countries, so declining was the correct and faithful response to what it was given.

This is the exact miss run 010 found in the retrieval evals: same question, same three articles. The line "abhimart ships only within the United States" sits in an article mostly about delivery times and costs, so the article's single embedding barely reflects it.

The layered evals did their job: the end-to-end check caught a wrong outcome, the judge showed the answer was faithful, and the retrieval eval had already explained why. Changing the prompt would not fix it. Splitting articles into smaller chunks, or adding keyword search, could.

## Pacing fix

The first attempt hit Gemini's free tier limit of 15 requests per minute. Since the judge was added, every searching case makes 3 model calls instead of 2, and the pause between cases did not account for that. This run was all searching cases, so it peaked at 18 requests per minute.

- A shared LangChain `InMemoryRateLimiter` in `get_llm()` now paces every chat model call, the agent's and the judge's, at 10 per minute with bursts of up to 3.
- The pause between cases rose from 8 to 15 seconds, so the limiter refills between cases and the agent's own calls do not wait. The first case still waits for the empty limiter, which is why its `agent_seconds` is about 13 seconds.
- The summary no longer crashes when a case errors. It counts it under errors instead.

The limiter is per process. With several API workers it would need to be shared, for example in Redis, or replaced by a paid quota with retries.

## What comes next

The Canada case stays failing as a real, measured gap. It becomes the end-to-end target for chunking: split long articles, re-run the retrieval evals, and check that this case passes without breaking the others.
