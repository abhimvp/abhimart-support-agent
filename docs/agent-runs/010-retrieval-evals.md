# Run 010: Retrieval measured on its own

**Goal:** measure search separately from the agent, so a wrong answer can be traced to finding the wrong article or misusing the right one, and choose how many articles to return (k) with numbers.

**Setup:** 23 questions in `evals/retrieval_cases.json`, each labelled with the article or articles that should be found: 9 direct, 6 paraphrased with different wording from the article, 3 needing two articles, 2 comparisons and 3 that nothing in the help center answers. All questions were embedded in one request with `gemini-embedding-001`, and each was searched once for its top 5. No chat model was used.

## Results

| k | Hit rate | Recall | Precision | MRR |
| --- | --- | --- | --- | --- |
| 1 | 0.95 | 0.78 | 0.95 | 0.95 |
| **3** | **0.95** | **0.93** | **0.42** | **0.95** |
| 5 | 1.00 | 1.00 | 0.27 | 0.96 |

- **Hit rate:** was any right article in the top k?
- **Recall:** what share of all the right articles was in the top k?
- **Precision:** what share of the top k was a right article?
- **MRR:** how high the first right article ranked, where rank 1 scores 1.0 and rank 2 scores 0.5.

| Question type | Hit at k = 3 |
| --- | --- |
| Direct | 8/9 |
| Paraphrased | 6/6 |
| Needs two articles | 3/3 |
| Comparison | 2/2 |

## Choosing k

- **k = 1** finds a right article almost every time, but recall is only 0.78, because questions that need two articles get one.
- **k = 3** keeps the same hit rate and raises recall to 0.93, at the cost of precision: on average about 2 of the 3 articles are not needed.
- **k = 5** reaches full recall, but precision falls to 0.27, meaning almost three quarters of what the model reads is noise, and it costs more tokens.

**k = 3 stays.** It finds almost everything a question needs, while sending the model 3 short articles instead of 5. The noise it adds is the reason the answer step needs to ignore articles that do not answer the question.

Paraphrased questions all succeeded, including "My laptop showed up cracked" finding `damaged-items` and "I'm in college, any deals for me?" finding `student-discount`, with no shared keywords.

## Misses at k = 3

- **"Do you ship to Canada?"** The answer is the line "abhimart ships only within the United States" inside `policies/shipping`. Search returned sales tax, order tracking and battery shipping instead. The shipping article is mostly about delivery times and costs, so its single embedding is dominated by those topics, and one sentence about countries barely affects it. A smaller chunk holding just that sentence, or keyword search, could find it.
- **"What's the difference between an exchange and a return?"** Search found `exchanges` first but not `policies/returns`, so the comparison would be answered with only one side.

## Can a distance cut-off detect "nothing relevant"?

| | Closest distance |
| --- | --- |
| Correct top results | 0.199 to 0.371 |
| "Do you price match other stores?" | 0.316, to `price-adjustment` |
| "Can I pick up my order at a physical store?" | 0.357, to `bulk-orders` |
| "Do you offer gift wrapping?" | 0.385, to `returning-gifts` |

Two of the three unanswerable questions were closer to an article than some correct matches were. Any cut-off strict enough to reject them would also reject correct answers. Search alone cannot tell "the right answer" from "the closest thing available". That decision has to be made when the model reads the articles, which is where the price matching failure in runs 008 and 009 happens.

## Limits

- 23 hand-labelled questions over 30 short articles is a small test. The labels are judgement calls, and a different labeller might accept other articles as relevant.
- Each article is stored whole, so these numbers say nothing yet about how longer documents should be split.

## What comes next

Add longer, realistic documents and compare ways of splitting them into chunks on these same metrics. The Canada miss is a small preview of the problem: a fact buried in a document about something else.
