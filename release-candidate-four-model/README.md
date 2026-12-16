# When does a two-model cascade pay off?

> [RC4](../release-rc4/README.md) supersedes this analysis. It counts two invalid GPT-OSS replies that we replaced here, puts all replay times on the same basis and adds a new confirmation set. This report keeps the original scores.

We compared four model configurations and 12 ordered pairs on 1,000 four-choice questions. The cheapest route that met our calibration target asked Jev first and called Haiku when Jev’s confidence fell below 0.70. On the 800 held-out questions, we estimated that this rule would cost 40% less than using GPT-OSS alone.

The route scored 783/800 against 782/800 for GPT-OSS. That one-answer lead was uncertain. On 128 new questions, the route missed five that both GPT-OSS and Haiku got right on their own.

![Accuracy and inference cost for four models and 12 cascades, with the two finalists highlighted](tradeoffs.png)

## Held-out results

| Configuration or locked route | Correct out of 800 | Valid outputs | Backup calls | Inference cost | Replay p95 |
|---|---:|---:|---:|---:|---:|
| Jev 1.14.0 | 693 | 800 | 0 | $0.01424 | 157 ms |
| GPT-OSS 120B, BaseTen | 782 | 800 | 0 | $0.05037 | 2.13 s |
| Mistral Small 2603, Mistral | 577 | 800 | 0 | $0.02775 | 1.21 s |
| Claude Haiku 5.5, Anthropic | 733 | 735 | 0 | $0.05166 | 1.73 s |
| Jev → Haiku below 0.70 | 783 | 800 | 174 | $0.03036 | 1.34 s |
| Haiku → Jev on invalid reply | 794 | 800 | 65 | $0.05272 | 1.73 s |

We chose these four configurations after collecting the responses. When we repeated the original selection process on the same 200 calibration questions, we got the same two finalists and cutoffs. That let us use the original follow-up test for both routes.

Under strict JSON scoring, GPT-OSS led the standalone models on calibration. On the test set, the accuracy difference between Jev → Haiku and GPT-OSS was +0.125 percentage points. Resampling whole question families gave a 95% interval of −1.00 to +1.125 points. The cheaper route saved money on this sample, but the interval includes a loss in accuracy.

In the replay, the 0.70 rule sent 174 of 800 questions to Haiku. Haiku fixed 90 mistakes and never changed a right answer to a wrong one.

We also tried choosing questions at random. We set the probability of calling Haiku to match the expected backup cost on calibration and used a fixed random seed. On the test set, that rule sent 179 questions to Haiku, fixed 23 mistakes and scored 716/800 for $0.02608. Using Jev’s confidence gave us 783/800 for $0.03036.

Calling both models on all 800 questions and applying the same confidence rule also gave us 783/800. That cost $0.06591, with a replay p95 of 1.23 s. We timed the replay from recorded calls and excluded the overhead of running a live router.

## Why the parser changed the ranking

We required chat models to return a JSON object with no surrounding text. All 65 Haiku replies that failed that check on the 800 questions contained the correct choice in a JSON object.

We scored the same replies again, this time accepting a single answer object inside other text. Haiku went from 733/800 to 798/800 on its own and took first place among standalone models. The Haiku → Jev route never needed Jev. With the cutoff still at 0.70, Jev → Haiku scored 784/800.

The strict rule makes sense for applications that have to read the reply as JSON. It counts a formatting error as a wrong answer. We kept the original routes and cutoffs fixed to measure how much the parser alone affected the scores.

## Follow-up on 128 new questions

| Configuration or locked route | Correct out of 128 | Backup calls | Inference cost | Replay p95 |
|---|---:|---:|---:|---:|
| Jev | 101 | 0 | $0.00224 | 162 ms |
| GPT-OSS 120B, BaseTen | 128 | 0 | $0.00946 | 1.52 s |
| Claude Haiku 5.5, prompt asks for JSON | 128 | 0 | $0.01019 | 1.73 s |
| Jev → Haiku below 0.70 | 123 | 39 | $0.00577 | 1.37 s |
| Haiku → Jev on invalid reply | 128 | 0 | $0.01019 | 1.73 s |
| Claude Haiku 5.5, provider-enforced JSON schema | 128 | 0 | $0.01228 | 2.14 s |

Jev → Haiku cost 39% less than GPT-OSS and got five fewer answers right. Haiku returned valid replies every time, so the reverse route never called Jev. Requiring the provider to enforce the JSON schema cost more and took longer than asking for JSON in the prompt. Both scored 128/128.

To check whether the choices gave away the answer, we gave Jev the same four options without the question. It got 31/128 right. Uniform guessing would average 32. [Follow-up data](fresh-audit.csv)

## When to use a backup

If you can tolerate some loss in accuracy on similar questions, the cheaper route is worth testing. If you need to preserve accuracy across new task families, these results favor a strong standalone model with a parser you’ve tested. Check which replies the parser rejects before crediting the backup for a gain. At your target cost and latency, count how often the backup fixes an error and how often it spoils a correct answer.

The 1,000 questions use repeated templates and facts from reference sources. Sorting the choices by value gives a clue on some numerical questions. We’d already seen some Jev and GPT-OSS answers in earlier experiments. The follow-up covered eight new groups of controlled four-choice tasks. The costs and times reflect the endpoints and settings we tested, including how we handled capacity rejections and limited retries.

[Protocol](protocol.md) · [Methods](methods.md) · [All 12 ordered pairs](ordered-pairs.csv) · [Standalone results](standalone.csv) · [Fresh audit](fresh-audit.csv) · [Format sensitivity](format-sensitivity.csv) · [Complete aggregate metrics](metrics.json)
