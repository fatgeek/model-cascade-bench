# Model Cascade Bench

![A ribbon of light divides and rejoins across a mountain valley at dusk](assets/cascade.png)

Can you cut the cost of using AI by asking a less expensive model first and paying for a second answer only when the first model is unsure?

That’s one way to build a **model cascade**. For example, a support team could use a small model to sort incoming tickets and pass the ambiguous ones to a second model. The risk is that the first model can be confidently wrong, and the second can overturn a correct answer.

Model Cascade Bench tests that tradeoff. We replayed recorded answers from six models in 30 pairings on four-choice questions. We counted how often the backup helped, how often it hurt and what each approach would cost.

[Read the public report](https://fatgeekhome.net/model-cascade-bench/) · [Download the RC4 results](https://fatgeekhome.net/model-cascade-bench/model-cascade-bench-six-model-rc4.tar.gz) · [Compare all 30 routes](release-rc4/ordered-pairs.csv)

## Executive summary

**Jev with Claude Haiku as backup cost an estimated 41.9% less than GPT-OSS 120B alone** on the 800 test questions. That’s 3.04 cents versus 5.23 cents for the whole set. The three-answer difference was too small to tell which approach was more accurate.

| Evaluation | Jev → Haiku correct | GPT-OSS correct | Haiku calls | Estimated cost savings |
|---|---:|---:|---:|---:|
| Held-out questions | 783 / 800 | 780 / 800 | 174 | 41.9% |
| New confirmation questions | 127 / 128 | 127 / 128 | 37 | 23.0% |

On 128 new questions the two approaches tied. GPT-OSS got cheaper between runs, narrowing the estimated savings to **23.0%**. At the original rates, the same responses would have saved 40.7%. [Pricing and timing](release-rc4/methods.md#timing-and-price)

**Before adding a backup, check which answers your software rejects.** All 65 Haiku replies that failed our strict format check contained the right choice. If your application can accept extra text around a JSON answer, a change to the parser may save a second call.

## When to call the second model

We used 200 questions to choose a rule. GPT-OSS led the individual models under strict JSON scoring. The cheapest pairing that met our accuracy target asked Jev first and called Haiku when Jev’s confidence score fell below 0.70.

On the 800 questions we set aside for testing, that rule called Haiku 174 times. Haiku fixed 90 mistakes and never turned a right answer into a wrong one. Compared with GPT-OSS, the paired 95% interval for the difference in accuracy ran from −0.875 to +1.50 percentage points.

[![On 800 questions, Jev and Haiku got 783 right for 3.04 cents. GPT-OSS got 780 right for 5.23 cents.](release-rc4/tradeoffs.png)](release-rc4/tradeoffs.png)

Raising the cutoff to 0.80 sent 13 more confirmation questions to Haiku. Those extra calls raised the cost by 22.6% and left the score at 127/128.

In a separate check, accepting a single JSON answer surrounded by text raised Haiku’s standalone score from 733 to 798 out of 800. We tried that scoring change after seeing the results.

## How we compared the models

We collected answers from Jev, GPT-OSS, Gemini Flash Lite, Mistral Small, Qwen4 and Claude Haiku on 1,000 four-choice questions across ten categories. For each ordered pair, we tried six routing rules on 200 calibration questions. We then tested the selected rules on 800 questions from different template families. We used another 128 questions across eight categories to check the results.

We replayed recorded calls, so the times exclude waits between retries and the overhead of running a live router. We used OpenRouter’s reported charges and estimated Jev’s cost from its input tokens. The questions use a small set of repeated templates. We didn’t test open-ended generation or production traffic.

| Question | Files |
|---|---|
| Which routes qualified? | [Protocol](release-rc4/protocol.md) · [Calibration grid](release-rc4/calibration.csv) · [Frozen policies](release-rc4/frozen-policies.json) |
| When did a second model help? | [Standalone scores](release-rc4/standalone.csv) · [Ordered pairs](release-rc4/ordered-pairs.csv) · [Parser comparison](release-rc4/format-sensitivity.csv) |
| How did the cutoff work on new questions? | [Confirmation plan](release-rc4/confirmation.md) · [Results by category](release-rc4/confirmation.csv) |
| What changed in RC4? | [Report and corrections](release-rc4/README.md) · [Methods, limitations and credits](release-rc4/methods.md) |
| How did we calculate the results? | [Replay code](release_replay.py) · [Release builder](release_rc4.py) · [Aggregate metrics](release-rc4/metrics.json) |

## Verify the results offline

If you downloaded the archive, unpack it and run `python3 verify.py` in that directory. If you cloned the repository, run these commands from the repository root. Both checks use the Python 3.10+ standard library and need no API keys or paid calls.

```sh
python3 release-rc4/verify.py
python3 -m unittest -v test_release
```

The verifier checks the protocol and policy hashes, calibration choices, accuracy intervals, confirmation totals and cost savings. You can also redraw the chart from the aggregate metrics with `python3 release_chart.py` if you have Pillow and Liberation Sans installed.

A fresh checkout includes the analysis code and aggregate results. Tests that need the original response logs skip automatically. Those logs, the corrected questions and the confirmation inputs stay in the research workspace. The file `data/questions.jsonl` contains the v0.1 draft, which can’t reproduce RC4.

The model catalog includes Lyber and Venice from earlier experiments. RC4 used Jev and the five chat endpoints in [the collection script](release_matrix.py).

<details>
<summary>Rebuild RC4 in the original research workspace</summary>

With Pillow and Liberation Sans installed, replay the saved responses and compare the files with the release.

```sh
work=$(mktemp -d)
python3 release_rc4.py "$work/rc4"
python3 "$work/rc4/verify.py"
diff -qr release-rc4 "$work/rc4"
```

The default replay applies the RC4 corrections. Use `python3 release_replay.py --historical --output "$work/r3"` to reproduce the [earlier scoring](release-candidate/README.md).

</details>
