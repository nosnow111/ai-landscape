# AI Landscape Dashboard

## What this project does
A static website that auto-generates AI ecosystem intelligence using an automated dual-model pipeline.
Claude Opus 5.6 is the primary generator; GPT-6 Luna acts as a critic on ranked sections; deterministic
stages handle research, validation, and build. GitHub Actions runs on a monthly + twice-daily schedule
and commits the result to GitHub Pages.

## Working rules (git sync)
A GitHub Actions bot (daily news + monthly full refresh) commits to `main` on its own schedule,
so the local checkout goes stale quickly and editing stale files causes rebase conflicts.

- **Before making any changes:** sync with origin first — `git pull --rebase origin main`
  (stash or commit local work first if the tree is dirty). If the incoming commit is a full
  refresh that regenerated `content/*.json`, prefer the freshly-generated content and re-apply
  any manual edits on top of it, then rebuild (`python pipeline.py --only=build`).
- **When the work is done:** commit in logical groups and `git push origin main` so local and
  GitHub stay in sync. Leave `content/vendor_news_cache.json` (auto-managed) and local `runs/*.json`
  logs out of commits.

## Exit checklist (in addition to the global one)
1. If the pipeline, sources, schedule, costs or sections changed, update `docs/about.html`
   and `docs/technical.html`, along with README, CHANGELOG and this file.
2. If the version changed, update it in `docs/about.html`, `docs/technical.html` (2 places)
   and `templates/index.html`, then rebuild.
3. Commit and push to `main`, leaving out `content/vendor_news_cache.json`, `checkpoints/`
   and `runs/*.json`.
4. Confirm the live site shows the change.

## Project structure
```
pipeline.py          # Orchestrator: research → generate → validate → build (with checkpoints)
generator.py         # Calls Claude Opus + GPT-6 Luna → writes content/*.json
research.py          # Web search (Firecrawl → Tavily → Serper) — runs before generation for live grounding
validate_links.py    # Validates all URLs via Claude Haiku; auto-fixes only broken (404) links; --grounding flag
build.py             # Reads content/*.json → renders docs/index.html via Jinja2
news_utils.py        # News dedupe + rolling vendor cache, shared by both build scripts
build_standalone.py  # Generates self-contained offline HTML (standalone.html, about-standalone.html)
schemas.py           # Pydantic v2 models for all 22 sections; validate_section() used in generator retry loop
eval.py              # Eval harness: golden set, structure checks, Jaccard stability, semantic diff gate
run_log.py           # Structured per-run observability: LLM call log, token counts, cost estimate, stage timings
rename_watch.py      # Monthly watcher: detects renamed/acquired/discontinued products → opens a GitHub issue (report-only)
rename_watch_ack.json # False positives and old news the watcher should stop flagging
vendor_changelogs.json # Changelog links shown to readers on the news page
product_changes.json # Confirmed renames, buyouts, shutdowns: dashboard table, prompts and watcher
product_changes.py   # Reads product_changes.json for the build scripts, generator and watcher
candidates.json      # Tools a ranked section must rank or explain leaving out (code_tools and video_gen so far)
config.json          # Site identity: title, author, tagline, about URL — used by build scripts
url_overrides.json   # Permanent fix/skip registry for known problem URLs
include.json         # Whitelist of authoritative domains the auto-fixer may use for replacements
templates/index.html # Tailwind CSS dashboard with tab navigation
content/             # Auto-generated JSON files (committed by GitHub Actions)
docs/                # Auto-generated static site (served by GitHub Pages)
checkpoints/         # Pipeline stage checkpoints (research, generate, validate, build)
runs/                # Per-run observability logs (token counts, cost, latency, fallbacks)
eval_results.json    # Latest eval baseline — used by diff gate and cross-run Jaccard stability
validation_report.json  # Latest link validation results
.github/workflows/refresh.yml  # Monthly full + twice-daily news cron + manual trigger
.github/workflows/rename-watch.yml  # Monthly rename watch, independent of the refresh schedule
```

## How to run locally
```bash
pip install -r requirements.txt
# Preferred: start Vault (vault-start.sh) — keys load automatically
# Fallback:  cp .env.example .env  # add keys manually (temporary, .env will be removed)
python pipeline.py            # full pipeline: research → generate → validate → build
open docs/index.html
```

