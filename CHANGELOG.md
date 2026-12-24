# Changelog

## 0.5.0 (2026-12-24)

### Removed
- **Breaking:** the `cheap` mode (`flux-cheap`, `auto:cheap`, `X-Flux-Mode: cheap`, `FLUX_OS_DEFAULT_MODE=cheap`, `--mode cheap`). It lowered the quality bar, and in a live agent benchmark it often emailed the wrong person. Use `auto`, which already picks the cheapest model that clears the bar. For lower cost, `FLUX_OS_QUALITY_OFFSET` shifts the bar.

### Catalog, 2026-12-24 (38 models, was 35)
- Added `claude-opus-5-6`, `claude-sonnet-5-6`, `gpt-6.3-astra`, `gemini-helium` and `mistral-large-4`.
- Removed `gpt-4o` and `gpt-4o-mini` (OpenAI shutdown, 2027-01-14). Pinning either name still passes it through to OpenAI.
- `gpt-5.6-sol` is $5 / $30: its promotional $4 / $20 price ended.

### Fixed
- A follow-up turn that echoed the model's reasoning text (`reasoning_content`) was rejected by Groq and rerouted. It is now removed before the request is sent.
- A rejected Google API key (which Google reports as a 400) now reroutes to another provider instead of failing the request.
- In-process responses accept `model_dump(exclude_none=True)`, as OpenAI SDK objects do.
- Cost estimates and routing used the short-context price for any request size. Claude Haiku 5.5 (above 100k input tokens), Gemini 3.1 Pro (above 200k) and every OpenAI model (above 272k) now use their long-context price.
- `gemini-3.8-flash` switches to $1.50 / $7.50 on 2027-01-01 without a catalog update.
- With `tool_choice` `"required"` or a named tool, `auto` no longer picks models that reject forced tool use.

### Security
- **Auth bypass fixed:** when the ASGI server set `root_path` (for example `uvicorn --root-path /api`), the `/v1/*` and `/v1/flux/*` key checks were skipped. The prefix test now accepts either spelling of the path. Deployments using `root_path` should upgrade.
- `FLUX_OS_DISABLE` / `FLUX_OS_ONLY_MODELS` now also cover provider-prefixed spellings of a catalog model's upstream id (for example `groq/openai/gpt-oss-20b`), are case-insensitive, accept the upstream spelling, and warn at startup about entries that match nothing. Dated snapshots such as `gpt-4o-2024-08-06` are still separate model names; list them explicitly.
- Error text is scrubbed more thoroughly: keys passed to `FluxOS(api_keys=...)`, env vars ending `_TOKEN`/`_SECRET`, `xai-`, `key=` parameters, URL userinfo, `password`/`client_secret` fields, long unprefixed tokens, look-alike Unicode spellings and control characters. `FLUX_OS_DEBUG_ERRORS` responses are now scrubbed too.
- `max_tokens` is clamped even when `max_completion_tokens` is also sent.
- The `previous_response_id` history cap now measures estimated in-memory size instead of JSON bytes, so it bounds real memory. Fewer long conversations fit under the default cap.
- Host and Origin values containing `@`, `/`, `?` or `#` are refused in local mode. `x-flux-attempts` can no longer be forged through a model name.
- CI audits `requirements.lock` itself.

- Docs: production checklist now covers the admin key, firewalling and proxy rate limiting, plus an nginx example.

## 0.4.0 (2026-12-03)

### License
- Relicensed from MIT to FSL-1.1-MIT. Versions 0.3.0 and earlier remain available under MIT. Each FSL release converts to MIT two years after its release date.

