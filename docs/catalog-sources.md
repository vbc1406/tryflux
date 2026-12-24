# Catalog sources

Prices, context windows and capability flags in `flux_os/models.json` were checked against vendor pages on **2026-10-25**. Ratings are editorial. Where a source was only a search-result excerpt, or a figure could not be verified, the entry below says so.

## How ratings are set

Providers publish different agentic benchmarks for different models (Terminal-Bench 4.0, FrontierCode,
DeepSWE, Humanity's Last Exam, GDPval, ...), and almost none publish all of them for every model. A
0-1 rating per task therefore cannot be computed from a formula. What the benchmarks do support is
**ordering**: if one model clearly beats another on the benchmark that maps to a task, it must be
rated higher on that task. This refresh enforced that ordering where a published number exists, and
left every other rating alone. The size of each adjustment is a judgement, not a derived number.
`tests/test_catalog_sanity.py` pins the orderings below.

Benchmark-to-task mapping used: reasoning = Humanity's Last Exam (with tools) and science evals;
code_generation / code_review = Terminal-Bench 4.0, FrontierCode, DeepSWE, CursorBench;
function_calling = the same agentic evals; analysis = GDPval-AA / Vals Index. The classic
GPQA / SWE-bench Verified / BFCL / MMLU-Pro / MRCR numbers are not in the 2026 model cards for the
current models, so they were not used.

### Published numbers behind the rating changes

| Comparison | Numbers | Source |
|---|---|---|
| Haiku 5.5 vs Haiku 4.5 vs GPT-6 Luna | Terminal-Bench 4.0 39.2 / 0.0 / 16.4; FrontierCode 1.1 46.4 / - / 42.4; HLE (no tools) 45.9 / 10.2 / -; GDPval-AA 1620 / 735 / 1437 | https://www.anthropic.com/news/claude-haiku-5-5 |
| Sonnet 5.5 vs Sonnet 5 vs Opus 5.5 | Terminal-Bench 4.0 70.6 / 10.3 / 66.4; CursorBench 55.5 / 34.1 / 57.8; HLE (tools) 64.5 / 54.9 / 67.7; GDPval-AA 1844 / 1449 / 1846 | https://www.anthropic.com/news/claude-sonnet-5-5 |
| Opus 5.5 vs Fable 5.1 vs Opus 5 vs GPT-6 Astra vs GPT-5.6 Sol | Terminal-Bench 4.0 66.4 / 55.8 / 52.3 / 57.9 / 37.3; FrontierCode 54.4 / 50.3 / 48.0 / 53.3 / 47.5; HLE (tools) 67.7 / 65.6 / 63.6 / 57.2 / -; GDPval-AA 1846 / 1735 / 1708 / 1542 / 1588 | https://www.anthropic.com/news/claude-opus-5-5 |
| GPT-6 Astra HLE (tools) | 57.2 (same figure in OpenAI's own table) | https://openai.com/index/gpt-6-astra/ (search-result excerpt) |
| GPT-6 Luna vs GPT-5.6 Luna / Sol | DeepSWE v1.1 66.6 (max effort); "exceeds GPT-5.6 Sol (medium) at one tenth of its cost" | https://openai.com/index/introducing-gpt-6-sol-and-luna/ |
| Gemini 4 Argon vs Astra / Fable 5.1 / Opus 5.5 | DeepSWE v1.1 77.9 / 74.1 / 67.4 / 74.2; Terminal-Bench 4.0 57.4 / 58.2 / 57.9 / 66.4; GraphWalks 256k-1M 84.2 / 71.8 / 65.0 / 66.8 | https://deepmind.google/models/model-cards/gemini-4-argon/ |
| gpt-oss-120b / 20b | MMLU 90.0 / 85.3; SWE-bench Verified 62.4 / 60.7 | https://console.groq.com/docs/model/openai/gpt-oss-120b , .../gpt-oss-20b |

Vendors disagree on competitors' numbers (Anthropic lists Astra at 57.9 and Fable 5.1 at 55.8 on
Terminal-Bench 4.0; Google lists 58.2 and 57.9). Each model's own vendor is treated as authoritative
for that model only where possible.

### Rating changes made (all ordinal)

- `claude-haiku-4-5-20251001`: code_generation, code_review, reasoning, function_calling, analysis, general, long_document lowered. It was an exact copy of Haiku 5.5's row.
- `claude-sonnet-5`: code_generation, code_review, reasoning, function_calling, analysis, general lowered. It was an exact copy of Sonnet 5.5's row. Code is now below Haiku 5.5 because Sonnet 5 scored below it on Terminal-Bench and FrontierCode.
- `claude-opus-5`: code_generation, code_review, reasoning, function_calling, analysis, general lowered slightly (copy of Opus 5.5's row).
- reasoning re-ordered to follow HLE-with-tools: Opus 5.5 0.96 > Fable 5.1 0.95 = Astra 0.95 > Opus 5 0.94 (Astra was 0.97, the top, despite scoring lowest of these on HLE; it still leads Terminal-Bench-Science in OpenAI's and Google's tables, so it was lowered to 0.95, not further).
- `gpt-6-luna` code_generation 0.85 and `gpt-5.6-luna` 0.83: GPT-6 Luna ahead of 5.6 Luna, both behind Haiku 5.5.

## Per-model sources

Price, context window, max output and capability flags come from the vendor pages below (all fetched
2026-10-25). "Prices" = Standard, non-batch, non-cached, shortest-context tier.

### Anthropic
- Prices: https://platform.claude.com/docs/en/about-claude/pricing
- Specs: https://platform.claude.com/docs/en/models/overview and per-model pages `.../models/<slug>/overview` (fable-5-1, opus-5-5, sonnet-5-5, haiku-5-5, opus-5, sonnet-5, opus-4-7, sonnet-4-6, haiku-4-5)
- Lifecycle: https://platform.claude.com/docs/en/about-claude/model-deprecations
- Ratings: the three announcement pages above. `claude-fable-5-1`, `claude-opus-4-7`, `claude-sonnet-4-6`: no new data beyond the Opus 5.5 table; ratings unchanged.

### OpenAI
- Prices: https://developers.openai.com/api/docs/pricing (and the per-model page for models that are no longer on the pricing table)
- Specs, endpoints, function calling / structured outputs: https://developers.openai.com/api/docs/models/<id> for gpt-6-astra, gpt-6.1-sol, gpt-6-luna, gpt-5.6-sol, gpt-5.6-terra, gpt-5.6-luna, gpt-5.5, gpt-5, gpt-5-mini, o3, gpt-4o, gpt-4o-mini
- Lifecycle: https://developers.openai.com/api/docs/deprecations
- Ratings: see table above. `gpt-6.1-sol` and `gpt-6-luna` (all tasks except code_generation) are still **provisional**: OpenAI's 6.1 Sol launch page only shows charts with no extractable numbers.

### Google
- Prices: https://ai.google.dev/gemini-api/docs/pricing
- Specs: https://ai.google.dev/gemini-api/docs/models/<id>
- Lifecycle: https://ai.google.dev/gemini-api/docs/deprecations
- Ratings: no new data for the four catalog models; unchanged.

### Groq
- Specs and prices: https://console.groq.com/docs/model/openai/gpt-oss-120b and `.../gpt-oss-20b`; lifecycle https://console.groq.com/docs/deprecations (neither model is listed).

### Mistral
- Specs and prices: https://docs.mistral.ai/models/mistral-large-3-25-12, `.../mistral-medium-3-5-26-04`, `.../mistral-small-4-0-26-03`; lifecycle https://docs.mistral.ai/getting-started/models/models_overview/ (Deprecated section).
- Mistral publishes no max-output limit and no benchmark table on these pages: `max_output_tokens` and all ratings for the three Mistral models are unverified and unchanged.

## Not added (confirmed facts, ratings missing)

- `gemini-4-argon`: stable, 1,048,576 context, 65,536 default output (up to 1,048,576 with long decode), function calling, structured outputs, image input. $2 / $10 through 2026-11-30, **$4 / $20 from 2026-12-01**. The model card has no per-task data for most of the 14 tasks.
- `gemini-3.5-flash-lite`: stable, 1,048,576 / 65,536, tools, structured outputs, image input, $0.30 / $2.50. Google names it the replacement for `gemini-3.1-flash-lite` (shutdown 2027-05-07).
- `gemini-3.6-flash`: listed at $0.75 / $3.75 (rising to $1.50 / $7.50 on 2027-01-01); the model page was not read.
- `claude-opus-4-8` ($5 / $25), Fable 5, Mythos 5 / 5.1: on the pricing page; not checked for API availability.
- `mistral-large-4` (public preview since 2026-10-06, $1.36 / $4.18, 1M context): the exact API id and max output are not stated.

## 2026-11-05: Mistral rating deltas (nothing else changed)

The 2026-10-25 refresh left the Mistral ratings alone (no primary-source numbers then). Third-party leaderboard
numbers (Vals AI, Artificial Analysis) were used for these five cells only; the Anthropic/OpenAI/Google ratings
were deliberately NOT touched (already ordered from vendor numbers; `test_catalog_sanity.py` pins that).

| Model | Cell | Old -> new | Evidence |
|---|---|---|---|
| mistral-medium-3.5 | code_review | 0.78 -> 0.76 | SWE-bench 66.4% on Vals (vendor claims 77.6% Verified); Haiku 4.5 (73.3%) is 0.80 |
| mistral-medium-3.5 | analysis, classification | 0.82 -> 0.79, 0.84 -> 0.82 | MMLU-Pro 75.3% on Vals, below Mistral Large 3's 79.8% |
| mistral-large-3 | code_review | 0.70 -> 0.62 | SWE-bench 41.4% on Vals; AA Coding Index 20.1 |
| mistral-small-4 | code_generation | 0.75 -> 0.80 | Mistral (vendor) says it beats gpt-oss-120b on LiveCodeBench; AA Coding Index 26.6 > Large 3's 20.1. Low confidence |

## 2026-11-29 refresh

All vendor pages below were read on 2026-11-29. Prices are Standard, non-batch, shortest-context tier.

### Lifecycle and price changes since 2026-10-25

| Change | Source |
|---|---|
| `gpt-5`, `gpt-5-mini`, `o3` shut down 2026-12-11: **removed** | https://developers.openai.com/api/docs/deprecations |
| `gpt-4o`, `gpt-4o-mini` shut down 2027-01-14 (replacement `gpt-6-luna`): kept for now, `test_models_past_their_announced_shutdown_are_removed` forces removal | same |
| `mistral-large-3` (`mistral-large-2512`) and `mistral-medium-3.5` deprecated, retire 2027-04-30: kept | https://docs.mistral.ai/models |
| `gemini-3.8-flash` rises to $1.50 / $7.50 on 2027-01-01 (listed price $0.75 / $3.75 kept until then) | https://ai.google.dev/gemini-api/docs/pricing |
| `gemini-4-carbon` / `gemini-4-argon` rise from $2 / $10 to **$4 / $20 on 2026-12-01**; Carbon entered at $4 / $20 | same |
| `gpt-5.6-sol` promotional pricing ends 2026-11-30; OpenAI's page does not state the price after it. Kept at $4 / $20; re-check in December | https://developers.openai.com/api/docs/models/gpt-5.6-sol |
| `claude-haiku-4-5-20251001`: still Active (retirement "not sooner than 2026-10-15", no deprecation notice); `claude-opus-4-5` deprecated 2026-11-23 (not in catalog) | https://platform.claude.com/docs/en/about-claude/model-deprecations |
| Anthropic API version `2026-10-21` removes `temperature` / `top_p` / `top_k`. flux-os sends `anthropic-version: 2023-06-01`, where the existing `drop_params` handling still applies | same |
| Groq: `gpt-oss-120b` / `gpt-oss-20b` not deprecated | https://console.groq.com/docs/deprecations |

### New models

| Model | Price | Context / max output | Specs source |
|---|---|---|---|
| `claude-fable-5-2` | $8 / $40 | 1M / 128K | https://platform.claude.com/docs/en/about-claude/models/overview |
| `gpt-6.2-astra` | $8 / $40 | 1.05M / 128K | https://developers.openai.com/api/docs/models |
| `gpt-6.2-sol` | $2 / $10 | 1.05M / 128K | same |
| `gpt-6.1-terra` | $1 / $5 | 1.05M / 128K | same |
| `gemini-4-hydrogen` | $1.50 / $7.50 | 1,048,576 / 65,536 | https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen |
| `gemini-4-neon` | $3 / $15 | 1,048,576 / 65,536 (assumed same as Hydrogen; Neon's page not read) | pricing page |
| `gemini-4-carbon` | $4 / $20 | 1,048,576 / 65,536 (assumed, page not read) | pricing page |
| `gemini-3.5-flash-lite` | $0.30 / $2.50 | 1,048,576 / 65,536 | 2026-10-25 notes above |

The three GPT-6.x additions are `tools: false` by analogy with the other GPT-5.6/6.x models (Chat Completions
rejected function tools with reasoning effort in the 2026-10-25 live run). Not live-tested.

Not added: `gemini-4-argon` (at $4 / $20 from 2026-12-01 it is beaten by Hydrogen and Neon on price and on the
Artificial Analysis index); `claude-mythos-5-2` (same price as Fable 5.2); `mistral-large-4` (`mistral-large-4-0`,
model page 404, price and max output unverified); `gpt-6-sol`, `claude-opus-4-8` (not checked).

### Benchmarks used for ratings

One cross-vendor source was used for ordering: the **Artificial Analysis leaderboard** (Intelligence Index v5.0.2,
read 2026-11-29 through its data API), at each model's **default effort** (Anthropic's documented defaults:
Fable 5.2 high, Opus 5.5 medium, Sonnet 5.5 high, Haiku 5.5 medium; OpenAI medium; Gemini 4 high).

| Model (default effort) | AA index | Terminal-Bench 4.0 | HLE | GDPval-AA |
|---|---|---|---|---|
| Claude Fable 5.2 (high) | 61.9 | 0.595 | 0.661 | 1719 |
| Gemini 4 Carbon (high) | 60.1 | 0.651 | - | 1733 |
| Gemini 4 Neon (high) | 59.8 | 0.616 | - | - |
| GPT-6.2 Astra (medium) | 57.0 | 0.585 | - | - |
| GPT-6.2 Sol (medium) | 52.4 | 0.560 | - | - |
| Gemini 4 Hydrogen (high) | 51.0 | 0.540 | - | - |
| Claude Opus 5.5 (medium) | 48.3 | 0.525 | 0.547 | 1590 |
| Claude Sonnet 5.5 (high) | 41.5 | 0.439 | 0.458 | 1551 |
| GPT-6.1 Terra (medium) | 38.1 | 0.323 | 0.402 | 1325 |
| Claude Haiku 5.5 (medium) | 24.6 | 0.151 | 0.337 | 1283 |
| GPT-6 Luna (medium) | 18.5 | 0.025 | 0.282 | 1271 |
| Gemini 3.5 Flash-Lite | 11.7 | 0.010 | 0.188 | 995 |
| Gemini 3.1 Pro Preview | - | 0.040 | 0.470 | 799 |
| gpt-oss-120b (high) | 3.8 | 0.000 | 0.196 | 616 |
| gpt-oss-20b (high) | - | 0.000 | 0.109 | 347 |
| Mistral Medium 3.5 | 4.6 | 0.000 | 0.137 | 769 |
| Mistral Small 4 (reasoning) | 4.3 | 0.000 | 0.098 | 369 |

Vendor tables used alongside it:
- Fable 5.2 vs Fable 5.1 / Opus 5.5 / GPT-6 Astra / Gemini 4 Carbon: FrontierCode 2.0 49.1 / 32.4 / 45.5 / 42.8 / 41.1;
  FrontierSWE v2 69.9 / 56.3 / 62.3 / 65.5 / 61.2; HLE (tools) 74.2 / 65.6 / 67.7 / 57.2 / -.
  https://www.anthropic.com/claude-fable-and-mythos-5-2
- Gemini 4 Neon vs Opus 5.5 vs GPT-6.2 Sol: Terminal-Bench 4.1 65.2 / 65.8 / 61.5; Terminal-Bench-Science 70.5 / 63.3 / 68.0;
  CursorBench 4.1 Neon 65.4 vs Opus 58.1. https://deepmind.google/models/model-cards/gemini-4-neon/
- Gemini 4 Hydrogen vs Sonnet 5.5 vs GPT-6.1 Terra: Terminal-Bench 4.1 57.0 / 63.9 / -; HLE-Diamond 58.8 / 53.3 / 47.3;
  OSWorld-2.1 77.6 / 83.9 / 74.2; Agents' Last Exam 71.6 / 60.4 / 69.8. Hydrogen 57.0 vs 3.8 Flash 18.2 on Terminal-Bench 4.1.
  https://deepmind.google/models/model-cards/gemini-4-hydrogen/
- GPT-6.2 Astra / Sol: +5.2 points on Agents' Last Exam and +9 on Terminal-Bench-Science over GPT-6 Astra; Sol within
  0.5 of Astra on FrontierCode 2.0. https://openai.com/index/introducing-gpt-6-2-astra-sol/ (charts; figures from the text)

### Rating changes (ordinal, sizes are judgement)

- New models are placed by the tables above: Fable 5.2 is top on code and reasoning (0.98); Carbon/Neon/6.2 Astra sit
  with Opus 5.5; 6.2 Sol sits above Sonnet 5.5 and below 6.2 Astra; Hydrogen sits beside Sonnet 5.5 (above on
  reasoning and analysis, below on code, as Google's own card shows); 6.1 Terra sits between Haiku 5.5 and Sonnet 5.5;
  3.5 Flash-Lite copies 3.1 Flash-Lite's row except reasoning.
- reasoning re-ordered by HLE: `gpt-6-luna` 0.88 -> 0.76, `gpt-5.6-luna` 0.88 -> 0.74, `gpt-oss-120b` 0.86 -> 0.73,
  `gpt-oss-20b` 0.80 -> 0.66, `mistral-medium-3.5` 0.78 -> 0.70, `mistral-small-4` 0.70 -> 0.66, `gemini-3.1-pro-preview`
  0.93 -> 0.90. Each of these was rated at or above a model that beats it on HLE.
- No HLE number, ordered by successor / AA index: `gemini-3.1-flash-lite` 0.85 -> 0.70 (below its successor 3.5
  Flash-Lite), `gemini-3.8-flash` 0.89 -> 0.82 (AA index 31, near Haiku 5.5 at high effort, far below Hydrogen),
  `gemini-3-flash-preview` 0.90 -> 0.78, `gpt-6.1-sol` 0.95 -> 0.93, `gpt-5.6-sol` 0.95 -> 0.92 and `gpt-5.6-terra`
  0.91 -> 0.86 (each below its successor).
- function_calling by Terminal-Bench 4.0: `gpt-6-luna` 0.85 -> 0.82 and `gpt-5.6-luna` 0.85 -> 0.80 (below Haiku 5.5's
  0.84); `gemini-3.8-flash` and `gemini-3-flash-preview` 0.86 -> 0.82 (3.8 Flash is a third of Hydrogen on
  Terminal-Bench 4.1). Code generation for those two Gemini models 0.87 / 0.86 -> 0.85.
- analysis: `gpt-6-luna` 0.86 -> 0.81, `gpt-5.6-luna` 0.86 -> 0.80 (below Haiku 5.5 on GDPval-AA).

Effect on routing: reasoning prompts of mid complexity no longer land on the $0.10 tier. The README's primes example
now picks `gpt-6.1-terra` ($1 / $5) instead of `gpt-6-luna`. Revert the reasoning cells above if cost matters more
than the HLE ordering for your workload.

## 2026-12-24 refresh

No live provider calls were made (no working keys), so none of the added models is live-tested.

### Price and lifecycle

| Change | Source |
|---|---|
| Long-context tiers: OpenAI above 272K input tokens pays 2x input, 1.5x output | per-model pages `developers.openai.com/api/docs/models/<id>` |
| Claude Haiku 5.5 above 100K input tokens: $0.50 / $2.50 | https://platform.claude.com/docs/en/about-claude/pricing |
| Gemini 3.1 Pro above 200K: $4 / $18; Gemini 3.8 Flash $1.50 / $7.50 from 2027-01-01 | https://ai.google.dev/gemini-api/docs/pricing |
| `gpt-5.6-sol`: $5 / $30 | https://developers.openai.com/api/docs/models/gpt-5.6-sol |
| Forced tool use returns 400 on Fable 5.x, Opus 5.5 / 5.6, Sonnet 5.5 / 5.6 | https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools |
| `gpt-4o`, `gpt-4o-mini` removed ahead of the 2027-01-14 shutdown | https://developers.openai.com/api/docs/deprecations |

### Added

| Model | Price | Context / max output | Source |
|---|---|---|---|
| `claude-opus-5-6` | $4 / $20 | 1M / 128K | https://platform.claude.com/docs/en/about-claude/pricing |
| `claude-sonnet-5-6` | $2 / $10 | 1M / 128K | https://platform.claude.com/docs/en/models/sonnet-5-6/overview |
| `gpt-6.3-astra` | $8 / $40 | 1.05M / 128K | https://developers.openai.com/api/docs/models/gpt-6.3-astra |
| `gemini-helium` | $1.50 / $7.50 | 1,048,576 / 65,536 | https://ai.google.dev/gemini-api/docs/models/gemini-helium |
| `mistral-large-4` (`mistral-large-4-0`) | $0.70 / $2.10 | 1M / **32,768 assumed**, not published | https://docs.mistral.ai/models/mistral-large-4-0 |

`claude-opus-5-6` needs 30-day data retention unless the organisation is eligible for zero data retention.

Not added: Mistral 5 Flash and Nano (public preview).

### Ratings

Anthropic's launch table (https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6), Terminal-Bench 4.1 /
FrontierCode 2.0 / AA Intelligence Index v5.1: Opus 5.6 73.0 / 57.6 / 65; Sonnet 5.6 67.9 / 52.1 / 59;
GPT-6.3 Astra 67.3 / 44.1 / 61; Gemini Helium 60.0 / 37.0 / 55. Mistral Large 4 (Artificial Analysis, high
effort): Terminal-Bench 4.1 24.7, index 24. Sizes of the steps are judgement; all five are provisional.
