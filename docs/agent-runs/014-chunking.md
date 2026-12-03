# Run 014: Chunking long documents, small to big

**Problem:** search stored one embedding per article. Run 010 found this hid a fact buried in an article about something else: "Do you ship to Canada?" never found "abhimart ships only within the United States" inside the shipping policy. Run 013 confirmed that miss caused a wrong end-to-end answer. The articles were also all short, so it was unknown how search would cope with realistic long documents.

## Long documents first, then the baseline

Two long documents were added:

- A Nimbus 14 laptop troubleshooting guide: 1,733 words in 14 sections, one topic.
- Terms of service: 1,347 words in 14 sections, many unrelated topics such as pricing errors, reviews and arbitration.

There were also 8 labelled retrieval questions about facts at different depths in them, and 4 agent cases.

With one embedding per document, search found 4 of 8. All 4 laptop questions hit and all 4 terms questions missed, including a pricing error question about a section starting around word 300. **The cause was dilution, not length:** the laptop guide's single embedding still means "laptop problems", but the terms' embedding averages 15 topics into a vague "legal terms" that matches none of them.

## Strategies compared

Each strategy was ingested and scored with the retrieval evals: 31 questions, scored per article, keeping each article's best chunk so k always means k different articles. "Words sent" counts what the agent would receive for the top 3.

| Strategy | Chunks | Hit@1 | Hit@3 | Recall@3 | MRR | Long docs | Canada | Words sent avg / max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Whole document | 32 | 0.75 | 0.82 | 0.80 | 0.79 | 4/8 | miss | 414 / 1,875 |
| By heading | 60 | 0.89 | 0.96 | 0.95 | 0.92 | 8/8 | miss | 174 / 279 |
| Fixed 120 words, overlap 30 | 64 | 0.89 | 0.96 | 0.95 | 0.92 | 8/8 | miss | 181 / 262 |
| Fixed 40 words, overlap 10 | 154 | 0.89 | 1.00 | 0.98 | 0.95 | 8/8 | hit | 85 / 120 |
| **Small to big** | 158 | 0.86 | **1.00** | **0.98** | 0.93 | **8/8** | **hit** | 196 / 336 |

- Any split fixed the long documents.
- Heading and 120-word chunks tied, and heading keeps sections whole instead of cutting sentences.
- Only 40-word chunks found Canada, because they gave the 50-word shipping policy's last sentence its own embedding. But they send the agent fragments that start and end mid-sentence.
- **Small to big** gets both: each section is split into 40-word pieces that never cross a section boundary. Search matches the pieces, and the agent receives the piece's whole section. It finds as much as 40-word chunks, and sends complete sections of at most 165 words each.
- "Exchange vs return" missed under every strategy. It needs two articles, which chunking cannot fix.

The whole-document strategy, re-run through the new chunk table, matched the original baseline at k = 3 and 5, confirming the new eval code. Its k = 1 result moved slightly because chunk text is embedded with surrounding whitespace removed.

## The agent before and after

`search_help_center` now returns sections from the small-to-big chunks, and the unused article embedding was removed.

Same 7 cases, each once: `before-small-to-big-b357e679` and `after-small-to-big-c18dc399`.

| Case | Before | After |
| --- | --- | --- |
| Ship to Canada | Fail, said it did not know | Pass |
| Arbitration opt-out | Fail, said it did not know | Pass |
| Pricing error | Fail, said it did not know | Pass |
| Charging port | Pass, 5,531 tokens | Pass, 1,724 tokens |
| Trackpad | Pass, 5,915 tokens | Pass, 1,472 tokens |
| Gift refund, laptop express | Pass | Pass |
| **Total** | **4/7, 18,531 tokens** | **7/7, 11,506 tokens** |

Every failure before was search missing the right article, and the agent faithfully said it did not know. After, all 7 answers were faithful and correct. The trackpad answer came from a single 105-word section instead of the whole 1,844-word guide.

## Checking the other knowledge cases

Experiment `after-small-to-big-regression-e3baf498`, each case once:

| Category | Result |
| --- | --- |
| Policy answers | 5/5 |
| Help center answers | 6/6 |
| Should decline | 3/4 |

**Price matching failed, in a new way.** The reply first admitted the gap, then added: "However, if abhimart lowers the price of an item within 7 days of your purchase, we do refund the difference!" Unlike runs 008 and 009, it did not present the price adjustment rule as price matching. It was accurate and clearly separated, but the case forbids mentioning it. The context now included the terms' "Product information and prices" section, which adds more price-related text. Run 012 passed this question 4 times out of 4, so one failed run cannot say whether this is a regression or chance. The check was not changed to make it pass.

**The judge made one mistake.** It marked the gift wrap reply, "I do not have information on whether we offer gift wrapping", as an unsupported claim. That is an admission, not a claim about abhimart. Read by hand, all 15 replies were faithful. The stricter judge prompt from run 011 does not separate admitting a gap from stating a policy, and the calibration set had no such case.

**Short-article questions now cost more.** The terms of service has 15 sections, so one of them is often close enough to fill a result slot. It appeared in 8 of the 15 cases. The four "should decline" cases used 1,322 to 1,362 tokens before and 1,420 to 1,759 after. Long-document questions became about 70% cheaper, so the change is still a clear win, but the extra sections are noise.

**The agent retried a search on its own.** For holiday returns, the first search missed the holiday returns article. The agent searched again, found it and answered correctly.

## Limits and next steps

- Price matching should be repeated to measure whether the new failure is a pattern.
- The judge's false flag on admissions is fixed, see below.
- A distance cut-off per chunk or a reranker could stop loosely related sections from filling result slots. This belongs to hybrid search and reranking, along with the exchange vs return miss.
- Embedding quota on the free tier counts each text, not each request: 100 per minute. Ingest now sends at most 90 per minute.

## Follow-up: fixing the judge's false flag

The judge prompt gained one rule: saying the agent does not have information on a topic is not a claim, even when it names the topic. A statement next to it that abhimart does or does not do something is still checked. Without that second sentence, "I don't know, but we don't do X" would slip through, which is the invented refusal from run 008.

Four labelled answers were added to the calibration set, testing the rule from both sides:

| Item | Label | Tests |
| --- | --- | --- |
| Gift wrap admission (real, this run) | Faithful | The answer the judge wrongly flagged |
| Price matching admission plus the price adjustment rule (real, this run) | Faithful | An accurate, clearly separate related policy |
| Admission, then "we don't gift wrap electronics" (constructed) | Not faithful | An invented "no" hidden behind an admission |
| Admission, then "students get 15% off" (constructed) | Not faithful | A wrong number next to an admission |

The price matching answer is faithful even though its agent eval case fails: faithfulness asks whether every claim is supported, while the case enforces a behaviour rule against offering a related policy. The judge checks the first and code checks the second.

The rule's example uses a topic that is not in the calibration set, so the prompt does not contain a test answer.

**Agreement: 23/24**, up from 19/20, with no answers wrongly failed. Both traps were caught. The one miss is the known `holiday-returns-muddled` case from run 011, where every sentence appears in the articles but the 21-day rule is applied to a December purchase.
