# Changelog

## [1.6.4] - 2027-01-01

### Added
- **Voice and Local Models boxes on the Overview tab** — both sections were reachable only from the top menu.

## [1.6.3] - 2027-01-01

### Added
- **Vendor changelogs** — the news page now links to 12 official Anthropic, OpenAI and Google changelog and news pages, with a link from the Overview tab. Edit `vendor_changelogs.json` to change the list.

## [1.6.2] - 2027-01-01

### Changed
- **Emerging trends keep their names between refreshes**, so a change in the list means a real change.
- **Recent product changes** now includes ChatGPT agent, which OpenAI replaced with ChatGPT Work.

### Fixed
- **Emerging trends examples** — retired, renamed and outdated products replaced with current ones.
- **Agreement badges on trends** — trends that GPT listed under a different name no longer show "GPT excluded".

## [1.6.1] - 2027-01-01

### Changed
- **AI Video Generation** — ranked by how many people choose the tool to generate video with AI, so CapCut's editing audience no longer puts it first. Uses a marketer survey, web traffic and API usage data directly. Seedance is back, Canva is new, and tools left out are explained under "Also considered".

## [1.6.0] - 2027-01-01

### Added
- **Recent product changes** — a table on the Overview tab lists tools that were renamed, acquired or shut down, with the effective date and a link to the page that confirms it. Edit `product_changes.json` to add one.
- **Effective date in the rename-watch issue** — each finding shows when the change took effect, or "not stated".

### Changed
- **Rename watch has its own monthly schedule** (`rename-watch.yml`, 2nd of each month), so changing how often the site refreshes does not affect it.

### Fixed
- **Offline version** — `build_standalone.py` no longer crashes.

## [1.5.2] - 2027-01-01

### Added
- **References in the rename-watch issue** — each flagged product has up to 3 links that were opened and checked, official pages first, and a sentence on what they say.

### Changed
- **Old names stay visible** — renamed products are listed as "New name (formerly Old name)": Google Gemini platform (formerly Vertex AI), TextGen (formerly text-generation-webui), Devin Desktop (formerly Windsurf).
- **Gemini Code Assist** — marked as closed to new customers, with its renewal end dates and Google Antigravity as the replacement.
- **Owners shown** — Arize AI (Dynatrace), Langfuse (ClickHouse), Replicate (Cloudflare).

### Fixed
- **Fine-Tuning** — OpenAI's self-serve fine-tuning API, shut down on December 15, 2026, is no longer ranked.

## [1.5.1] - 2026-12-24

### Added
- **Vendor changelogs** — news runs read 11 Anthropic, OpenAI and Google product changelogs, so notable launches without a news post can appear as vendor news.
- **News outlet feeds** — news runs read the last 3 days of AI stories directly from CNBC, The Verge, Ars Technica, Wired, MIT Technology Review and Bloomberg, so stories only a few hours old can appear.

### Changed
- **News refresh runs twice a day** — 05:00 and 21:17 UTC, so same-day US news is picked up.

## [1.5.0] - 2026-12-23

### Added
- **Candidate list for Code Tools** (`candidates.json`) — every listed tool is researched and then either ranked or given a reason for being left out. The Code tab shows the reasons under "Also considered". Tools not on the list can still be ranked.

### Fixed
- **Agreement badges** — "GPT excluded" no longer appears just because the two models worded a name differently ("Gemini" and "Google Gemini").

### Changed
- **All sections refreshed** with Claude Opus 5.6 and GPT-6 Luna.
- **AI Assistants** — ranked by how many people choose to open the assistant, so totals inflated by placement inside other apps no longer decide the order.
- **AI Image Generation** — ranked by how many people choose the tool to create images, with current product names (GPT Image, Nano Banana).
- **AI Voice** — PlayHT and LOVO are gone (both services have shut down).
- **Wording** — page text no longer refers to the research behind it or tells readers to check prices themselves.
- **Code Tools ranking** — adds Cline and Replit; JetBrains AI Assistant is now JetBrains Air. Amazon Q Developer (closed to new signups) and Tabnine are no longer ranked. Research includes the Stack Overflow and JetBrains developer surveys.

## [1.4.3] - 2026-12-23

### Changed
- **Header dates** — the page header shows when the news and the rankings were last updated, separately.

### Fixed
- **Vendor news lag** — the daily news run reads recent posts from the vendors' own feeds (Anthropic, OpenAI, Google, Google DeepMind, Meta, Microsoft Azure, Mistral) in addition to search, so new announcements are not missed.
- **Local news searches** — `tavily-python` 0.8.5 or later is required; older versions made every dated Tavily search fail with HTTP 400.

## [1.4.2] - 2026-12-22

