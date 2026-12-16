# Methods and verification

## Questions and scoring

The corrected v0.2.1 dataset has 100 questions in each of ten categories. Each family contains ten related questions. In every category I used two families for calibration and the other eight for testing.

I kept families separate, but some templates still call for the same reasoning. On some numerical questions, sorting the choices by value gives a clue to the answer. I’d also seen some Jev and GPT-OSS replies in earlier experiments, which limits how independently I could test the six models.

Jev returned the text of its chosen option and a native confidence score. I asked each chat model to return a letter from A to D and its own confidence score in a single JSON object. The strict parser accepts a valid letter only if the object stands alone. I also tested a parser that accepts one identifiable answer object surrounded by text.

An invalid answer counts as wrong when I score a model on its own. In a cascade, every rule calls the backup if the first answer is invalid. Rules with a numerical cutoff also call the backup if confidence is missing, invalid or below the cutoff. If the backup returns an invalid answer, I keep the first answer.

## Which GPT-OSS replies counted

The [original protocol](protocol.md) specifies that I could reuse valid BaseTen replies. That excluded two HTTP 200 responses that hit the token limit. I paid $0.0020884 for those two calls and $0.0001804 for the replacements.

RC4 counts the first matching completion for each question, including both invalid replies. Only capacity rejections qualify for a retry. I kept the full attempt counts in the request logs and priced each route according to the calls it used for one decision per question.

## How I chose the routes

GPT-OSS led calibration with 197/200 correct. I set the minimum accuracy one percentage point below that score. A route qualified if it scored at least 97.5% and I could account for every call’s cost.

For each ordered pair, I chose the cheapest cutoff that qualified. I broke ties by lower p95 latency, then higher accuracy. If no cutoff qualified, I reported the most accurate one, breaking ties by lower cost and then lower p95.

Among the qualifying winners, I kept the cheapest route and the most accurate one. The RC4 corrections left both choices unchanged.

For the random comparison, I used calibration questions with a valid first answer. I calculated what it would cost to call Haiku on all of them. The fraction of that amount spent under the confidence rule became the probability of calling Haiku at random. This gave both rules the same expected backup cost on calibration. Actual test costs could differ.

## How I estimated uncertainty

I sampled eight whole test families with replacement from each category. For every question, I kept the route’s result paired with the standalone model’s result. I repeated this 2,000 times using Python random seed 419203 and took the 2.5th and 97.5th percentiles by nearest rank.

For each anonymous family, the aggregate file gives the number of questions and the difference in correct answers (route minus standalone), grouped by category. These figures let you repeat the calculation. Treat the intervals as descriptive because families share question structures and I made multiple comparisons.

## Timing and price

I used the charges OpenRouter reported. For Jev, I multiplied the observed input token count by TypeSafe’s study rate of $0.042 per million. I excluded infrastructure costs and account-specific discounts from my estimates. [TypeSafe pricing reference](https://help.typesafe.ai/articles/5187202169-how-much-does-jev-cost)

When a route called the backup, I counted both calls. Testing every route and control required more calls than running any one route would have.

In both runs, the recorded [Haiku](https://openrouter.ai/anthropic/claude-haiku-5.5) charges matched $0.10 per million input tokens and $0.50 per million output tokens. The [BaseTen GPT-OSS endpoint](https://openrouter.ai/api/v1/models/openai/gpt-oss-120b/endpoints) charged the same rates in the original comparison. By the confirmation run, both GPT-OSS rates had fallen 23%, to $0.077 for input and $0.385 for output.

GPT-OSS used 30,054 input tokens and 12,799 output tokens for the 128 confirmation questions. The bill came to $0.007241773. At the original rates it would have been $0.0094049. Holding the route cost at $0.00557856 and changing only the GPT-OSS price gives savings of 23.0% at the billed rates and 40.7% at the original rates.

### What the replay times include

RC4 uses the time the client recorded for the final scored attempt. For calls in sequence, I added the backup time only when the route used the backup. To simulate starting both calls together, I used the first model’s time if I could accept its answer immediately. Otherwise I used the slower of the two times. Both calculations exclude the time to run the router, queue requests and wait between retries.

The original replay included retry waits for new calls but omitted earlier capacity rejections for 60 valid GPT-OSS replies I recovered in another session. The corrected set includes 61 recoveries, one of them invalid. I also recorded the confirmation calls in a separate session.

For the 579 new GPT-OSS test calls I kept, p95 was 1.25 seconds for the final attempt and 1.56 seconds including retries. In metrics.json I report times including retries separately, with sample sizes, for new chat calls only. These measurements can’t establish a production deadline.

## Confirmation

I sent the same 128 questions to Jev, GPT-OSS and Haiku. I also gave Jev the choices alone with a generic instruction. None of the 512 calls needed a retry. OpenRouter reported $0.017412373 in charges. I estimated Jev’s cost at $0.004007598, including the control.

The [plan](confirmation.md) and [input digest](confirmation-lock.json) identify the generator, data and routing rules. The local commit and the first recorded attempt share the same timestamp to the second. I committed the plan to my private GitHub repository about 15 minutes later. The public repository starts with the release snapshot. The hashes let readers check that the files agree, but they can’t independently establish when I fixed the plan.

I used new inputs with the existing generators in seven categories. In logic, a label that appeared only once and a pair of matching final positions gave away 16/16 answers in the original audit, even without the questions.

I replaced the logic generator. Each of four blocks now pairs four prompts with the same choices in the same order. Each choice is correct once per block. Any fixed rule that sees only those choices will score exactly 4/16. I checked each answer by enumerating the possible lineups. This removes the shortcut I found, though the few templates I tested still limit how far the results generalize.

## Source attribution

I wrote four-choice questions using country names, capitals and regions from the World Bank Country API. For element properties, I used the PubChem Periodic Table of Elements from the National Center for Biotechnology Information, U.S. National Library of Medicine. The World Bank’s default license for its own open datasets is CC BY 4.0. I conducted the study independently of both data sources.

[World Bank Country API](https://datahelpdesk.worldbank.org/knowledgebase/articles/898590-country-api-queries) · [World Bank data licensing](https://datacatalog.worldbank.org/public-licenses) · [PubChem Periodic Table](https://pubchem.ncbi.nlm.nih.gov/ptable/) · [Kim et al., PubChem 2025 update](https://doi.org/10.1093/nar/gkae1059)

I’m independent of the providers. I name the models and endpoints so readers can tell exactly what I tested. TypeSafe, OpenRouter and the model and endpoint names belong to their respective owners.

[TypeSafe model reference](https://docs.typesafe.ai/models) · [OpenRouter provider routing](https://openrouter.ai/docs/guides/routing/provider-selection)

## Verify the results offline

Unpack the archive and run `python3 verify.py` with Python 3.10 or newer. The script uses the standard library to check the protocol and policy hashes, table counts, calibration choices, both bootstrap intervals, confirmation totals and cost savings. The [metrics file](metrics.json) includes the scores and timings.

The download leaves out the questions, answer keys, provider responses and collection scripts. The [GitHub repository](https://github.com/fatgeek/model-cascade-bench) includes the scripts and a generated v0.1 draft dataset with answer keys. I used a separate, corrected dataset for RC4. Those questions and the raw responses remain private.

The confirmation digest identifies the inputs without revealing the answers. To check individual decisions or recalculate the totals from the original calls, you need the response logs in the research workspace.
