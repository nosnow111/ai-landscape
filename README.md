# AI Landscape Dashboard

A static site that auto-generates comparisons of the AI ecosystem using a multi-agent pipeline. Claude Opus and GPT-6 Luna generate structured content; GitHub Actions refreshes it on a schedule; GitHub Pages serves it free.

**Live site:** https://nosnow111.github.io/ai-landscape

## What It Covers (22 sections)

**Ranked by adoption:**
- **AI Assistants & Chatbots** — ChatGPT, Claude.ai, Gemini, Copilot, Grok, Perplexity, Meta AI, etc. (ranked by deliberate use)
- **Code Generation Tools** — Claude Code, GitHub Copilot, OpenAI Codex, Grok Build (formerly Cursor), Devin Desktop, etc.
- **Major AI Models** — GPT, Claude, Gemini, Llama, Grok, DeepSeek, etc.
- **Image Generation** — ChatGPT, Google Nano Banana, Midjourney, Adobe Firefly, Stable Diffusion, etc. (ranked by deliberate use)
- **Video Generation** — Runway, Pika, Kling, Luma, HeyGen, Synthesia, etc.
- **Voice (TTS + STT)** — ElevenLabs, OpenAI TTS, Azure TTS, Murf, Cartesia (text-to-speech) · Whisper, Deepgram, AssemblyAI, Rev.ai (speech-to-text)
- **MCP Tools & Servers** — Composio, Smithery, GitHub MCP, Stripe MCP, Figma MCP, n8n MCP, etc.
- **Web Scrapers & Automation** — Firecrawl, Apify, Browserbase, Playwright, etc.
- **Workspace & Productivity** — Gemini Notebook, M365 Copilot, Notion AI, Perplexity, Otter.ai, etc.
- **Fine-Tuning Platforms** — OpenAI fine-tuning API, Hugging Face AutoTrain, Axolotl, Unsloth, etc.
- **Enterprise AI APIs** — AWS Bedrock, Azure OpenAI, Google Gemini platform (formerly Vertex AI), Snowflake Cortex, etc.
- **ML Training & Deployment** — SageMaker, Google Gemini platform (formerly Vertex AI), Databricks, Azure ML, Modal, etc.
- **Emerging AI Trends** — reasoning models, agents, inference scaling, multimodal, etc.
- **Token Prices** — current input/output pricing per 1M tokens across major commercial LLMs

**Reference sections:**
- **Model Repositories** — HuggingFace, Ollama, Replicate, Together AI, Groq, etc.
- **AI in Databases** — Snowflake Cortex, BigQuery ML, pgvector, Aurora ML, etc.
- **Observability & Cost** — LangSmith, Helicone, Weights & Biases, Arize AI, etc.
- **LLM Optimization** — prompt caching, semantic caching, model right-sizing, RAG vs long context, etc.
- **Local Models** — Ollama, llama.cpp, LM Studio, Open WebUI, etc.
- **Context Files** — CLAUDE.md, AGENTS.md, copilot-instructions.md and other AI coding instruction files
- **Pick a Model** — best model and runner-up for 22 everyday tasks
- **Daily AI News** — headlines from Reuters, AP News, WSJ, Bloomberg, CNBC and more, split into Industry and Vendor columns

## How Rankings Work

Rankings use real-world adoption signals (API volume, developer surveys, GitHub stars, enterprise deployment patterns) grounded by live web research before every generation. Each ranked section is independently scored by two models from different companies:

- **Claude Opus 5.6** — primary ranking
- **GPT-6 Luna** — independent cross-check

Each tool shows an agreement badge:
- ✅ **Consensus** — both models agree on rank
- 🟡 **Minor diff** — ranked within 2 positions of each other
- 🔴 **Disagree** — ranked 3+ positions apart
- ⚪ **GPT excluded** — GPT-6 Luna didn't include this tool in its top list

Using two models from different companies matters: Claude and GPT-6 Luna have different training data, so disagreements are meaningful signals rather than noise.