### Pipeline options
```bash
python pipeline.py                         # resume from last checkpoint
python pipeline.py --force                 # re-run all stages
python pipeline.py --from=generate         # restart from generate onward
python pipeline.py --from=validate         # re-validate + rebuild only
python pipeline.py --only=build            # rebuild HTML only
python pipeline.py --sections=ai_news --force  # refresh one section only (skips validate)

python validate_links.py              # validate links only, print report
python validate_links.py --fix        # validate + auto-fix broken (404) links
python validate_links.py --dry-run    # show what would be fixed without applying

python check_keys.py                                    # validate all 5 API keys live
python check_keys.py --rotate KEY=newvalue              # validate + write .env + Vault + push to GitHub Secret
python check_keys.py --generate-openai                  # fully automated OpenAI rotation (Admin API, 90-day TTL)
python check_keys.py --generate-openai --openai-key-ttl=30  # same with custom TTL
python check_keys.py --generate-anthropic=sk-ant-...    # semi-automated Anthropic rotation (validate + archive old)
python check_keys.py --generate-anthropic               # same, prompts for new key interactively
python check_keys.py --sync-github                      # push all .env values to GitHub Secrets
python check_keys.py --vault-push                       # push all .env values to local Vault
python check_keys.py --vault-pull                       # pull all keys from Vault → .env
python check_keys.py --interactive                      # prompted update for any invalid keys
```

## Content sections
Each section maps to a JSON file in content/ and a tab in the UI:
- `code_tools` — Top 10 AI code generation tools ranked by adoption
- `models` — Top 10 LLMs ranked by real-world usage
- `repositories` — Model repositories and deployment platforms
- `databases` — AI capabilities in major databases
- `observability` — AI observability and cost monitoring tools
- `voice_gen` — Top 10 TTS tools + Top 10 STT/transcription tools ranked by adoption (ElevenLabs, OpenAI TTS, Whisper, Deepgram, AssemblyAI, etc.)
- `image_gen` — Top 10 AI image generation tools ranked by deliberate use
- `video_gen` — Top 10 AI video generation tools ranked by adoption
- `mcp_tools` — Top 10 MCP tools ranked by adoption (aggregators, gateways, and individual servers)
- `web_scrapers` — Top 10 AI web scraping and browser automation tools
- `ai_assistants` — Top 10 consumer AI assistants/chatbots ranked by deliberate use (ChatGPT, Claude.ai, Gemini, Copilot, Grok, Perplexity, etc.)
- `workspace` — Top 10 AI productivity and workspace tools ranked by adoption
- `fine_tuning` — Top 10 LLM fine-tuning platforms ranked by adoption; includes when-to-fine-tune guidance
- `llm_optimization` — LLM cost & performance optimization techniques, quick wins, and tooling
- `enterprise_apis` — Top enterprise AI API aggregators (Bedrock, Azure OpenAI, Vertex AI, etc.)
- `ml_platforms` — Top ML training & deployment platforms (SageMaker, Vertex AI, Databricks, etc.)
- `model_pricing` — Current token pricing per 1M tokens for major commercial LLMs, sorted by adoption
- `ai_news` — Up to 20 recent AI news items (headline, summary, source, date, url); powers the top-of-page news strip and `docs/news.html`
- `emerging_trends` — Top 10 emerging AI technologies/trends ranked by momentum (reasoning models, agents, etc.)
- `coding_context` — Best practices guide for AI coding context files (CLAUDE.md, .cursorrules, copilot-instructions.md, Windsurf rules, etc.)
- `local_inference` — Top 10 local model runners (Ollama, LM Studio, llama.cpp, Jan, etc.) ranked by adoption; covers platforms, formats, and use cases
- `model_use_cases` — 22 real-world tasks (Writing, Learning, Work, Coding, Data, Personal) each with best model + runner-up recommendation and free option

## Output artifacts
Generated by the pipeline — do not edit manually:
- `content/*.json` — one file per section, committed by GitHub Actions
- `docs/index.html` — rendered dashboard, served by GitHub Pages
- `docs/news.html` — full news page (all 20 items with summaries)
- `validation_report.json` — latest link validation results