### Security
- **Behavior change:** `create_app()` raises `RuntimeError` when there is no API key, `local_only` is false and `FLUX_OS_ALLOW_UNAUTHENTICATED` is not set. It used to serve with no authentication.
- Dashboard responses send a strict Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff` and `no-referrer`.
- Optional `FLUX_OS_ADMIN_KEY`: when set it is the only key for `/v1/flux/*`, and it does not open the model endpoints.
- README: production checklist.
- CI scans the full git history for secrets with a pinned gitleaks.
- The Docker image installs runtime dependencies from a hash-checked `requirements.lock`.
- `SECURITY.md` scope now covers the dashboard and its `/v1/flux/*` API.

### Changed
- `.gitignore` ignores `.env.*` (example, sample and template files are still tracked).
- README: the data-handling statement about disk writes now matches `FLUX_OS_USAGE_FILE`.

## 0.3.0 (2026-11-29)

### Added
- `benchmarks/n8n-email-agent/`: the live n8n agent benchmark behind the numbers below, with its results.
- Release workflow: a `v*` tag builds the package, creates the GitHub release, and (once enabled) publishes to PyPI.
- Local dashboard at `/dashboard`: spend by provider and model, monthly budget and projection, provider keys and a pause switch, per-provider health, errors and whether a fallback recovered them, recent requests with their fallback chain, and a route preview. Backed by `/v1/flux/status`, `/v1/flux/usage` and `POST /v1/flux/providers/{name}`; optional `FLUX_OS_USAGE_FILE` and `FLUX_OS_MONTHLY_BUDGET`.

### Security
- Request-size cap now counts bytes when a request is chunked even if it also sends `Content-Length` (h11).
- A provider key containing a control character is refused with a clear error instead of being echoed by an HTTP library error.
- Model names with C1 controls, zero-width or bidi marks, or Unicode line separators are rejected (they reached operator logs).
- Oversized unknown `tool_call_id`s are kept as a hash, so the cache is bounded in bytes, not only entries.
- `previous_response_id` follow-ups no longer modify the stored history turn.
- `docker-compose.yml` passes `FLUX_OS_DISABLE` / `FLUX_OS_ONLY_MODELS` and the new settings through.

### Fixed (agent workflows, found in a live n8n benchmark on 2026-11-29)
- **Gemini could not continue a tool loop another model started.** After a reroute (for example from gpt-oss after a Groq 429) Gemini 3 answered 400 "Function call is missing a thought_signature" 48 times out of 48. Assistant steps Gemini did not produce now carry Google's documented placeholder signature (`skip_thought_signature_validator`); Gemini's own signed steps are unchanged.
- **GPT-5.6 / 6.x can call tools.** OpenAI refuses function tools with reasoning on Chat Completions for these models, so they were `tools: false`. Tool requests for them now go to `/v1/responses` (stateless, `store: false`) and the reply, streamed or not, is translated back. Checked live for `gpt-6-luna`, `gpt-6.2-sol` and `gpt-6.2-astra` (`tests/test_live_openai_tools.py`, formerly `test_live_astra.py`).

### Changed (agent workflows)
- A model that answers 429 is tried last for `FLUX_OS_RATE_LIMIT_COOLDOWN` seconds (default 30; the provider's `Retry-After` wins), instead of first again on the next request. It is demoted, never dropped.
- Agent steps whose tools act on the world (tool names with send, delete, create, pay, transfer, book, ...; names starting with a read verb such as `get_` or `search_` don't count) use a quality bar of at least `FLUX_OS_ACTION_TOOL_BAR` (default 0.88; `0` turns it off). Claude Haiku 5.5 re-sent an already-sent email in 3 of 5 replays of one captured request; Sonnet 5.5 in 0 of 10.
- Effect in the benchmark (n8n AI agent sending emails, 120 runs across all providers / no Anthropic, auto / cheap / fast): 82 -> 101 correct runs; the trap-laden task went from 1-7/10 to 10/10 in auto and fast modes, with zero reroutes (66 before). Auto mode costs about $0.004-0.005 per run (was $0.001-0.002 with Anthropic, $0.0098 without). Cheap mode now uses `gpt-6-luna` and fell to 0-1/10 on the trap task (was 3-4/10): use auto for agents that send or change things.

### Changed
- Catalog refresh, 2026-11-29 (35 models, was 30). Sources and numbers in `docs/catalog-sources.md`.
  - Added `claude-fable-5-2` ($8/$40, cheaper and stronger than Fable 5.1), `gpt-6.2-sol` ($2/$10), `gpt-6.2-astra` ($8/$40), `gpt-6.1-terra` ($1/$5), `gemini-4-hydrogen` ($1.50/$7.50), `gemini-4-neon` ($3/$15), `gemini-4-carbon` ($4/$20, the price from 2026-12-01) and `gemini-3.5-flash-lite` ($0.30/$2.50, Google's replacement for 3.1 Flash-Lite).
  - Removed `gpt-5`, `gpt-5-mini` and `o3`: OpenAI shuts them down on 2026-12-11. Pinning those names still passes through to OpenAI until then.
  - Reasoning and tool-use ratings in the cheap tier re-ordered from Artificial Analysis' HLE / Terminal-Bench 4.0 numbers at each model's default effort: `gpt-6-luna`, `gpt-5.6-luna`, `gpt-oss-*`, `mistral-small-4`, `mistral-medium-3.5`, `gemini-3.1-flash-lite`, `gemini-3-flash-preview` and `gemini-3.8-flash` were rated at or above `claude-haiku-5-5` on reasoning while scoring below it. Mid-complexity reasoning prompts now go to a mid-tier model (the README's primes example moved from `gpt-6-luna` to `gpt-6.1-terra`, about 10x the estimated cost).
  - The three new GPT-6.x models are `tools: false`, like their siblings (Chat Completions rejects function tools with reasoning effort). Not live-tested.
- Mistral ratings recalibrated (2026-11-05): five cells, see `docs/catalog-sources.md`.
- Catalog refresh, 2026-10-25. Every price in `models.json` matched the provider's official page, so no price changed. Sources and the rating method are in `docs/catalog-sources.md`.
- Quality ratings: `claude-haiku-4-5`, `claude-sonnet-5` and `claude-opus-5` were exact copies of their successors' rows. They are now rated below `claude-haiku-5-5`, `claude-sonnet-5-5` and `claude-opus-5-5` on code, reasoning and tool use, following the published Terminal-Bench 4.0 / FrontierCode / HLE numbers. Reasoning now follows HLE-with-tools (Opus 5.5 > Fable 5.1 = Astra > Opus 5; Astra was top at 0.97). `gpt-6-luna` is rated above `gpt-5.6-luna` and below `claude-haiku-5-5` on code generation. Ordering is sourced; the size of each adjustment is a judgement.
- Because of that, the README's hardest example (the Rust hash map) now routes to `gpt-oss-120b` (Groq) instead of `gpt-6-luna`; the README lines were updated, not the test.
- `gemini-3.8-flash` is listed at 36 s (was 20 s): it measured 36 to 94 s on a trivial tool call on Google's free tier. Re-measure on a paid key.
- `claude-sonnet-4-6` max output is 128,000 (was 64,000); `mistral-large-3` and `mistral-medium-3.5` accept image input (Mistral's model pages list it). README disclaimer date is 2026-10-25.
- README no longer says tool calls work "across every provider". It now states what the mocked tests cover and that no provider has been checked live.
- Added `tests/test_live_astra.py` (function call, streaming function call, tool loop against the real API). They skip without `OPENAI_API_KEY` and have not been run. OpenAI's model page lists function calling for Astra, but a live run on 2026-10-25 got a 400 from Chat Completions when tools were sent. `gpt-6-astra` stays `tools: false`; the tests document the behaviour. Its `function_calling` rating (0.93) is the model's general ability and has no effect on routing while tools are excluded.

### Fixed
- Streamed tool calls now always carry an `index`. Gemini's OpenAI-compatible stream omits it and sends each parallel call whole, so OpenAI-format clients merged two calls into one invalid JSON string, and the Anthropic Messages path kept only the first call and ended the turn with `end_turn` (an agent loop stopped). Found in a live run; the mocked Gemini stream had always included `index`, so the suite never saw it.
- Two gpt-oss-on-Groq glitches now reroute like any other model failure instead of reaching the client as a 400: "model called a tool" (a tool that was never offered; about 1 in 4 `/v1/responses` turns in a live run) and "tool call validation failed" (the model leaked `<|channel|>commentary` into a tool name).
- Removed `gemini-2.5-pro` from the catalog: Google now answers 404 "no longer available to new users", so it only wasted a reroute attempt. Pinning `gemini-2.5-pro` still passes through for keys that have access.
- `gemini-3.8-flash` is listed at 20 s instead of 0.7 s. On Google's free tier it took 27 to 85 s for a trivial request, which made `flux-fast` pick it. Re-measure on a paid key.
- `flux-fast` (and `X-Flux-Mode: fast`) no longer sends every request to `claude-fable-5-1` when an Anthropic key is set. Its `latency_ms` was listed below Haiku's, so the most expensive model won every latency ranking, even for "hi". It is now listed as Anthropic's slowest model.
- Removed `o4-mini`, which OpenAI shuts down on 2026-10-23.
- Claude 4.7 and later (every 4.7+/5.x entry in the catalog, and unlisted `claude-*` names that match) accept only default sampling values, so a client's `temperature=0.2` or `top_p` made Anthropic answer 400, which is not rerouted. `drop_params` now applies on the Anthropic path too (it only did for OpenAI-shaped providers), and those models drop `temperature` / `top_p`. Claude Sonnet 4.6 and Haiku 4.5 still receive them.
- `/openapi.json` is no longer served; it was reachable without the API key.

### Security
- `FLUX_OS_DISABLE=<model id>` (and `FLUX_OS_ONLY_MODELS`) now also cover pass-through spellings of the same model: `openai/gpt-4o`, `OPENAI/gpt-4o` and `GPT-4o` are refused when `gpt-4o` is disabled, and `openai/gpt-5-mini` is accepted when `gpt-5-mini` is allow-listed. Matching is case-insensitive. Before, a client with the API key could reach a model the operator had switched off by prefixing its provider.
- A client hanging up mid-request (aborted or half-open POSTs) no longer writes a `ClientDisconnect` stack trace to the server log per connection. It answers 499 quietly, so a flood of half-open connections can't flood the log.
- **Classifier ReDoS**: the multi-part-list regex (`^\s*...` with `re.M`) was quadratic on runs of newlines or whitespace, so one 60 KB request stalled the server for 10 to 16 seconds. It is linear now, and pattern matching reads at most 12k characters from each end of a prompt (a 1 MB prompt routed in 1.3 s before, about 35 ms now).
- **Pinned models bypassed `FLUX_OS_DISABLE` / `FLUX_OS_ONLY_MODELS`.** Sending `model: "gpt-5"` or `"claude-opus-4-7"` (or any pass-through name) reached the provider even when the operator had switched it off. Pins are now checked against the same lists.
- **Browser CSRF and DNS rebinding against a keyless loopback server.** A web page could POST `text/plain` JSON to `localhost:8000` (no CORS preflight) and spend the user's credits. Without `FLUX_OS_API_KEY`, `flux-os serve` on loopback now refuses requests whose `Host` or `Origin` is not a loopback name (extend with `FLUX_OS_ALLOWED_HOSTS`).
- A `model` containing CR/LF or other control characters is rejected with 400 (it aborted the response after the upstream call was made); `x-flux-*` header values are printable ASCII.
- `service_tier`, `store`, `plugins`, `models`, `route`, `provider`, `transforms` and `base_url` are no longer forwarded from clients, and `n` above 8 is rejected (they raise the operator's bill or change retention).
- Upstream error text in the server log is masked (key-shaped strings and the configured key values).
- `docker compose up` now fails fast with a clear message when `FLUX_OS_API_KEY` is unset, instead of restart-looping. Dependabot also watches the Docker base image; `.dockerignore` excludes `.env.*`, keys, tests and examples.
- `gpt-6-astra` is no longer marked `tools: true`. OpenAI requires the Responses API for
  GPT-6 Astra tool calling, and flux-os only speaks Chat Completions to OpenAI, so tool
  requests routed to Astra would have failed upstream. Requests that include tools now skip
  Astra; requests without tools can still use it. Pinning `model="gpt-6-astra"` with tools is
  still honoured as-is and will hit that upstream limit until a Responses adapter exists.

### Added
- Catalog refreshed against each provider's docs on 2026-10-22: `claude-haiku-5-5` ($0.10/$0.50), `claude-sonnet-5-5` ($2/$10), `claude-opus-5-5` ($4/$20), `gpt-6-luna` ($0.10/$0.50) and `gpt-6.1-sol` ($2/$10). The two GPT-6 entries are `tools: false` (Responses-only tool calling, like `gpt-6-astra`). **Their quality ratings are provisional**: each copies its predecessor's ratings (`gpt-6.1-sol` is `gpt-6-astra` minus 0.02) until there is benchmark data. `gpt-6-luna` is cheaper than `gpt-oss-120b`, so with OpenAI and Groq keys it now takes some traffic that went to Groq.
- `tests/test_catalog_sanity.py` also pins: no model is listed faster than a provider-mate that costs a tenth as much, no model stays in the catalog past an announced shutdown date, and a successor is never rated below its predecessor on code and reasoning.
- `tests/test_catalog_sanity.py`: easy prompts never land on the priciest model in any mode, and catalog entries are well formed.

### Deprecation watch (still routable, remove when they shut down)
- `gpt-5`, `gpt-5-mini`, `o3`: 2026-12-11. `gpt-4o`, `gpt-4o-mini`: 2027-01-14. `claude-haiku-4-5-20251001`: retirement "not sooner than" 2026-10-15.
- `gemini-3.8-flash` list price doubles on 2027-01-01 ($0.75/$3.75 to $1.50/$7.50).
- `gpt-5.6-sol` is on promotional pricing ($4/$20) "at least through 2026-11-21". OpenAI describes it as 20% / 33% off, which implies a regular $5/$30.
- `gemini-3.1-flash-lite`: shutdown 2027-05-07 (replacement `gemini-3.5-flash-lite`, not yet in the catalog).
- Not yet announced for shutdown, earliest possible retirement: `claude-opus-4-7` 2027-04-16, `claude-opus-5` 2027-07-24, `claude-fable-5-1` 2027-09-01, `claude-opus-5-5` 2027-09-22, `claude-sonnet-5-5` 2027-09-28, `claude-haiku-5-5` 2027-10-07. `claude-haiku-5-5` is $0.50/$2.50 for prompts over 100k tokens (catalog lists the $0.10/$0.50 base tier); `gemini-3.1-pro-preview` is $4/$18 over 200k; GPT-6/5.6 models are 2x input / 1.5x output over 272k.

## 0.2.0
Fixes from a routing evaluation (real providers, stub upstreams).

### Fixed
- Anthropic Messages path no longer breaks Gemini 3 tool loops: the `thought_signature` round-trips on `tool_use` blocks (streaming and not, parallel calls too) and is remembered server-side for clients that strip unknown fields. A "missing thought_signature" 400 is now reroutable.
- Type-invalid input (`"model": 5`, `"max_tokens": "abc"`, ...) returns 400, not 500, on every endpoint.
- Empty replies from reasoning models that spend all of `max_tokens` on hidden reasoning (`finish_reason: length`) now reroute, or return a clear error. Non-streaming only.
- Catalog: gpt-oss-120b reasoning rating 0.86, gpt-oss-20b 0.80 (the 120b leads on MMLU, GPQA, HLE and Tau-Bench in OpenAI's model card).

### Added
- Reroute observability: a stderr line per reroute, an `x-flux-attempts` header, `x-flux-*` headers on upstream errors.
- Quality-bar tolerance band, `FLUX_OS_QUALITY_TOLERANCE` (default 0.02; `0` restores the strict bar).
- Pinned catalog models whose context window the input exceeds now fail with a loud 400 (`FLUX_OS_ALLOW_OVERSIZE=1` opts out).
- Unknown tool_call_ids are logged once.

### Behaviour change to know about
- The 0.02 tolerance sends noticeably more traffic to the cheapest adequate model than 0.1.0 did.

### Docs
- README examples are now checked by tests; notes on single-instance tool loops, mid-loop reroutes, and tier-gated models.
