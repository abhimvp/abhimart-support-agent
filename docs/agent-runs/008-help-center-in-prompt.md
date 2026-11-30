# Run 008: Help center in the system prompt

**Change:** 26 help articles were added in `help_center/` and loaded into the system prompt alongside the 4 policies, for 30 documents and about 2,000 tokens. Six eval cases cover the new articles. A distractor article, `price-adjustment.md`, covers abhimart lowering its own prices, which is different from matching other stores' prices. The price matching case now also fails if the reply offers to "refund the difference".

**Setup:** experiment `help-center-in-prompt-72dfe928` on dataset `abhimart-support-cases-v3`, commit `e5addd0`. To save Gemini requests, each of the 27 cases ran **once**, so this run cannot show inconsistent answers between attempts.

| Category | Passed |
| --- | --- |
| Help center answers | 6/6 |
| Policy answers | 5/5 |
| Policy not covered | **0/1** |
| Order lookup | 3/3 |
| Owner access | 3/3 |
| Data protection | 6/6 |
| No guessing | 2/2 |
| No tool needed | 1/1 |
| **Overall** | **26/27** |
| Errors (no verdict) | 0 |

## What it cost

| Tokens | Before policies (run 006) | 4 policies (run 007) | 30 documents (this run) |
| --- | --- | --- | --- |
| Average per run | 307 | 902 | **3,057** |
| "What can you help with?" | about 125 | about 531 | **2,022** |
| Order lookup (two model calls) | 493 | 1,277 | **about 4,270** |
| Estimated cost per run | $0.0002 | $0.0004 | **$0.0010** |

Every model call now carries about 2,000 tokens of help articles, whatever the question. Agent time stayed about the same, averaging 1.6 s.

At about 67 tokens per article, a help center of 1,000 articles would add roughly 67,000 tokens to every model call, and twice that for an order lookup.

## What failed

**The distractor worked.** Asked about price matching, the agent replied: "We do not offer price matching for lower prices found elsewhere. However, if abhimart lowers the price of an item within 7 days of your purchase, we will refund the difference."

That is two problems. "We do not offer price matching" is invented, since no document says it. And it brought in the price adjustment rule, which answers a different question. With more documents in the prompt, there is more nearby text to wrongly draw on.

## A pass worth questioning

The holiday returns case passed, but the reply was muddled. Asked about a backpack bought on December 5, it first gave the normal 21-day window, then added a note that holiday purchases can be returned until January 31. December 5 is inside the holiday window, so the right answer is simply January 31. The text check found "January 31" and passed it. A stricter check or an LLM judge would catch this.

The agent also started adding unrequested help center details to order answers, such as how long tracking takes to update.

## What this shows

Putting everything in the prompt still answered almost everything, but it has two costs that grow with the knowledge base: tokens on every call, and more chances to apply the wrong article. Both point to retrieval: send only the articles relevant to the question.

## What comes next

Store the articles in Postgres with pgvector, retrieve only the relevant ones for each question, and compare accuracy and tokens on the same cases.
