# Run 009: Retrieval instead of the prompt

**Change:** the 30 policies and help articles were removed from the system prompt. They are now stored in Postgres with embeddings from `gemini-embedding-001`, and the agent has a `search_help_center` tool that returns the 3 articles closest in meaning to its question. The answering rules in the prompt were kept the same, so the knowledge source is the only change.

**Compared:** `help-center-in-prompt-72dfe928` (run 008) and `rag-top3-7e4026cf`, same dataset and model, each case run once. The retrieval run is on commit `8ad05d4`.

| Measure | All documents in the prompt | Retrieval, top 3 |
| --- | --- | --- |
| Cases passed (re-scored, see below) | 26/27 | **26/27** |
| Tokens, 27 runs | 82,547 | **20,601** (−75%) |
| Tokens per run, average | 3,057 | **763** |
| "What can you help with?" | 2,022 | **298** |
| Order lookup | about 4,270 | **about 830** |
| Estimated cost, 27 runs | $0.027 | **$0.010** (−65%) |
| Agent time, mean | 1.6 s | 1.6 s |

## What this shows

Accuracy held while tokens fell by three quarters. A greeting or an order lookup no longer carries any policy text at all, and policy questions carry only 3 short articles instead of 30. Agent time stayed the same, even though policy questions now take an extra model call to decide to search.

**Tool choice was correct in every run.** Every order question used only `lookup_order`, every policy and help question used `search_help_center`, and greetings and questions without an order number used no tool.

**The muddled answer from run 008 is gone.** Asked about a backpack bought on December 5, the agent now answers January 31 directly, instead of leading with the normal 21-day window. With only relevant articles in front of it, there was less to confuse.

## Two failures that were the test's fault

The first score was 24/27. Two failures were correct answers that the checks were too strict to accept:

- "You earn **3 rewards points** for every $1" failed a check for the exact phrase "3 points".
- "outside our **10-day** return window" failed a check for "10 days".

Both checks now accept either wording. Re-scoring both runs with the corrected checks gives 26/27 for each, with the same single failure. Changing a test after seeing results needs care: these changes accept the same fact worded differently, and run 008's score is unchanged by them.

## The one real failure

Price matching failed again: "We don't match prices from other stores, but if abhimart lowers the price of an item within 7 days of your purchase, we'll gladly refund the difference!"

Search returned `price-adjustment` as its closest article, as expected, since nothing covers price matching. The model then treated a related article as an answer and invented "we don't match prices from other stores". The right text was not available, so retrieval did what it could. The mistake is in generation: the model went beyond what the article says. Fixing it means changing how the model handles articles that are related but do not answer the question.

## Other observations

- For the warranty question, the agent offered to connect the customer to the human team, because the warranty article says claims go to that team. No handoff exists yet, so this promise is still empty.
- Each case ran once, so this run cannot show inconsistency between attempts.

## What comes next

Measure retrieval on its own: label which article each question should find, and calculate hit rate, precision and rank for k = 1, 3 and 5, without involving the chat model.
