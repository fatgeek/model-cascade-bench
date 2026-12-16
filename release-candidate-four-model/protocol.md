# Four-model release protocol notes

This edition reports four configurations from the original acquisition. The original evaluation rules were fixed before collecting the remaining model responses. The four-configuration publication scope was chosen after acquisition. The restricted comparison uses the original data, scoring and selection rules.

## Dataset and configurations

The 1,000 corrected v0.2.1 questions cover ten categories. Calibration has 200 items and testing has 800 items, split by named question family. Numeric distractor cues and related question structures limit generalization. The fresh audit adds 128 separate cases across eight groups.

The four configurations are Jev 1.14.0, GPT-OSS 120B on Baseten FP4 US, Mistral Small 2603 on Mistral, and Claude Haiku 5.5 on Anthropic. The last three use OpenRouter with fixed endpoints. Matching earlier Jev and usable GPT-OSS records were reused. Chat models were asked for a letter and confidence in JSON. Jev returns native confidence. Only explicit capacity rejections were eligible for bounded retries.

## Selection and measurement

- Compare all 12 ordered pairs across the four configurations. On calibration, try invalid-only and confidence cutoffs of 0.50, 0.70, 0.80, 0.90 and 0.95 in each pair. Use the stronger calibration standalone accuracy as the reference, resolving ties by lower cost. The qualifying floor is one percentage point below that accuracy, with known cost coverage.
- Choose the cheapest qualifying cutoff for each pair, breaking ties by lower replay p95 and then higher accuracy. Where no cutoff qualifies, report that pair's most accurate policy, breaking ties by lower cost and then lower replay p95. The two finalists are the cheapest and most accurate qualifying policies, selected on calibration. The reduced candidate set yields the same calibration comparator, finalists, and cutoffs as the original acquisition. The fresh audit uses those frozen policies.
- Invalid or exhausted standalone requests count as wrong. A backup is triggered when the primary answer is invalid. Policies with a confidence cutoff also trigger when confidence is missing or below the cutoff. An invalid backup leaves the initial result in place. Costs include both calls when the backup is requested. The random control matches expected backup cost on calibration and samples a fixed seed on test.
- Report correct decisions, usable answers, backup calls, fixes, wrong replacements, inference cost and p95 latency. Sequential replay adds recorded durations for the calls used. Eager replay starts both together and waits only for the calls required to decide. Both omit live orchestration. For finalist accuracy differences, resample whole named test families within each category while keeping comparisons paired across the same items.
- Check format sensitivity by recovering a single identifiable choice object from otherwise invalid responses. Replay the locked policies with this parser. The fresh provider-enforced JSON schema trial is a separate set of requests.

The release archive includes aggregate results, an original chart and the locked policies. The methods describe how to audit the published figures and what requires the original inputs.