Human-authored (edit these):
- `templates/index.html` — Jinja2 source, tabs and layout
- `generator.py:SECTIONS` — section specs (prompts + output schema)
- `research.py:QUERIES` — web search queries per section
- `vendor_changelogs.json` — vendors' changelog pages listed on `docs/news.html`
- `product_changes.json` — confirmed renames, buyouts and shutdowns, with dates and sources
- `candidates.json` — candidate tools per section, with verified notes (renames, shutdowns)
- `config.json` — site identity (title, author, tagline, about URL)
- `url_overrides.json` — permanent URL fixes and false-positive skips
- `include.json` — whitelist of trusted domains for the URL auto-fixer

## Adding a new section
1. Add an entry to `SECTIONS` dict in `generator.py` with a prompt and title
2. Add research queries to `QUERIES` dict in `research.py`
3. Add a new tab button and panel in `templates/index.html`, plus a box on the Overview tab
4. Add the new key to the `sections` dict in `build.py` and `build_standalone.py`

## Deployment
- **Hosting:** GitHub Pages — serves from `docs/` on the `main` branch
- **Refresh:** GitHub Actions workflow (`refresh.yml`) runs on two schedules:
  monthly full refresh (1st of month, 00:00 UTC) and news-only refresh twice a day (05:00 and 21:17 UTC, `--sections=ai_news`)
  — both can also be triggered manually from the Actions tab
- **Secrets required** in repo Settings → Secrets → Actions:
  - `ANTHROPIC_API_KEY` — Claude Opus (primary generation)
  - `OPENAI_API_KEY` — GPT-6 Luna cross-check (falls back to Sonnet if missing)
  - `FIRECRAWL_API_KEY` — web research primary (1,000 free/month)
  - `TAVILY_API_KEY` — web research fallback (1,000 free/month)
  - `SERPER_API_KEY` — web research tertiary fallback
- **Local-only keys** (stored in Vault + .env — never pushed to GitHub Secrets):
  - `OPENAI_ADMIN_KEY` — org-level admin key for `--generate-openai` (platform.openai.com)
  - `OPENAI_PROJECT_ID` — OpenAI project ID for service account creation
  - `OPENAI_SA_ID` — auto-set by `--generate-openai`; used to revoke old service account
  - `ANTHROPIC_WORKSPACE_ID` — required for org-scoped Anthropic keys (e.g. `wrkspc_...`)
- **Anthropic key rotation** is always semi-manual: create a new key at console.anthropic.com, then run `python check_keys.py --generate-anthropic=sk-ant-...` to validate + update .env + Vault + GitHub Secret. Old key must be archived manually in the console. `ANTHROPIC_ADMIN_KEY` / `ANTHROPIC_KEY_ID` are not used (require a Claude Console org account).

## Ranking rule (all sections)
Rankings use a 10–15 smart cutoff defined in `_RANK_RULE` in `generator.py`:
- Always include top 10 by adoption
- Extend to #11–15 only if their adoption is within ~25% of #10 (no clear gap)
- Stop at the first significant drop-off; never pad to fill 15

## Section design rationale

### Fine-Tuning vs LLM Optimization — why two separate sections
- **Fine-Tuning** (`fine_tuning`) — permanently adapting a base model on your own data. Changes model weights. High cost, high payoff for domain-specific behavior.
- **LLM Optimization** (`llm_optimization`) — inference-time techniques (prompt caching, semantic caching, model right-sizing, RAG instead of long context). No model weights changed.

### Knowledge cutoff and web research grounding
Claude's training data cuts off at August 2025. The pipeline addresses this: web search (Stage 1) runs before every generation, pulling current stats and recent announcements. That research context is passed directly into the Opus and GPT-6 Luna prompts.

## Research strategy (research.py)
Most sections fire 2–3 queries per run (55 total with ai_news at 6), plus 38 candidate searches (20 for `code_tools`, 18 for `video_gen`). Provider priority: Firecrawl (primary, 1,000 free/month) → Tavily (fallback) → Serper (tertiary). Queries support `(query, days, domains)` tuple syntax for variable Tavily parameters. `research_all()` accepts an optional `sections` list to scope a partial run.