## Architecture

```
pipeline.py          # Orchestrator: research → generate → validate → build
generator.py         # Claude Opus + GPT-6 Luna → writes content/*.json (parallel)
research.py          # Web search (Firecrawl → Tavily → Serper) — live grounding
validate_links.py    # URL checker: fetches pages, judges relevance via Haiku
build.py             # Reads JSON → renders docs/ via Jinja2
build_standalone.py  # Generates self-contained offline HTML versions
check_keys.py        # Validate, rotate, and sync API keys to GitHub Secrets
config.json          # Site identity: title, author, tagline, about URL
url_overrides.json   # Permanent fix/skip registry for known problem URLs
include.json         # Whitelist of authoritative domains for auto-fixer
vendor_changelogs.json # Changelog links shown on the news page
product_changes.json # Confirmed renames, buyouts and shutdowns (dashboard table + prompts)
candidates.json      # Tools each ranked section must consider (edit to add candidates)
templates/           # Tailwind CSS dashboard + news templates
checkpoints/         # Pipeline stage checkpoints (skip completed stages on re-run)
content/             # Auto-generated JSON (committed by Actions)
docs/                # Static site served by GitHub Pages
.github/workflows/refresh.yml  # Monthly full + twice-daily news cron
.github/workflows/rename-watch.yml  # Monthly check for renamed, acquired or discontinued products
```

## Running Locally

### 1. Clone and install
```bash
git clone https://github.com/nosnow111/ai-landscape.git
cd ai-landscape
pip install -r requirements.txt
```

### 2. Add API keys
```bash
cp .env.example .env
# Edit .env:
#   ANTHROPIC_API_KEY=   (required — Claude Opus primary generation)
#   TAVILY_API_KEY=      (required — live web research)
#   OPENAI_API_KEY=      (recommended — GPT-6 Luna cross-check; falls back to Sonnet if missing)
#   FIRECRAWL_API_KEY=   (optional — research primary; Tavily used if missing)
#   SERPER_API_KEY=      (optional — research tertiary fallback)
```

### 3. Run
```bash
python pipeline.py              # full pipeline: research → generate → validate → build
open docs/index.html
```

#### Pipeline options (save API quota by running partial stages)
```bash
python pipeline.py --only=build                    # rebuild HTML only — zero API calls
python pipeline.py --from=generate                 # skip research, re-generate from cached data
python pipeline.py --from=validate                 # re-validate + rebuild only
python pipeline.py --force                         # ignore checkpoints, run everything fresh
python pipeline.py --sections=voice_gen --force    # regenerate one section only (skips validate)
python pipeline.py --sections=ai_news --force      # refresh news only (~1 min)
```

#### All content sections (pass any key to --sections)
| Key | Tab | Description |
|---|---|---|
| `ai_assistants` | Assistants | ChatGPT, Claude.ai, Gemini, Copilot, Grok… ranked by deliberate use |
| `code_tools` | Code | GitHub Copilot, Cursor, Claude Code, Devin… ranked by adoption |
| `models` | Models | GPT, Claude, Gemini, Llama, DeepSeek… ranked by usage |
| `image_gen` | Images | ChatGPT, Nano Banana, Midjourney, Firefly… ranked by deliberate use |
| `video_gen` | Video | Runway, Pika, Kling, Luma, HeyGen… ranked by adoption |
| `voice_gen` | Voice | TTS: ElevenLabs, OpenAI TTS, Murf… · STT: Whisper, Deepgram, AssemblyAI… |
| `mcp_tools` | MCP | Composio, Smithery, GitHub MCP, Stripe MCP… ranked by adoption |
| `web_scrapers` | Scrapers | Firecrawl, Apify, Browserbase, Playwright… ranked by adoption |
| `workspace` | Workspace | Gemini Notebook, M365 Copilot, Notion AI, Otter.ai… ranked by adoption |
| `fine_tuning` | Fine-Tuning | OpenAI fine-tuning API, Hugging Face AutoTrain, Axolotl… |
| `enterprise_apis` | Enterprise APIs | AWS Bedrock, Azure OpenAI, Gemini platform (formerly Vertex AI), Snowflake Cortex… |
| `ml_platforms` | ML Platforms | SageMaker, Databricks, Azure ML, Modal… ranked by adoption |
| `emerging_trends` | Trends | Reasoning models, agents, multimodal, inference scaling… |
| `coding_context` | Context Files | CLAUDE.md, .cursorrules, Windsurf rules best practices |
| `repositories` | Repos | HuggingFace, Ollama, Replicate, Together AI, Groq… |
| `databases` | Databases | Snowflake Cortex, BigQuery ML, pgvector, Aurora ML… |
| `observability` | Observability | LangSmith, Helicone, Weights & Biases, Arize AI… |
| `llm_optimization` | LLM Optim. | Prompt caching, semantic caching, model right-sizing… |
| `model_pricing` | Token Prices | Input/output price per 1M tokens for major LLMs |
| `ai_news` | (news strip) | Up to 20 recent headlines; also powers docs/news.html |

