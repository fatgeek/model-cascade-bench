# Cascading decisions across six model configurations

This protocol freezes the comparisons before acquiring the missing model answers. The study asks when a two-model route can reduce inference cost while preserving the accuracy of a strong standalone configuration, and how much extra time the route can require.

## Dataset and model configurations

Use the 1,000 corrected v0.2.1 questions, with all ten categories represented. The 200 calibration and 800 test rows are split by named question family. Three ambiguous lookups in the first draft were repaired before this matrix. Numeric distractor bias and common structural patterns across families were identified in the exploratory run. The matrix uses the frozen questions for comparability. A separate fresh audit will test selected policies on new cases with independently checked keys.

Compare Jev 1.14.0 and five OpenRouter model-plus-endpoint configurations: GPT-OSS 120B on BaseTen FP4 US, Gemini Flash Lite on Google AI Studio, Mistral Small on Mistral, Qwen4 on Darkbloom, and Claude Haiku on Anthropic. Copy matching existing Jev results and usable BaseTen responses for identical questions. Journal the remaining calls. The OpenRouter prompt asks for one letter plus confidence in JSON. Jev supplies native confidence. Fixed request settings and endpoint pins are recorded per configuration. Only an explicit capacity rejection (HTTP 429) is eligible for a bounded retry, with the provider's wait interval honored.

## Policy choices locked before the matrix

- Calculate standalone accuracy on all fixed IDs. Invalid or exhausted requests count as wrong. Report output validity, terminal capacity failures, attempts, and observed cost coverage.
- Replay all 30 ordered pairs. A route keeps a valid primary answer when its score meets the cutoff. If the backup returns an invalid answer, keep the primary answer. Benchmarks distinguish native and self-reported confidence, and count both calls when a backup is requested.
- For each pair, select a cutoff on calibration only from invalid-only, 0.50, 0.70, 0.80, 0.90, and 0.95. Choose the least-cost route within one percentage point of the strongest standalone configuration on calibration. Break ties by lower replay p95, then higher accuracy. If none qualifies for a pair, report the most accurate cutoff with the same tie-breaks.
- Freeze the cheapest qualifying route and the most accurate qualifying route as finalists before evaluating test results. Compare with all standalone baselines on matched IDs. Include a calibration-cost-matched random routing control for the cheapest finalist, and a two-model eager backup replay as a diagnostic.
- Report accuracy, extra-call share, fixes and wrong replacements, billed or estimated cost, and p95. Replay timing sums the observed per-model client durations and excludes live orchestration. Requests run in paced provider lanes. Reused request times come from the original sessions. Treat timing differences as descriptive.
- Compute paired uncertainty for finalist accuracy differences with a bootstrap over named test families within category. Treat family overlap in reasoning structures and multiple comparisons as limitations. Confirm survivors on a fresh audit, keeping the selected cutoffs fixed.

The release materials will use aggregate results and sanitized reproducibility artifacts. Provider response bodies, historical account information, and unreleased answer keys stay local.