## Key decisions
- **API key rotation**: OpenAI is fully automated via Admin API (`--generate-openai`, 90-day TTL, service account create + revoke). Anthropic is semi-automated (`--generate-anthropic` — manual create in console, then auto-validate + archive old key via Admin API if `ANTHROPIC_ADMIN_KEY` is set). Tavily/Firecrawl/Serper are manual (`--rotate KEY=val`). Firecrawl HTTP 410 means the endpoint was removed (v1 was, in favor of `/v2/search`), so `check_keys.py` tests the same endpoint as `research.py` and reports 410 as a failure.
- **Vault secret storage**: Vault is the **primary secret store** for all local runs. All 9 keys are stored in a local HashiCorp Vault instance (Docker, `http://127.0.0.1:8200`) at `secret/data/ai-landscape` (KV v2). Pipeline scripts load secrets via `vault_client.load_secrets()` — Vault first, `.env` fallback if Vault is unreachable. `.env` is kept temporarily as a backup during transition and will be removed once Vault is confirmed stable. GitHub Actions still uses GitHub Secrets (Vault is local-only). Other projects import `vault_client.py` (in `~/GITHUB/vxm/sf_vault_terraforms/`) to read keys without copying `.env`. Start Vault: `bash ~/GITHUB/vxm/sf_vault_terraforms/vault-start.sh`.
- **Anthropic org-scoped keys** require `anthropic-workspace-id` header for non-Admin API calls; `ANTHROPIC_WORKSPACE_ID` in .env enables this in `_check_anthropic`. Workspace-scoped keys don't need the header but are tied to one workspace.
- Static site (no server) keeps hosting free forever on GitHub Pages
- Content JSON is committed to the repo so the site survives even if the API is unavailable
- `max_tokens=16000` prevents JSON truncation on longer sections (Claude calls; GPT-6 Luna uses `max_completion_tokens=16000`; it rejects `max_tokens`). Thinking tokens count toward the limit, and the generator reads only `text` blocks because newer models may return thinking blocks first
- Prompts explicitly request unbiased rankings based on actual usage data
- Web search (Firecrawl → Tavily → Serper) runs before each Claude call to ground content in live data
- Enterprise/aggregator reach (AWS Bedrock, Azure OpenAI, Snowflake Cortex, Google Vertex AI) is weighted as a positive ranking signal in the models prompt
- Research and generation both parallelized with `ThreadPoolExecutor` — all sections run concurrently (2–3× faster than sequential in practice; rate-limit-bound, not purely parallelism-bound)
- Workflow stashes generated files before `git pull --rebase` to avoid "unstaged changes" error, then rebuilds with latest template before committing
- **config.json**: centralizes site identity (title, author, tagline, about URL). Build scripts load it and pass `config=SITE_CONFIG` to all template renders. Template uses `{{ config.* }}`. Branding changes touch one file only.
- **Overview boxes**: every section has one except Pick a Model, Context Files and Token Prices, which the user chose to leave as menu links only. A new section needs its own box added by hand in `templates/index.html`.
- **News strip**: dark blue bar between nav and main content; two-column Industry | Vendor layout; links to `docs/news.html` for full 20 items. Rendered only on Overview tab.
- **News full page** (`docs/news.html`): shows all 20 items with full summaries, source links, and back-to-dashboard nav.
- **Header**: "Curated by Vlad Meyman · Ranked by Claude AI · How rankings work →" — the about link helps users who question rankings.
- **Dual-model cross-check**: Claude Opus 5.6 is primary; GPT-6 Luna cross-checks all ranked sections. Each tool shows ✅ Consensus / 🟡 Minor diff / 🔴 Disagree / ⚪ GPT excluded badge. Opus + GPT-6 Luna chosen over two Anthropic models because different training data makes disagreements more meaningful.
- **Pipeline orchestrator** (`pipeline.py`): 4-stage pipeline with checkpoint files. Stages skip automatically if already complete; `--from=<stage>` to restart from any point.
- **Link validator — auto-fixer scope**: only searches for replacements on truly broken links (404/unreachable). Wrong-page judgments (Haiku false-positives) are reported only and handled via `url_overrides.json`. This prevents the fixer from making things worse.
- **Link validator — whitelist** (`include.json`): auto-fixer replacement candidates must come from domains in `include.json`. Any unlisted domain is rejected. Add a domain to `include.json` to trust it; no blocklist maintenance needed.
- **url_overrides.json**: two sections — `fixes` (bad URL → correct replacement applied every run) and `skip` (known valid pages with false-positive validator judgment). Shared pricing pages (anthropic.com/pricing, openai.com/api/pricing, etc.) are in skip — validator can't match per-model names on combined pages.
- **URL rule** (`_URL_RULE`): injected into all ranked section prompts — models must have verifiable official pages or be omitted. Blocks comparison article domains (g2.com, capterra.com, technologymatch.com, kingdee.com, shivojha.com, techradar.com).
- **News source policy**: `ai_news` Tier 1 sources: Reuters, AP News, TechCrunch, The Verge, Wired, Ars Technica, MIT Technology Review, VentureBeat, Fortune, Forbes, CNBC, MarketWatch, BBC, The Guardian, Bloomberg, WSJ, FT, NYT, Washington Post, Axios, The Economist, Fast Company, Business Insider, Nature, Science. Tier 2: official vendor blogs for first-party product announcements only.
- **Tavily news mode**: `ai_news` skips Firecrawl and Serper. Uses Tavily with `topic="news"`, `days=14`, `max_results=10`, and `include_domains=_NEWS_DOMAINS`. Without `include_domains`, Tavily returned junk domains instead of Reuters/WSJ/Bloomberg.
- **ai_news vendor queries**: 6 total queries — 4 standard news, 1 vendor+news-outlet 4-day window (`_VENDOR_DOMAINS_EARLY`), 1 direct vendor blogs only 7-day window with `topic="general"` (`_VENDOR_BLOGS_ONLY`). Windows are short on purpose: over 30 days, older big stories filled every result slot and new launches were missed. Ensures vendor announcements aren't crowded out by market news.
- **Vendor feeds** (`research.py:_VENDOR_FEEDS`): `ai_news` also gets the last 7 days of posts from vendors' RSS feeds, plus Anthropic's news page (no RSS, so it is parsed). Tavily ranks by relevance, so posts from the last day or two often never appeared in its results. xAI (`x.ai/news`) and `blogs.microsoft.com` return 403 to scripts, so they are covered by search only. If a run prints "Vendor feed failed" or "no posts found", fix that feed's URL or the parser.
- **Vendor changelogs** (`research.py:_CHANGELOGS`): `ai_news` also gets the last 7 days (max 8 entries each) of 11 Anthropic, OpenAI and Google product changelogs, because many launches never get a news post. Six have RSS; the other five each name a page reader. Most entries are minor, so the prompt asks for the 2-4 newest widely noticeable launches ("at most 4" made the model use none). Entries on single-page changelogs get a `#:~:text=` link, and `news_utils.story_key` uses the part after `#` to tell them apart. If a run prints "Changelog feed failed" or "no posts found", fix that URL or reader.
- **Changelog links for readers** (`vendor_changelogs.json`): the user's list of 12 pages, shown on the news page and linked from Overview. It is separate from `_CHANGELOGS` because the pipeline reads RSS feeds where they exist and readers need the normal pages. When a page moves, update both.
- **News outlet feeds** (`research.py:_NEWS_FEEDS`): `ai_news` also gets the last 3 days of stories from CNBC, The Verge, Ars Technica, Wired, MIT Technology Review and Bloomberg, because Tavily misses stories only a few hours old. The feeds carry unrelated stories, so `_AI_STORY` filters on title and description. Rejected: TechCrunch and the Guardian (403 to scripts), VentureBeat (feed stale since Aug 2026), Fortune (no AI feed found).
- **Two news runs a day**: 05:00 and 21:17 UTC; the second picks up same-day US news. GitHub often starts scheduled runs hours late, so the workflow has a `concurrency` group and checks out the branch's latest commit. Any schedule other than the monthly cron runs news only.
- **Candidate list** (`candidates.json`, `code_tools` and `video_gen` so far): the prompt used to name a few tools and say "and others", so tools like Kiro and Replit were skipped with no trace. Each candidate now gets its own search plus GitHub stars (if `repo` is set), and must appear in `tools` or in `considered` with a reason; `generator.py:_missing_candidates` re-prompts if one is missing. It adds to open discovery and does not replace it. Notes are given to the model as verified facts, so check them on the vendor's own site before editing. The top four follow survey data; lower ranks vary between runs. To extend it to another section, add its key to the file, add it to `_CANDIDATE_SCOPE` in `generator.py` and to `kind` in `research.py:_candidates_context`, use `_candidate_rule(key)` in the prompt, request `considered` in the output, and call the `also_considered` macro in the template.
- **Video Gen ranks by deliberate use**: the 2027-01-01 refresh put CapCut #1 on its total editor audience and lost Seedance, from weak "best tools" articles. Only people who use a tool to generate video with AI count (CapCut, Canva, Firefly).
- **Measured usage tables** (`research.py:_USAGE_PAGES`, `video_gen` only so far): a marketer survey (Arcade, July 2026), a web traffic ranking (airankings.co) and Vercel's API leaderboard are read directly, because search snippets left out most tools and the model then claimed they had no usage data. Each covers a different group, so none decides the order alone. Replace the survey when a newer one exists. If a run prints "not found, page layout may have changed", update the start marker.
- **Image Gen ranks by deliberate use**: only people who use a tool to create images count, not the total users of the product it sits in (Canva, Meta AI). Current names are GPT Image (replaced DALL-E 3) and Nano Banana (Google's official name; the Imagen page redirects to it).
- **AI Assistants rank by deliberate use**: ranking on monthly active users alone put Meta AI above ChatGPT, because Meta's total includes people who come across it inside WhatsApp and Instagram. MAU is still the main measure for standalone assistants; assistants built into other apps are placed by survey usage and their own app and website.
- **Published wording** (`generator.py:_STYLE_RULE`, `_LEAKED_PHRASES`): Opus 5.6 tended to write "the supplied research" or "verify current rates" into page text. Every prompt now carries a writing rule, and matching text is sent back to the model for a rewrite.
- **Agreement matching** (`generator.py:_match_names`): the two rankings are paired by product, not exact name, reusing the diff gate's name matcher. `models` also requires equal version numbers; `emerging_trends` matches by subject (`eval.py:_TREND_TOPICS`), because its names are phrases that get reworded; the diff gate uses the same rule. Add a pattern there when a new subject appears.
- **Trend names and examples**: each run is given the trend names now on the site, without their ranks, so the same trend keeps its name. Examples must be current products: the 2027-01-01 page still listed Cursor, ChatGPT agent, Llama 4 and DeepSeek-R1 from the model's older knowledge. The rename watch does not scan trend examples, so look at them when a product is renamed.
- **News dedupe** (`news_utils.py`): used by `build.py` and `build_standalone.py`. A story is identified by its article URL, not its headline (the model rewords headlines daily); shared pages such as release notes also need a matching headline. The date comes from the URL if present, else the earliest one seen.
- **News two-column layout**: items tagged `category: "vendor"` or `"industry"`. Dashboard strip shows Industry | Vendor side-by-side. Full summaries on news.html only, where the column with the newest story comes first.
- **ai_news post-gen filter**: items older than 14 days dropped if ≥5 remain; falls back to 30-day; keeps all if fewer than 5 pass. `ai_news.json` never overwritten if 0 items generated.
- **OpenAI critic model**: `OPENAI_MODEL` in `generator.py` is `gpt-6-luna`, OpenAI's named replacement for GPT-4o (API shutdown 2027-01-14). If the cross-check fails, the Opus result is saved without agreement badges instead of losing the section.
- **Official vendor pages** (`research.py:_OFFICIAL_PAGES`): `models`, `model_pricing` and `model_use_cases` get text fetched directly from vendor model/pricing pages, ahead of search results, because snippets and hardcoded model names in prompts kept publishing retired models and old prices. Never hardcode model names or prices in those prompts. Each page has a start marker; if a run prints "not found, page layout may have changed", update the marker.
- **Generation fallbacks**: GPT-6 Luna promoted to primary for ranked sections if Opus returns empty. Sonnet 5.6 fallback for `ai_news` if Opus fails.
- **`--only` flag**: always force-runs the named stage regardless of checkpoint state.
- **`model_pricing` section**: requires research queries — without live pricing data Opus returns non-JSON. Validator skips shared pricing pages (anthropic.com/pricing, openai.com/api/pricing, etc.) via url_overrides.json skip list.
- **Schema enforcement** (`schemas.py`): Pydantic v2 models for all 22 sections. `validate_section(key, data)` called after every `json.loads()` in generator retry loop; errors injected into re-prompt. `_meta.schema_valid` written per file. 22/22 pass on current content.
- **Eval harness** (`eval.py`): golden set for 6 key sections + structure checks + cross-run Jaccard stability. Golden set is a sanity/regression guard, NOT true precision@k — it catches "obviously wrong" outputs only. True precision@k requires external authoritative reference rankings (Stack Overflow survey, JetBrains report); recorded as roadmap item E.
- **Grounding check** (`validate_links.py --grounding`): Haiku-as-judge checks each ranked item against `checkpoints/research_data.json`. Returns SUPPORTED/PARTIAL/NOT_IN_CONTEXT/UNSUPPORTED. Advisory, runs on demand. Full pipeline integration with failure threshold is roadmap item G.
- **Observability** (`run_log.py`): thread-safe `RunLog` singleton. Tracks model, role, tokens, latency, cost, schema validity per LLM call. Stage timings via `_log.stage()`. Saves to `runs/{datetime}.json`. Standalone: `python run_log.py --compare`.
- **Spec-hash checkpoint correctness**: `_generate_and_save` now writes `_meta.prompt_hash` (SHA-256 of prompt + context[:200]). Skip guard compares current hash to stored hash — changed prompt spec correctly invalidates the skip, even without `--force`.
- **Semantic diff gate** (`eval.py --diff-gate`, auto-runs in `stage_build`): compares new content to eval baseline. Fails if item count drops >20% or top-10 Jaccard <0.5. Names are matched ignoring versions, generic words and parentheses ("formerly X" counts as an alias). After reviewing a real change, reset the baseline with `python eval.py --save`. Advisory — never blocks build.
- **Section staleness badges**: `build.py` extracts `_meta.generated_at` per section → `section_refreshed` dict passed to template. JS injects "Updated YYYY-MM-DD" badge next to each section heading on page load.
- **Rename / acquisition watch** (`rename_watch.py`): the pipeline *propagates* a known rename (via generator prompts + `url_overrides.json`) but did not *detect* one — Cursor→Grok Build, Windsurf→Devin, Codeium→Devin, Weights&Biases→CoreWeave were all caught by a human then hard-coded. This watcher closes the detection gap. Runs from its own workflow (`rename-watch.yml`, 12:00 UTC on the 2nd of each month, or manually), so changing the refresh schedule never stops it. A manual run can scan one section and skip opening an issue. For each product name across the ranked sections it runs a *neutral* Tavily search (a leading "renamed OR acquired" query made everything look changed) → Haiku classifies UNCHANGED/RENAMED/ACQUIRED/DISCONTINUED → a strict second Haiku pass must find an explicit supporting quote (this verification step cut false positives ~80% in testing, 10→2 on code_tools). **Report-only — never edits content.** Findings ≥0.7 confidence and not in `rename_watch_ack.json` are written to `rename_watch_issue.md`; the workflow opens a GitHub issue assigned to `nosnow111` (assignee = email notification). Human confirms, then adds the change to `product_changes.json`, or dismisses it in `rename_watch_ack.json`. `rename_watch.json` (full report) is committed for history; `rename_watch_issue.md` is gitignored (transient).
- **References in the rename-watch issue** (`rename_watch.py:_add_references`): each flagged product gets up to 3 links that the script opened itself, plus a one-sentence summary written by Haiku (deal closed or only agreed, who is affected, dates). Code, not the model, decides which links are official (✅), by comparing the domain with the product, vendor or acquirer; the model labeled third-party sites as official. Sites that block scripts (e.g. canva.com) never appear.
- **Confirmed changes live in `product_changes.json`** (read through `product_changes.py`): one entry feeds the "Recent product changes" table on the Overview tab, the facts in every prompt (`_NAME_RULE`), and the names the watcher stops reporting. Each needs an effective date and an official page that was opened. Renamed products are written "New name (formerly Old name)" because readers still search for old names. The table covers 18 months; upcoming dates are allowed. New URLs still go in `url_overrides.json`; `rename_watch_ack.json` is only for false positives and old news. The dashboard does not link to the GitHub issue, because that is an unchecked draft.
- **Vertex AI → Gemini platform**: Google renamed it Gemini Enterprise Agent Platform in April 2026, then Gemini platform (official table: docs.cloud.google.com/gemini/platform/name-changes). Most articles still use the middle name, so the watcher may report it.
- **Hugging Face is not acknowledged on purpose**: Nvidia agreed to buy it in Sept 2026, but no sign of the deal closing was found as of 2027-01-01. It is marked `pending` in `product_changes.json`, so the monthly issue keeps listing it until someone confirms the close and removes that flag.
- **Confirmed rename — Cursor → Grok Build**: SpaceX/SpaceXAI acquired Anysphere (Aug 2026) and renamed the Cursor app **Grok Build** on 2026-11-30 (editor keeps its features, still supports rival models). Official page is **x.ai/build**; docs moved to **docs.grok.com/build**. Listed in content as "Grok Build (formerly Cursor)"; `cursor.com`/`www.cursor.com` → `x.ai/build` in `url_overrides.json`.
- **Production roadmap** (`docs/technical.html` Section 14): documents remaining gaps (E true precision@k, F rate limiter, G grounding threshold, M CI robustness). No "implemented" section — that's in git history.

## Refresh strategy and API cost design

The pipeline has two cost components: **LLM calls** (Opus 5.6 + GPT-6 Luna — the expensive part) and **search queries** (Tavily/Firecrawl/Serper — mostly free-tier).

### Per-run breakdown
- **Full run** (all 22 sections): ~34 LLM calls (21 Opus + 13 GPT-6 Luna) + 93 search queries (~4–5 min, ~$3)
- **News-only run** (`ai_news`): 1 LLM call + 6 Tavily queries (~1–2 min)

### Refresh frequency trade-offs (monthly estimates)

| Strategy | LLM calls/mo | Search queries/mo | Notes |
|---|---|---|---|
| Weekly full (prior) | ~147 | ~316 | Simple, one workflow |
| Weekly full + daily news | ~177 | ~496 | Freshest news, highest cost |
| Biweekly main + daily news | ~104 | ~338 | −29% LLM calls vs weekly |
| Monthly main + daily news | ~64 | ~253 | −56% LLM calls; missed same-day US news |
| **Monthly main + twice-daily news (current)** | **~94** | **~453** | **−36% LLM calls — preferred** |

Monthly main + twice-daily news is the preferred strategy. The main ranked sections (models, tools, platforms) change slowly — monthly refresh is sufficient. News is the only content that ages daily, so it gets its own cycle. LLM calls drop ~36% vs a weekly full refresh. Search queries stay well within free tiers (Tavily: 1,000/month free).

### Implementation
`pipeline.py --sections=<keys>` scopes research + generate to named sections and skips validate. `refresh.yml` has three cron entries: monthly full (`--force`) and two daily news-only (`--sections=ai_news --force`). `research_all(sections=)` and `stage_generate(sections=)` both accept the filter.

## Medium article adaptation
Local path: `~/GITHUB_medium/ai_dashboard_medium_drafts/` — repo: `github.com/nosnow111/ai_dashboard_medium_drafts`.
Full workflow documented in that repo's `CLAUDE.md`. Short version:
- When `docs/technical.html` changes, update section titles in `technical_medium.html` and re-run `python screenshot_sections.py --sections <id,...>` from this repo.
- Screenshots write directly to `~/GITHUB_medium/ai_dashboard_medium_drafts/medium_images/`; commit and push that repo separately.

## Hosting platforms evaluated (and why rejected)
| Platform | Reason rejected |
|---|---|
| **Railway** | Not accepting new signups at time of setup |
| **Render** | Removed free tier; cheapest plan is $7/month |
| **Koyeb** | Acquired by Mistral AI and shut down their hosting platform |
| **Fly.io** | Free trial only — requires credit card, not permanently free |
| **Hugging Face Spaces** | Docker tier (needed for Flask) is paid; free tiers are static or Gradio only |
| **Google Sites** | UI-only drag-and-drop builder — no GitHub integration, no automation support |
| **GitHub Pages** ✅ | 100% free, integrates directly with Actions workflow, minimal manual ops |