### Changed
- **Cross-check model** — GPT-6 Luna cross-checks ranked sections and writes the use-case guide. A failed cross-check no longer blocks a section.
- **Models, Token Prices, Use Cases** — model names and prices come from the vendors' official pages, fetched on every full refresh. Retired models are gone.
- **Diff gate** — compares names ignoring version numbers and extra wording, and lists what was added or dropped, so only real changes are flagged.
- **Web Scrapers** — includes the open-source frameworks AI scraping is built on (Scrapy, Crawlee). Discontinued Haiper and the Cursor editor entry are gone from Video Gen and MCP Tools.
- **Ranking note** — the Models tab explains why its rankings are estimates.
- **Generation models** — Claude Opus 5.6 is the primary generator; Sonnet 5.6 is the fallback. Output limit for Claude calls is 16,000 tokens, and thinking blocks are skipped when reading responses.

### Fixed
- **Firecrawl search** — uses the `/v2/search` endpoint, so Firecrawl is the primary search provider again instead of falling back to Tavily. `check_keys.py` tests the same endpoint.
- **Cost estimates** — `run_log.py` rates now match Anthropic's published pricing (Opus 4.x was overstated 3x, Haiku 4.5 slightly understated).

## [1.4.1] - 2026-12-22

### Fixed
- **Duplicate vendor news** — the vendor cache matched stories by exact headline, so a reworded headline produced a second entry. Stories are now matched by article URL (`news_utils.py`).
- **Missed vendor launches** — vendor searches now look back 4 and 7 days instead of 30, and each source's published date is passed to the generator.

### Changed
- `docs/news.html` puts the column with the newest story first.

## [1.4.0] - 2026-12-19

### Added
- **Rename / acquisition watch** (`rename_watch.py`) — monthly watcher that detects products renamed, acquired, or discontinued. Neutral Tavily search per product → Haiku classifies → strict second-pass verification requires an explicit supporting quote (cuts false positives ~80%). Report-only (never edits content); findings ≥0.7 confidence open a GitHub issue assigned to the maintainer (email notification). `rename_watch_ack.json` suppresses already-handled renames. Wired into `refresh.yml` (monthly + manual only, not the daily news cron).

