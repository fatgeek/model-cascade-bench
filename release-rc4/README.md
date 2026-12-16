# When does a two-model cascade pay off?

<!-- github-only -->
![A ribbon of light divides and rejoins across a mountain valley at dusk](../assets/cascade.png)

[Download RC4](https://raw.githubusercontent.com/fatgeek/model-cascade-bench/main/downloads/model-cascade-bench-six-model-rc4.tar.gz) · [SHA-256](../downloads/SHA256SUMS) · [Methods](methods.md) · [Protocol](protocol.md) · [Confirmation plan](confirmation.md)
<!-- /github-only -->

Model Cascade Bench · Six configurations · Release candidate 4

I started this experiment while exploring how an agentic operating system might route work between AI models. If a cheaper model can handle most decisions, how can I tell when a second opinion is worth the cost?

In a **model cascade**, a rule decides when to keep the first model’s answer and when to ask a second model the same question. One rule uses the first model’s confidence score. Another calls the backup only if the software can’t extract a valid choice from the first reply.

I tested 30 pairings of six models by replaying recorded answers to four-choice questions across ten categories. The questions followed repeated templates. I’d still need to test these rules on the decisions an agent makes, such as which tool to call next.

## Executive summary

I used 200 questions to choose a rule. **The cheapest one to reach my 97.5% accuracy target asked Jev first and called Claude Haiku when Jev’s confidence fell below 0.70.** I compared it with GPT-OSS 120B, the best individual model on those questions.

- **Cost fell by an estimated 41.9%.** The rule sent 174 of the 800 test questions to Haiku. Jev and Haiku cost 3.04 cents for the whole set, compared with 5.23 cents for GPT-OSS alone.
- **Accuracy was too close to call.** Jev and Haiku got 783 right and GPT-OSS got 780. On 128 new questions, both got 127 right. Lower GPT-OSS prices narrowed the estimated savings to 23.0%.
- **The format check mattered.** All 65 Haiku replies rejected by my strict JSON check contained the right choice. In a separate analysis, allowing extra text around one JSON answer raised Haiku’s score from 733 to 798 out of 800.

Before paying for a backup, check whether your application can use the answers it currently rejects. Then test the backup on your own questions and count how often it replaces a correct answer with a wrong one.

## Held-out results

I used 200 calibration questions to pick two finalists from 30 ordered model pairs. I then scored both on 800 held-out questions with four choices each. Costs cover all 800 questions. In the replay, 95% of decisions finished within the time in the p95 column. These times exclude retry waits.

| Configuration or route | Correct / 800 | Valid | Backup calls | Cost | Replay p95 |
|---|---:|---:|---:|---:|---:|
| Jev 1.14.0 | 693 | 800 | 0 | $0.01424 | 0.16 s |
| GPT-OSS 120B, BaseTen | 780 | 798 | 0 | $0.05228 | 1.76 s |
| Gemini 3.1 Flash Lite, Google AI Studio | 676 | 800 | 0 | $0.04901 | 0.88 s |
| Mistral Small 2603, Mistral | 577 | 800 | 0 | $0.02775 | 1.21 s |
| Qwen4 35B, Darkbloom | 596 | 774 | 0 | $0.00632 | 2.86 s |
| Claude Haiku 5.5, Anthropic | 733 | 735 | 0 | $0.05166 | 1.73 s |
| Jev → Haiku below 0.70 | 783 | 800 | 174 | $0.03036 | 1.34 s |
| Haiku → Jev on invalid reply | 794 | 800 | 65 | $0.05272 | 1.73 s |

![Inference cost and accuracy for six models and thirty ordered pairs](tradeoffs.png)

At 0.70, Haiku fixed 90 of Jev’s mistakes and never replaced a correct choice with a wrong one. The accuracy gap was +0.375 percentage points in favor of Jev and Haiku over GPT-OSS. When I resampled whole question families, the paired 95% interval ran from −0.875 to +1.50 points. Repeating the calibration with the correction produced the same two finalists.

To see whether Jev’s confidence helped me pick the right questions, I set a random trigger to match the expected cost of backup calls on the calibration set. On the test set it sent 179 questions to Haiku, five more than the confidence rule, but fixed only 23 mistakes. It scored 716/800 for $0.02608.

I also replayed both models starting at the same time on every question. Applying the same confidence rule yielded 783/800 at a cost of $0.06591, with a replay p95 of 1.23 s.

Of the 30 pairs, nine never used the backup. Fifteen called it only for invalid replies. The other six used a confidence cutoff. [Ordered pairs](ordered-pairs.csv) · [Individual models](standalone.csv) · [Calibration grid](calibration.csv)

## Testing the cutoff on new questions

Before collecting new replies, I chose two cutoffs to test on 128 questions across eight categories. Jev alone missed 19. Haiku fixed 18 at either cutoff. The remaining miss was an instruction-following question where Jev reported 0.84 confidence, high enough to skip Haiku both times. GPT-OSS missed a different question about code.

| Configuration or route | Correct / 128 | Backup calls | Cost | Replay p95 |
|---|---:|---:|---:|---:|
| Jev | 109 | 0 | $0.00224 | 0.09 s |
| GPT-OSS | 127 | 0 | $0.00724 | 1.56 s |
| Claude Haiku | 127 | 0 | $0.01017 | 4.43 s |
| Jev → Haiku below 0.70 | 127 | 37 | $0.00558 | 1.56 s |
| Jev → Haiku below 0.80 | 127 | 50 | $0.00684 | 1.81 s |
| Haiku → Jev on invalid reply | 128 | 1 | $0.01019 | 4.43 s |

On the original held-out set, the 0.80 cutoff scored 789 under strict scoring, compared with 783 at 0.70. On the new questions, raising the cutoff cost 22.6% more and didn’t improve the score. I’d keep 0.70 for this workload.

GPT-OSS token rates fell 23% between runs. At the original rates, the 0.70 route would have saved 40.7% on these same 128 responses. The 23.0% figure uses the actual GPT-OSS charges. [Cost calculation](methods.md#timing-and-price)

The median replay time was 70 ms for the 0.70 route and 776 ms for GPT-OSS. At the 95th percentile, both took 1.56 seconds. These timings come from recorded calls on synthetic questions. They can’t predict how a live service will perform under load.

## Why I kept the two audits separate

On the earlier 128 questions, the cheaper route got 123 right and GPT-OSS got all 128. I later found that the pattern across the answer choices alone gave away all 16 logic answers. The five misses were in other categories.

I replaced the logic questions for the new test. Given only the choices, Jev scored 36/128 overall and 4/16 in logic. [Results by category](confirmation.csv) · [Confirmation plan](confirmation.md)

## The parser rejected 65 correct Haiku answers

I asked each chat model to return a JSON object with no other text. On the held-out set, Haiku scored 733 under that rule. Accepting a single JSON answer inside surrounding text brought Haiku to 798/800 without a single backup call to Jev. Qwen gained 25 correct answers. On the new set, the same change recovered Haiku’s one invalid reply, bringing it to 128/128 on its own.

With the more flexible parser, Jev and Haiku scored 784/800 at 0.70 and 790/800 at 0.80. Repeating calibration with that parser favored 0.80. I tried this after seeing the initial results, so I treated it as exploratory. For the new comparison I used the same strict parser at both cutoffs. [Parser comparisons](format-sensitivity.csv)

In the original audit I also asked the provider to enforce Haiku’s JSON schema. Haiku scored 128/128 with the prompt alone and with the schema. Enforcing it raised the cost from $0.01019 to $0.01228. I didn’t repeat that test on the new questions.

If you’re trying to cut costs on similar four-choice tasks, start by testing 0.70. If mistakes are expensive, check which replies your parser rejects and compare the route with a strong standalone model on your own questions.

## What changed in RC4

Two GPT-OSS replies hit the token limit before returning a valid answer. I paid for both calls but scored their replacements in the first report. RC4 counts the original replies as wrong, the same rule I used for the other models.

That correction took GPT-OSS from 782 to 780 correct and raised its cost from $0.05037 to $0.05228. Jev and Haiku still scored 783, so the estimated savings rose from 39.7% to 41.9%.

I kept the original results for comparison. I also recalculated all timings using each call’s final attempt and ran a new test after finding a shortcut in the earlier logic questions. [Methods](methods.md)

[Methods and credits](methods.md) · [Original protocol](protocol.md) · [Aggregate metrics](metrics.json) · [Offline verification](verify.py)