#### Link validation
```bash
python validate_links.py             # check all URLs, print report
python validate_links.py --fix       # auto-fix broken (404) links
python validate_links.py --dry-run   # preview fixes without applying
```

#### API key management
```bash
python check_keys.py                              # validate all 5 keys live
python check_keys.py --rotate KEY=newvalue        # validate + write .env + push to GitHub Secret
python check_keys.py --sync-github                # push all current .env values → GitHub Secrets
python check_keys.py --interactive                # prompted update for any invalid keys
```
> Key rotation (generating a new key) must be done manually in each provider's dashboard —
> the script handles everything after that: validation, `.env` update, and GitHub Secret push.
>
> Provider dashboards: [Anthropic](https://console.anthropic.com/settings/keys) · [OpenAI](https://platform.openai.com/api-keys) · [Firecrawl](https://www.firecrawl.dev/app/api-keys) · [Tavily](https://app.tavily.com/home) · [Serper](https://serper.dev/api-key)

## Running Your Own Instance (Fork & Deploy)

Want your own live version? Takes about 10 minutes.

### 1. Fork the repo
Click **Fork** on GitHub. The `content/` and `docs/` folders are already committed so your site will be live immediately with the last generated content.

### 2. Enable GitHub Pages
Go to your fork → **Settings** → **Pages** → Source: **Deploy from a branch** → Branch: `main` / folder: `/docs` → Save.

Your site will be live at `https://<your-username>.github.io/ai-landscape` within a minute.

### 3. Add your API keys as secrets
Go to your fork → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:

| Secret | Where to get it | Required? |
|---|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com | ✅ Required |
| `TAVILY_API_KEY` | app.tavily.com | ✅ Required |
| `OPENAI_API_KEY` | platform.openai.com | Recommended |
| `FIRECRAWL_API_KEY` | firecrawl.dev | Optional |
| `SERPER_API_KEY` | serper.dev | Optional |

### 4. Trigger the first run
Go to **Actions** → **Refresh AI Landscape** → **Run workflow**. It takes ~5 minutes. After that it runs automatically — monthly full refresh on the 1st of each month, news refresh twice a day at 05:00 and 21:17 UTC (GitHub may start scheduled runs hours late).

### What it costs to run
| Item | Cost |
|---|---|
| GitHub Actions + Pages | Free |
| Tavily / Firecrawl (research) | Free tier — 1,000 req/month each; monthly full uses ~93, each news run uses ~6 (two a day) |
| Anthropic (Claude Opus) | ~$19/month (monthly full run ~$3 + ~60 news runs at ~$0.26 each) |
| OpenAI (GPT-6 Luna cross-check) | ~$1–2/month; skip by omitting `OPENAI_API_KEY` |

To run more cheaply: omit `OPENAI_API_KEY` (drops cross-check badges) and use `--only=build` locally to rebuild HTML without any API calls.