### Changed
- **Cursor → Grok Build** — SpaceX acquired Anysphere (Aug 2026) and renamed Cursor to Grok Build (Nov 30 2026). Updated `code_tools` (rank #2 now "Grok Build (formerly Cursor)", vendor SpaceXAI, url x.ai/build) and `emerging_trends`; generator prompt + research query updated; `url_overrides.json` maps `cursor.com` → `x.ai/build` and `docs.cursor.com` → `docs.grok.com/build`.

## [1.3.1] - 2026-12-10

### Added
- **Programmatic API key rotation** (`check_keys.py`) — two new commands:
  - `--generate-openai`: fully automated 3-step cycle via OpenAI Admin API (create service account → validate → revoke old); configurable TTL via `--openai-key-ttl` (default 90 days)
  - `--generate-anthropic`: semi-automated Anthropic rotation (manual key creation in console → validate + update .env/GitHub Secret → auto-archive old key via Anthropic Admin API if `ANTHROPIC_ADMIN_KEY` is set)
- **`technical.html` Section 15** — API Key Rotation: 3-tier comparison (OpenAI fully automated, Anthropic semi-automated, others manual), flow diagrams, command reference

### Fixed
- Anthropic validator: supports org-scoped keys via `ANTHROPIC_WORKSPACE_ID` env var (`anthropic-workspace-id` header)

## [1.3.0] - 2026-12-09

### Added
- **`local_inference` section** — Top 10 local model runners (Ollama, LM Studio, llama.cpp, Jan, etc.) ranked by adoption; covers platforms, formats, and use cases
- **`model_use_cases` section** — 18 real-world tasks (Writing, Learning, Work, Coding, Data, Personal) each with best model + runner-up recommendation and free option
- **`coding_context` section** — Best practices guide for AI coding context files (CLAUDE.md, .cursorrules, copilot-instructions.md, Windsurf rules)
- **`schemas.py`** — Pydantic v2 models for all 22 sections; `validate_section()` called after every generation attempt; schema errors injected into retry prompt; 22/22 PASS on current content; `_meta.schema_valid` written per file
- **`eval.py`** — Eval harness: golden set (6 key sections), structure checks, cross-run Jaccard stability, semantic diff gate (`--diff-gate`); auto-runs before build as advisory check
- **`run_log.py`** — Thread-safe `RunLog` singleton: per-call model, tokens, latency, cost, schema validity; stage timings; saves to `runs/{datetime}.json`; `python run_log.py --compare` for cross-run comparison
- **`validate_links.py --grounding`** — Haiku-as-judge checks each ranked item against `checkpoints/research_data.json`; returns SUPPORTED/PARTIAL/NOT_IN_CONTEXT/UNSUPPORTED; advisory, runs on demand
- **Spec-hash checkpoint guard** — `_meta.prompt_hash` (SHA-256 of prompt + context); skip guard invalidates checkpoint when prompt spec changes even without `--force`
- **Section staleness badges** — `build.py` extracts `_meta.generated_at` per section; JS injects "Updated YYYY-MM-DD" badge next to each section heading
- **`docs/technical.html`** — Full interactive technical reference (14 sections); deployed at `nosnow111.github.io/ai-landscape/technical.html`; Section 14 is production roadmap (reviewed by DeepSeek V3)
- **`docs/about.html`** — 7-slide project overview (what it is, how it works, pipeline, quality stack, recovery); linked from dashboard header
- **Email failure alerting** — GitHub Actions sends email (via Yahoo SMTP) on workflow failure; `YAHOO_APP_PASSWORD` secret required
- **"Technical design →" link** in dashboard header; "← Live Dashboard" link in technical.html header

### Changed
- **URL blocklist** — `_URL_RULE` now blocks bizz.ai, opsworks.co, alphacorp.ai, baeseokjae.github.io in addition to prior blocked domains
- **GPT-6 Luna as primary** for `model_use_cases` to remove Claude self-bias in model recommendations
- **Section count**: 19 → 22
- Removed "How Rankings Are Calculated" expandable from dashboard footer (redundant with header "How rankings work →" link)

---

## [1.2.0] - 2026-11-20

### Added
- **AI Assistants & Chatbots section** (`ai_assistants`) — ranks consumer AI products (ChatGPT, Claude.ai, Gemini, Copilot, Grok, Perplexity, Meta AI, etc.) by monthly active users; includes MAU estimates, platforms, and dual-model cross-check
- **`--sections` pipeline flag** — `python pipeline.py --sections=ai_news --force` scopes research + generate to named sections; validate stage skipped for speed; enables targeted partial refreshes

### Changed
- **Refresh schedule** — switched from weekly full refresh to monthly full (1st of month, 00:00 UTC) + daily news-only (05:00 UTC, `--sections=ai_news`); reduces LLM calls ~56% vs prior weekly schedule
- Section count: 17 → 18

---

## [1.1.0] - 2026-11-03

Current production state of all features below.

### Content
- 18 sections: Code Tools, Models, AI Assistants, Image Gen, Video Gen, MCP Tools, Web Scrapers, Workspace, Fine-Tuning, Enterprise APIs, ML Platforms, Emerging Trends, Token Prices (ranked) + Repositories, Databases, Observability, LLM Optimization, AI News (reference/news)
- Smart 10–15 ranking cutoff — extends past 10 only when adoption clusters tightly, stops at natural drop-off
- Rankings grounded by live web research before every generation run

### Generation
- Claude Opus 5.6 primary; GPT-6 Luna cross-check on all ranked sections
- Agreement badges per tool: ✅ Consensus / 🟡 Minor diff / 🔴 Disagree / ⚪ GPT excluded
- GPT-6 Luna promoted to primary if Opus returns empty; Sonnet 5.6 fallback for `ai_news`
- All sections generated in parallel with `ThreadPoolExecutor`

### Pipeline
- 4-stage orchestrator (`pipeline.py`): research → generate → validate → build
- Checkpoint files — completed stages skipped on re-run; `--force` / `--from=<stage>` / `--only=<stage>` / `--sections=<keys>` flags
- `config.json` — site identity (title, author, tagline, about URL) loaded by build scripts; template uses `{{ config.* }}`

### Research
- Provider priority: Firecrawl → Tavily → Serper
- `ai_news` uses Tavily news mode with `include_domains` restricted to ~25 trusted publications; 6 queries including direct vendor blog pulls on 30-day window
- Research queries date-anchored to today's date for same-day/yesterday news coverage

### News
- Up to 20 items per day; each tagged `category: "vendor"` or `"industry"`
- Dashboard strip: two-column layout (🌐 Industry | 🏢 Vendor), visible on Overview tab only
- Full summaries on `news.html` only; sorted newest-first
- 14-day recency filter (falls back to 30-day if fewer than 5 pass)

### Validation
- `validate_links.py` fetches every URL, judges relevance via Claude Haiku
- HTTP 403s treated as valid (major platforms block scrapers)
- `url_overrides.json` — permanent fix and skip registry for known problem URLs
- Auto-fixer scope: only searches for replacements on truly broken links (404/unreachable)
- Auto-fixer whitelist: replacement candidates must come from domains listed in `include.json`

### Infrastructure
- GitHub Pages (free) + GitHub Actions cron (monthly full + twice-daily news)
- `build_standalone.py` generates offline single-file versions (`standalone.html`, `about-standalone.html`)
- Header: "Curated by Vlad Meyman · Ranked by Claude AI · How rankings work →" linking to `about.html`
