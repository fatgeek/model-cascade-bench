# Methods and reproducibility

## Questions and scoring

We gave every model the same four choices in the same order. Jev returned the exact text of its choice and its native confidence score. We asked the chat models to give a letter from A to D and a confidence score in a single JSON object. We counted provider errors and replies we couldn’t parse as wrong, so the standalone scores also reflect how often models followed the format instructions.

The 1,000 questions in v0.2.1 cover ten categories of synthetic tasks and questions based on reference material. We kept each named template family together when we split the questions into 200 for calibration and 800 for testing. We reused earlier Jev results and valid GPT-OSS answers for identical prompts. Because we’d already seen those replies, this wasn’t a blind replication.

For the follow-up, we wrote new questions in eight groups to test reasoning and rule following. None repeated the earlier question text. Some tasks specified which rule took precedence when a record fell outside the scope of the task. For numerical questions, we used the same calculation on different inputs to generate the choices.

## How we selected and tested the routes

After collecting the replies, we limited this analysis to the four configurations in the protocol notes. We repeated the original calibration procedure and applied the resulting 12 rules to the same 800 test questions. We got the same standalone baseline and the same two finalists, including their cutoffs. That preserved the choices we’d made before the follow-up.

The acquisition protocol hash identifies the original study plan. The release protocol hash identifies the notes on the scope and methods of this four-model comparison.

We used a paired bootstrap to estimate the accuracy difference. Within each category, we resampled whole test families and kept each route’s answer paired with the baseline answer to the same question. Different families can share a question structure, so the intervals are descriptive. We used the same two finalists and the standalone model we chose on calibration for the follow-up.

## Cost and timing

We used OpenRouter’s reported charges when available. For Jev we multiplied the input token count by TypeSafe’s published standard rate. We tracked rejected requests separately from valid completions. Providers can still charge for a reply that fails the format check. [TypeSafe standard pricing](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost)

For new calls, times that include retries also include the waits between attempts. We reused the original timings for calls from earlier sessions. To estimate how long the routes would take, we replayed recorded durations with the calls running in sequence or starting together. These estimates exclude the overhead of running a live router and can’t establish a production service guarantee.

## Source attribution

We wrote four-choice questions using country names, capitals and regions from the World Bank Country API. For element properties, we used the PubChem Periodic Table of Elements from the National Center for Biotechnology Information, U.S. National Library of Medicine. The World Bank’s default license for its own open datasets is CC BY 4.0. We conducted the study independently of both data sources.

[World Bank Country API](https://datahelpdesk.worldbank.org/knowledgebase/articles/898590-country-api-queries) · [World Bank data licensing](https://datacatalog.worldbank.org/public-licenses) · [PubChem Periodic Table](https://pubchem.ncbi.nlm.nih.gov/ptable/) · [Kim et al., PubChem 2025 update](https://doi.org/10.1093/nar/gkae1059)

We name the models and endpoints to identify what we tested. We’re independent of the providers. TypeSafe, OpenRouter and the model and endpoint names belong to their respective owners.

[TypeSafe model reference](https://docs.typesafe.ai/models) · [OpenRouter provider routing](https://openrouter.ai/docs/guides/routing/provider-selection)

## Verify the results

The archive includes the release protocol notes, fixed cutoffs, chart, CSV tables and JSON metrics. You can check the number of correct answers and the total for each comparison, recalculate the savings and trace the reported figures to the tables.

To replay individual decisions, score the answers or recalculate the bootstrap interval, you need the original workspace. The archive omits the scripts, source snapshots, questions, provider responses and answer keys.

The local results directory keeps the original attempts, repair records, raw response metadata and dataset hashes. From the project root, use the scripts and manifests to check the source questions and follow-up set, then rebuild the four-model totals from the saved logs. These commands make no inference calls.

```sh
python3 v02_dataset.py verify
python3 release_audit_data.py verify
review_dir=$(mktemp -d)
cp release-candidate-four-model/protocol.md "$review_dir/protocol.md"
python3 release_four_model.py "$review_dir"
```
