import os
import re
import json
import anthropic
import openai as _openai
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from product_changes import prompt_facts
from vault_client import load_secrets

load_secrets()

_ws_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "")
client = anthropic.Anthropic(
    api_key=os.environ.get("ANTHROPIC_API_KEY"),
    default_headers={"anthropic-workspace-id": _ws_id} if _ws_id else {},
)
_openai_client = _openai.OpenAI(api_key=os.environ.get("OPENAI_API_KEY")) if os.environ.get("OPENAI_API_KEY") else None

_RANK_RULE = (
    "Include between 10 and 15 tools. Start with the top 10 by adoption. "
    "Then check tools ranked #11–15: if their adoption is within ~25% of #10 (no clear gap), "
    "include them. Stop as soon as you see a significant drop-off. "
    "Never pad to 15 — only include beyond 10 when the numbers genuinely cluster together."
)

_URL_RULE = (
    "URL REQUIREMENT: every item's 'url' field MUST be the official product or documentation page "
    "for that exact tool — hosted on the tool's own domain (e.g. x.ai/build, github.com/org/repo, "
    "docs.anthropic.com). "
    "Do NOT use URLs from comparison articles, roundup blogs, press release aggregators, or "
    "third-party review sites (e.g. g2.com, capterra.com, technologymatch.com, kingdee.com, "
    "shivojha.com, techradar.com, bizz.ai, opsworks.co, alphacorp.ai, baeseokjae.github.io) "
    "even if those pages appear in the research data. "
    "Do NOT invent, guess, or hallucinate URLs. "
    "If you cannot identify the official URL for an item, omit that item entirely. "
    "Use the live research data to verify correct official URLs."
)

_STYLE_RULE = (
    "WRITING: every text field is published for website readers who cannot see this prompt. Never mention the "
    "research data, the prompt, or background knowledge, and never tell the reader to verify, confirm or check "
    "something. If a figure is uncertain, call it an estimate or give its date. If a price is unknown, write "
    "'See vendor site'."
)

# Confirmed renames, buyouts and shutdowns (product_changes.json), added to every prompt
_NAME_RULE = (
    "RENAMED PRODUCTS: readers still search for old names, so when a product was renamed in the last two years, "
    "write its name as 'New name (formerly Old name)'. This does not apply to new model versions. "
    "Where a listed product belongs to another company named below, give the owner in its vendor field, or in its "
    "description or features if there is none. "
    "Treat these as verified facts, even where search results use an old name:\n" + prompt_facts()
)

# Phrases that break _STYLE_RULE; found text is sent back to the model for a rewrite
_LEAKED_PHRASES = re.compile(
    r"(supplied|provided) research|research data|in the research|(background|general) knowledge|"
    r"because it was requested|\bverify (current|before|avail|pric)|\bconfirm current|"
    r"should be (checked|verified)|\bcheck (the vendor|vendor|the official)", re.I)


def _leaked_phrases(value) -> list[str]:
    """Errors for text that talks about the prompt or research instead of the subject."""
    if isinstance(value, dict):
        return [e for v in value.values() for e in _leaked_phrases(v)]
    if isinstance(value, list):
        return [e for v in value for e in _leaked_phrases(v)]
    if isinstance(value, str) and (m := _LEAKED_PHRASES.search(value)):
        return [f"remove {m.group(0)!r} from this text, following the WRITING rule: {value[:150]!r}"]
    return []


_OFFICIAL_RULE = (
    "MODEL NAMES AND PRICES: the research data above starts with text fetched today from the vendors' own "
    "model and pricing pages. Treat those pages as authoritative over search snippets and your own knowledge, "
    "which are often out of date. Use the exact model names, prices and context windows shown there. "
    "Do NOT list a model those pages mark as deprecated, retired or shut down, and prefer a vendor's current "
    "models over superseded versions. Use standard (non-batch, non-priority) global rates at the shortest "
    "context tier. If a price changes on a stated date or varies by time of day, give the rate in effect today "
    "and mention the change in any notes field. For a vendor with no official page above, include a model only "
    "if the research data confirms its name and price. "
    "FORMAT: write readable product names (e.g. 'GPT-6.2 Sol', not the API id 'gpt-6.2-sol'). Price fields hold "
    "only a dollar amount such as '$2.00'; put tiers, peak rates and upcoming changes in the notes field if there "
    "is one. context_window is short, such as '1M' or '200K', or 'Not listed' if the pages do not give it. "
    "Do not mention the research data, fetched pages or these instructions in any text field."
)

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "candidates.json")) as _f:
    CANDIDATES = json.load(_f)


# What a candidate must mainly be for, per section in candidates.json
_CANDIDATE_SCOPE = {
    "code_tools": "Leave out tools that are not mainly for coding. ",
    "video_gen": "Leave out tools that cannot generate video with AI. ",
}


def _candidate_rule(key: str) -> str:
    """Prompt text listing the tools a section must rank or explain leaving out."""
    lines = [f"- {c['name']} ({c['url']})" + (f": {c['note']}" if c.get("note") else "") for c in CANDIDATES[key]]
    return (
        "CANDIDATES: evaluate every tool below, plus any other tool the research shows has significant adoption. "
        "The list order means nothing, and being listed is not evidence of adoption. "
        "Treat the notes as verified facts.\n" + "\n".join(lines) + "\n"
        "Each candidate must appear exactly once, with its name written exactly as above: either in 'tools', or in "
        "'considered' with a specific reason of 15 words or fewer. If adoption data is missing, say so in the reason "
        "instead of guessing. GitHub stars show interest, not usage, so never rank on stars alone. "
        f"{_CANDIDATE_SCOPE[key]}A tool closed to new users is losing adoption. "
        "Never tell the reader to confirm or check a price; give the price you have, or 'See vendor site'."
    )


def _missing_candidates(key: str, data: dict) -> list[str]:
    """Errors for candidates that are neither ranked nor explained."""
    if key not in CANDIDATES or not isinstance(data, dict):
        return []
    listed = (data.get(_items_key(key)) or []) + (data.get("considered") or [])
    seen = {_normalize(i.get("name", "")) for i in listed if isinstance(i, dict)}
    return [f"candidate {c['name']!r} is in neither the ranking nor 'considered'"
            for c in CANDIDATES[key] if _normalize(c["name"]) not in seen]


SECTIONS = {
    "code_tools": {
        "title": "Code Generation Tools",
        "prompt": (
            "List the TOP 10 AI code generation and agentic coding tools ranked by actual developer adoption. "
            "Be completely objective — base rankings on developer surveys (Stack Overflow, JetBrains), "
            "download stats, and public adoption data. "
            f"{_candidate_rule('code_tools')} "
            "For each tool cover: vendor, pricing (free tier + paid), key strengths, IDE support, "
            "best use case, and vendor website URL. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of the AI code generation landscape), "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "strengths (list of strings), ide_support (list), best_for (string), url (string)) and "
            "'considered' (array of candidates left out of 'tools', each with: name (string), reason (string))."
        ),
    },
    "models": {
        "title": "Major AI Models",
        "prompt": (
            "List the TOP 10 large language models ranked strictly by real-world developer usage and adoption. "
            "CRITICAL: only include models that are PUBLICLY RELEASED, AVAILABLE TODAY, and NOT RETIRED. "
            "Do NOT include announced-but-unreleased, rumored, beta-only, speculative, or DISCONTINUED models. "
            "If a model name cannot be confirmed as currently available via the research data above, omit it. "
            "Be completely objective and unbiased — do NOT assume any model belongs in the list. "
            "Base rankings on: API call volume, developer surveys (Stack Overflow, JetBrains), "
            "HuggingFace download stats, and public adoption data. "
            "IMPORTANT: also factor in enterprise and aggregator reach — a model available through multiple "
            "cloud aggregators (AWS Bedrock, Azure OpenAI, Google Gemini platform, Snowflake Cortex, IBM watsonx) "
            "has significantly higher real-world adoption than its direct-API numbers suggest, because large "
            "enterprises consume AI through these secure platforms rather than vendor APIs directly. "
            "Weight aggregator coverage as a meaningful positive signal in the ranking. "
            "MODEL NAMING — use the exact name of a specific current model (e.g. the full name with version), "
            "not a bare family name such as 'Qwen' or 'Mistral'. Do NOT invent version numbers or suffixes. "
            "When in doubt, use the version confirmed in research or omit the model entirely. "
            "URL RULE FOR MODELS: generic vendor homepages (deepseek.com, mistral.ai) are only acceptable "
            "when no model-specific page exists. If the validator would find the model's name nowhere on the "
            "linked page, use a models-overview URL (e.g. platform.openai.com/docs/models) instead. "
            "Include whichever models actually qualify; if they do not, omit them. "
            "For each model provide: name, vendor, context window, input/output cost per 1M tokens, "
            "open source flag, usage rank (integer 1=most used), popularity_notes (1 sentence citing the "
            "specific data or reason for this rank, including aggregator availability if relevant; "
            "if no usage figure supports it, start with 'Estimated:'), "
            "key strengths (list), best use case, vendor website URL. "
            f"{_OFFICIAL_RULE} "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentence overview of the LLM landscape today) and "
            "'models' (array SORTED by rank ascending, where each item has: "
            "name, vendor, rank (int), popularity_notes (string), context_window (string), "
            "cost_input (string), cost_output (string), open_source (bool), "
            "strengths (list of strings), best_for (string), url (string))."
        ),
    },
    "repositories": {
        "title": "Model Repositories & Platforms",
        "prompt": (
            "Describe the major open AI model repositories and developer inference platforms: "
            "Hugging Face, Ollama, Replicate, Together AI, Fireworks AI, SiliconFlow, and similar. "
            "These are open hubs and developer-facing inference APIs — NOT enterprise aggregators "
            "(Bedrock, Azure OpenAI) or MLOps platforms (SageMaker, Google Gemini platform), which are separate. "
            "For each cover: purpose, number of models (approx), pricing model, "
            "key features, and who it is best suited for. "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentence overview of the open model repository ecosystem) and "
            "'platforms' (array where each item has: "
            "name, purpose (string), model_count (string), pricing (string), "
            "features (list of strings), best_for (string), url (string))."
        ),
    },
    "enterprise_apis": {
        "title": "Enterprise Model APIs",
        "prompt": (
            "List and compare the major enterprise AI model API aggregators — cloud platforms that let "
            "corporations access foundation models (GPT, Claude, Llama, etc.) via a secure managed API "
            "without data leaving their cloud environment. "
            "Include: AWS Bedrock, Azure OpenAI Service, Google Gemini platform Model Garden (formerly Vertex AI), "
            "Snowflake Cortex AI, IBM watsonx, Cloudflare Workers AI, Oracle Cloud AI, and others. "
            "For each cover: which foundation models are available, data residency/compliance features, "
            "pricing model, key enterprise features (VPC, audit logs, fine-tuning support), and best_for. "
            "Also include a 'why_enterprises_use_aggregators' field explaining why companies use these "
            "instead of vendor APIs directly. "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentences on the enterprise model API landscape), "
            "'why_enterprises_use_aggregators' (list of 4-5 strings — reasons like data residency, "
            "compliance, single billing, existing cloud contracts), and "
            "'platforms' (array ranked by enterprise adoption, each with: "
            "name, vendor, rank (int), available_models (list of strings), "
            "data_residency (bool), compliance (list of strings), pricing (string), "
            "key_features (list of strings), best_for (string), url (string))."
        ),
    },
    "ml_platforms": {
        "title": "ML Training & Deployment Platforms",
        "prompt": (
            "List and compare the major end-to-end ML platforms used for training, fine-tuning, "
            "experimenting with, and deploying machine learning models at scale. "
            "Include: AWS SageMaker, Google Gemini platform (formerly Vertex AI; full platform), Azure Machine Learning, "
            "Databricks (MLflow + Mosaic AI), DataRobot, H2O.ai, Weights & Biases (as MLOps), "
            "Modal, and others that qualify by actual enterprise adoption. "
            "For each cover: what it does (training, deployment, experiment tracking, etc.), "
            "cloud provider, pricing model, who uses it, key differentiators, and url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentences on the ML platform landscape and when you need one vs. just using a model API) and "
            "'platforms' (array ranked by enterprise adoption, each with: "
            "name, vendor, rank (int), cloud (string), capabilities (list of strings), "
            "supports_training (bool), supports_deployment (bool), pricing (string), "
            "best_for (string), url (string))."
        ),
    },
    "databases": {
        "title": "AI in Major Databases",
        "prompt": (
            "Explain AI/ML capabilities built into these databases and data platforms: "
            "Snowflake (Cortex AI), Google BigQuery (BigQuery ML + Gemini platform), "
            "PostgreSQL (pgvector + pgai), Amazon Aurora ML, Amazon Redshift ML, "
            "Databricks (Mosaic AI + Vector Search), and MongoDB Atlas Vector Search. "
            "Treat Aurora ML and Redshift ML as SEPARATE entries — they are different services. "
            "For vector_search: be precise — mark true ONLY if the platform has native built-in "
            "vector search. If support is only via a third-party extension (e.g. pgvector on Aurora), "
            "mark vector_search as false and explain in vector_search_notes. "
            "For the url field: provide the specific AI feature documentation page, "
            "NOT the generic product homepage. "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentence overview of AI capabilities in modern databases) and "
            "'databases' (array where each item has: "
            "name, ai_feature (string), description (string), vector_search (bool), "
            "vector_search_notes (string — clarify native vs extension vs not supported), "
            "llm_integration (string), pricing_notes (string), url (string))."
        ),
    },
    "observability": {
        "title": "AI Observability, Cost & Monitoring",
        "prompt": (
            "Compare AI observability and cost monitoring tools: LangSmith, Helicone, "
            "Weights & Biases (W&B), Arize AI, LangFuse, and OpenLLMetry. "
            "For each cover: what it monitors, key features, pricing, and best use case. "
            "Also include 3-4 general tips for reducing LLM API costs. "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of why AI observability matters), "
            "'tools' (array with: name, monitors (string), features (list), pricing (string), best_for (string), url (string)), "
            "and 'cost_tips' (array of strings)."
        ),
    },
    "image_gen": {
        "title": "AI Image Generation",
        "prompt": (
            "List the TOP 10 AI image generation tools ranked by deliberate use: how many people choose the tool "
            "in order to create images. "
            "A large user base is not enough on its own. For a tool inside a bigger product (a chat assistant, "
            "design suite, social app or search engine), count only the people who use it to generate images, and "
            "never rank it on the product's total users. Weigh image-specific figures (images created, image users), "
            "surveys of which image tool people use, visits to the image tool itself, and API or model downloads. "
            "State this method in the summary in one sentence, and say the order is an estimate where figures are missing. "
            "Use current official product names and leave out retired ones. OpenAI's image model is GPT Image (used in "
            "ChatGPT), which replaced DALL-E 3. Google's is Nano Banana (used in Gemini), which replaced Imagen. "
            "Do NOT invent codenames or model variants. "
            "Consider: ChatGPT, Google Nano Banana, Midjourney, Stable Diffusion, Flux, Adobe Firefly, Ideogram, "
            "Leonardo AI, Canva AI, Meta AI, Grok, Microsoft Bing Image Creator, and others. The order here means nothing. "
            "For each tool cover: vendor, pricing (free tier + paid), key strengths, output quality, best use case, url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentence overview of the AI image generation landscape) and "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "strengths (list of strings), best_for (string), url (string))."
        ),
    },
    "voice_gen": {
        "title": "AI Voice — TTS & STT",
        "prompt": (
            "Produce two ranked lists for the AI voice landscape: "
            "1) TOP 10 text-to-speech (TTS) / voice generation tools ranked by actual developer and user adoption. "
            "Include: ElevenLabs, OpenAI TTS (tts-1 / tts-1-hd), Google Cloud TTS / WaveNet, "
            "Amazon Polly, Microsoft Azure TTS (Neural TTS), Murf AI, "
            "Resemble AI, Cartesia, and any others with significant adoption. "
            "Only include services that are currently available. Do NOT include PlayHT or LOVO; both have shut down. "
            "For each TTS tool cover: vendor, pricing (free tier + paid), voice quality rating, "
            "voice cloning support (bool), languages supported (count or list), "
            "real-time streaming support (bool), key strengths, best use case, url. "
            "2) TOP 10 speech-to-text (STT) / transcription tools ranked by actual adoption. "
            "Include: OpenAI Whisper (open-source + API), Deepgram, AssemblyAI, "
            "Google Cloud Speech-to-Text, AWS Transcribe, Microsoft Azure STT, "
            "Rev.ai, Speechmatics, Gladia, and others with real traction. "
            "For each STT tool cover: vendor, pricing (free tier + paid), word error rate (string), "
            "real-time transcription support (bool), languages supported (count or list), "
            "key strengths, best use case, url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of the AI voice landscape covering both TTS and STT trends), "
            "'tts_tools' (array SORTED by adoption rank for text-to-speech, each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "voice_cloning (bool), languages (string), streaming (bool), "
            "strengths (list of strings), best_for (string), url (string)), "
            "'stt_tools' (array SORTED by adoption rank for speech-to-text, each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "word_error_rate (string), real_time (bool), languages (string), "
            "strengths (list of strings), best_for (string), url (string))."
        ),
    },
    "video_gen": {
        "title": "AI Video Generation",
        "prompt": (
            "List the TOP 10 AI video generation tools ranked by deliberate use: how many people choose the tool "
            "in order to generate video with AI. "
            "A large user base is not enough on its own. For a tool inside a bigger product (a video editor, design "
            "suite, chat assistant or social app), count only the people who use it to generate video, and never rank "
            "it on the product's total users. Weigh surveys of which video tool people use, visits to the video tool "
            "itself, API usage shares, customer counts and video-specific figures. Each of these covers a different "
            "group (marketers, website visitors, developers, enterprises), so combine them and do not let one decide "
            "the order. The measured usage tables in the research cover many tools at once, so check every candidate "
            "against them, and never say a tool has no usage data if it appears in one. A missing entry is not zero use. "
            "Ignore 'best tools' articles as evidence of use, and prefer a company's own figures or a named study over "
            "statistics blogs. "
            "State this method in the summary in one sentence, and say the order is an estimate. "
            "CRITICAL: only include tools that are currently available and NOT discontinued. "
            "Do NOT include Sora or Haiper — both were discontinued. "
            f"{_candidate_rule('video_gen')} "
            "For each tool cover: vendor, pricing, key strengths, max video length/resolution, best use case, url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of the AI video generation landscape), "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "max_length (string), max_resolution (string), "
            "strengths (list of strings), best_for (string), url (string)), and "
            "'considered' (array of candidates left out of 'tools', each with: name (string), reason (string))."
        ),
    },
    "ai_assistants": {
        "title": "AI Assistants & Chatbots",
        "prompt": (
            "List the TOP 10 consumer AI assistant and chatbot products ranked by deliberate use: "
            "how many people choose to open the assistant itself. "
            "These are end-user products people interact with directly — NOT the underlying models or APIs. "
            "Include: ChatGPT (OpenAI), Claude (Anthropic), Gemini (Google), Microsoft Copilot, "
            "Grok (xAI), Perplexity AI, Meta AI, Character.AI, Pi (Inflection AI), Poe (Quora), "
            "and any new entrants with significant traction confirmed in the research data. "
            "CRITICAL: only include products that are currently available. Do NOT include discontinued products. "
            "Be completely objective. Monthly active users are the main measure for standalone assistants. "
            "For an assistant built into other apps (Meta AI in WhatsApp and Instagram, Copilot in Windows), the "
            "reported total includes people who only came across it, so weigh survey usage, its own app and its own "
            "website visits above that total. Still report the total in monthly_active_users and say what it includes. "
            "State this method in the summary in one sentence. "
            "For each assistant cover: vendor, pricing (free tier + paid plans), monthly active users "
            "(or best public estimate with source), key capabilities, available platforms "
            "(web/iOS/Android/desktop), best use case, and official URL. "
            f"{_RANK_RULE} {_URL_RULE} "
            "ALSO include a 'recent_launches' array for products launched in the last 3 months that are "
            "NOT yet ranked due to insufficient MAU data. For example: Claude Duet (Anthropic, Oct 2026 — "
            "proactive agent app with memory, skills and connected apps), Grok Bot (xAI, Nov 2026 — "
            "autonomous always-on AI agent that runs on its own cloud computer). Include any others confirmed "
            "in the research data. Each recent_launch item: name, vendor, launched (string), "
            "description (1 sentence), url (string). "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of the consumer AI assistant landscape and key trends), "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "monthly_active_users (string — e.g. '500M+'), platforms (list of strings), "
            "strengths (list of strings), best_for (string), url (string)), and "
            "'recent_launches' (array as described above, empty list [] if none found in research)."
        ),
    },
    "workspace": {
        "title": "AI Productivity & Workspace Tools",
        "prompt": (
            "List the TOP 10 AI productivity and workspace tools ranked by actual user adoption. "
            "These are tools that enhance knowledge work, research, writing, and business workflows — "
            "NOT coding tools. Include tools like: Google NotebookLM/Gemini Notebook, "
            "Microsoft Copilot for M365, Notion AI, Perplexity AI, Google Workspace AI (Gemini in Docs/Gmail), "
            "Grammarly AI, Otter.ai, Wave (wave.com, AI note taker & meeting recorder), "
            "Fireflies.ai, Fathom, Mem.ai, Glean, Grok Bot (xAI's persistent AI agent with its own cloud computer, signs into your tools and does multi-step work autonomously), "
            "and others that qualify by actual usage. "
            "Be objective — rank by real adoption, user counts, and enterprise deployments. "
            "For each tool cover: vendor, pricing (free tier + paid), key capabilities, "
            "which apps/platforms it integrates with, best use case, and url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "ALSO include a 'recent_launches' array for workspace/agent products launched in the last "
            "3 months that are NOT yet ranked due to insufficient adoption data. "
            "Each recent_launch item: name, vendor, launched (string), description (1 sentence), url (string). "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of AI in productivity and workspace tools), "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "capabilities (list of strings), integrations (list of strings), best_for (string), url (string)), and "
            "'recent_launches' (array as described above, empty list [] if none found in research)."
        ),
    },
    "llm_optimization": {
        "title": "LLM Cost & Performance Optimization",
        "prompt": (
            "Produce a practical guide to optimizing LLM usage for cost and performance at inference time "
            "(not training/fine-tuning). Cover the most impactful techniques developers actually use. "
            "For each technique include: name, description, typical token/cost savings (e.g. '30-60% reduction'), "
            "difficulty (Easy/Medium/Hard), works_with (list of providers it applies to), "
            "and a concrete example (1-2 sentences showing how to apply it). "
            "Also include a 'tools' list of real caching/optimization tools (e.g. GPTCache, LangChain, "
            "Helicone, Redis semantic cache, LiteLLM) with name, what it does, pricing, and url. "
            "Return a JSON object with four keys: "
            "'summary' (2-3 sentences on why optimization matters and typical savings achievable), "
            "'techniques' (array of optimization techniques, each with: name, description, savings (string), "
            "difficulty (string), works_with (list), example (string)), "
            "'tools' (array with: name, description, pricing_free (bool), pricing_paid (string), url (string)), "
            "'quick_wins' (list of 5 strings — the highest-impact, lowest-effort things to do first)."
        ),
    },
    "fine_tuning": {
        "title": "LLM Fine-Tuning Platforms",
        "prompt": (
            "List the TOP 10 platforms and tools for fine-tuning large language models, ranked by actual developer "
            "and enterprise adoption. Include managed cloud services and open-source frameworks. "
            "Consider: Hugging Face AutoTrain, Together AI, Replicate, Modal, "
            "Google Gemini platform tuning (formerly Vertex AI), Amazon Bedrock fine-tuning, Axolotl, LLaMA-Factory, Unsloth, "
            "and others that qualify by actual usage. "
            "For each cover: vendor, supported base models, pricing model, whether it requires GPUs locally, "
            "key features, best use case (e.g. domain adaptation, instruction tuning, RLHF), and url. "
            "Also include a 'when_to_fine_tune' field (1 sentence on the right scenario to choose fine-tuning "
            "over RAG or prompt engineering). "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentences on when fine-tuning makes sense vs RAG vs prompting), "
            "'when_to_fine_tune' (3-4 bullet points as a list of strings), and "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "supported_models (list of strings), requires_local_gpu (bool), "
            "features (list of strings), best_for (string), url (string))."
        ),
    },
    "mcp_tools": {
        "title": "MCP Tools & Servers",
        "prompt": (
            "List the TOP 10 MCP (Model Context Protocol) tools ranked by developer adoption. "
            "Cover the full ecosystem in one ranked list: aggregator platforms (Composio, Smithery, mcp.so), "
            "MCP gateways/proxies (agentgateway, Cloudflare MCP, Kong MCP), and the most-installed "
            "individual MCP servers (Playwright MCP, GitHub MCP, Figma MCP, Docker MCP, n8n MCP at https://n8n.io/mcp/, etc.). "
            "Do NOT include MCP clients such as code editors (Grok Build, VS Code) or chat apps. "
            "Rank strictly by real-world developer adoption: installs, GitHub stars, search volume, survey data. "
            "For each tool cover: vendor, type (aggregator / gateway / server), what it connects to or enables, "
            "pricing (free tier + paid), key strengths, best use case, url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentence overview of the MCP ecosystem and why it matters for AI agents), "
            "'ecosystem_note' (1 sentence explaining aggregators vs gateways vs individual servers), and "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), type (string: aggregator|gateway|server), "
            "connects_to (string — what integrations or capabilities it unlocks), "
            "pricing_free (bool), pricing_paid (string), "
            "strengths (list of strings), best_for (string), url (string))."
        ),
    },
    "web_scrapers": {
        "title": "AI Web Scrapers & Browser Automation",
        "prompt": (
            "List the TOP 10 AI-powered web scraping and browser automation tools ranked by developer adoption. "
            "Include tools like Firecrawl, Apify, Browse.ai, Browserbase, AgentQL, Diffbot, Octoparse, "
            "the open-source frameworks AI scraping is commonly built on (Playwright, Puppeteer, Scrapy, Crawlee), "
            "and others that qualify. "
            "Be objective — rank by actual developer usage, GitHub stars, and community adoption. "
            "For each tool cover: vendor, pricing (free tier + paid), key strengths, "
            "AI capabilities (LLM-powered extraction, natural language queries, etc.), best use case, url. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentence overview of AI in web scraping and browser automation) and "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name, vendor, rank (int), pricing_free (bool), pricing_paid (string), "
            "ai_features (list of strings), strengths (list of strings), best_for (string), url (string))."
        ),
    },
    "ai_news": {
        "title": "AI News",
        "prompt": (
            f"TODAY IS {datetime.now(timezone.utc).strftime('%Y-%m-%d')}. "
            "You are a senior tech journalist at a major publication. Compile up to 20 of the most "
            "significant and recent AI news stories. "
            "If live research data is provided above, use it as your primary source. "
            "If no research data is provided, generate news from your training knowledge — use the most "
            "recent stories you know about and do NOT return empty output. "
            "RECENCY RULE: target stories from the past 14 days when possible. Sort most recent first. "
            f"Prefer stories dated after {(datetime.now(timezone.utc) - timedelta(days=14)).strftime('%Y-%m-%d')} "
            "but include older stories if needed to reach at least 7 items. "
            "SOURCE QUALITY: use two tiers of acceptable sources. "
            "Tier 1 — major publications (preferred for all story types): "
            "Reuters, AP News, The Verge, TechCrunch, Wired, Ars Technica, MIT Technology Review, "
            "VentureBeat, Fortune, Forbes, CNBC, MarketWatch, BBC, The Guardian, Nature, Science, "
            "Wall Street Journal, Financial Times, Bloomberg, New York Times, The Information. "
            "Paywalled articles from WSJ/FT/Bloomberg/NYT/MarketWatch are acceptable — include the URL "
            "even if readers need a subscription; the headline and summary still provide value. "
            "Tier 2 — official vendor blogs/newsrooms (acceptable ONLY for first-party announcements "
            "such as model releases, product launches, pricing changes, and API updates): "
            "Anthropic (anthropic.com/news), OpenAI (openai.com/blog), Google DeepMind "
            "(deepmind.google/discover/blog), Google AI (blog.google/technology/ai), "
            "Meta AI (ai.meta.com/blog), Microsoft (blogs.microsoft.com), Mistral (mistral.ai/news), "
            "Hugging Face (huggingface.co/blog), xAI (x.ai/news). "
            "For funding rounds, acquisitions, regulation, and industry analysis always prefer Tier 1. "
            "Do NOT use YouTube videos, niche blogs, press release aggregators, or unknown publications "
            "as sources. If a story only appears in low-quality sources, skip it. "
            "CATEGORY: tag each item as either 'vendor' (first-party announcement from an AI company "
            "about their own product — model launch, pricing change, product update) or 'industry' "
            "(market news, funding, regulation, research, acquisitions, enterprise adoption). "
            "VENDOR FEEDS: if the research data has a 'Vendor announcement feeds' list, it is the most current "
            "record of what vendors published. Include its newest significant posts (models, products, features, "
            "pricing, safety and research announcements) as 'vendor' items, starting from the latest date, and aim "
            "for 6-8 vendor items in total. Skip customer stories, tutorials, tips and event recaps. "
            "CHANGELOGS: if the research data has a 'Vendor changelogs' list, it holds dated product updates, many of them "
            "minor. Include 2-4 of them as extra 'vendor' items: the newest launches that many users would notice (new models, "
            "new features, wider availability, price changes, shutdowns), or fewer if there are not that many. Skip bug fixes, version bumps, admin settings and "
            "small improvements. If an update also has its own announcement post, use that post instead. For source, "
            "give the company name only. Copy the url exactly, including everything after '#'. "
            "NEWS FEEDS: if the research data has a 'News outlet feeds' list, it holds the newest stories from major "
            "publications, often too recent for the search results. Include its significant AI stories as 'industry' "
            "items, starting from the latest date. Skip opinion columns, newsletters, live blogs and stories that "
            "are not mainly about AI. "
            "STORY TYPES to prioritize: major model releases and benchmarks, company funding rounds ($50M+), "
            "regulatory and policy developments, enterprise AI adoption milestones, notable AI safety incidents, "
            "major partnerships or acquisitions, product launches from Anthropic/OpenAI/Google/Meta/Microsoft. "
            "For each story: headline (concise, factual, ≤12 words), summary (2 sentences — what happened "
            "and why it matters), source (publication name only, e.g. 'Reuters' not 'reuters.com'), "
            "date (YYYY-MM-DD — use the 'published' date shown with the source in the research data; "
            "never use today's date for an older article), and url. "
            "Include each story once: do not list two items with the same url or about the same event. "
            f"{_URL_RULE} "
            "Return a JSON object with two keys: "
            "'items' (array of up to 20 news items, most recent first, each with: "
            "headline (string), summary (string), source (string), date (string YYYY-MM-DD), "
            "url (string), category (string — 'vendor' or 'industry')) and "
            "'as_of' (string — today's date YYYY-MM-DD)."
        ),
    },
    "model_pricing": {
        "title": "Model Token Pricing",
        "prompt": (
            f"TODAY IS {datetime.now(timezone.utc).strftime('%Y-%m-%d')}. "
            "Compile a current pricing reference table for the major commercial LLMs available via API. "
            "CRITICAL: only include models that are PUBLICLY AVAILABLE TODAY with confirmed published pricing. "
            "Do NOT include free-only models, models without API access, or models with unconfirmed pricing. "
            "Include the current main models from OpenAI, Anthropic, Google, xAI, Mistral, DeepSeek and Cohere, "
            "plus widely used open-weight models through a hosted API such as Together AI, "
            "and others with confirmed published API pricing. "
            "List 12 to 16 models in total: at most 4 per vendor, the most used first. "
            "Use live research data above to verify current prices — these change frequently. "
            f"{_OFFICIAL_RULE} "
            "For each model include: name, vendor, context_window, input_per_1m (price string e.g. '$2.50'), "
            "output_per_1m (price string), cached_input_per_1m (if the vendor offers prompt caching discount, "
            "otherwise null), free_tier (bool — true if a free tier or free trial exists), "
            "notes (any important pricing nuances: batch discounts, rate limits, tiered pricing), url (pricing page). "
            f"{_URL_RULE} "
            "Return a JSON object with three keys: "
            "'summary' (2-3 sentences on the current state of LLM API pricing and key trends), "
            "'as_of' (today's date YYYY-MM-DD), and "
            "'models' (array sorted by real-world developer adoption — most used first, same ordering "
            "as the major LLM rankings — where each item has: "
            "name, vendor, rank (int — adoption rank, 1=most used), context_window (string), "
            "input_per_1m (string), output_per_1m (string), "
            "cached_input_per_1m (string or null), free_tier (bool), notes (string), url (string))."
        ),
    },
    "coding_context": {
        "title": "AI Coding Context Files",
        "prompt": (
            "Produce a practical guide to AI coding context files — project-level instruction files "
            "that major AI coding tools read to understand a codebase before assisting. "
            "Cover every tool that supports such a file, including: "
            "CLAUDE.md (Claude Code — read from project root and ~/.claude/CLAUDE.md), "
            ".cursor/rules or .cursorrules (Grok Build, the new name for Cursor; the file names kept 'cursor'), "
            ".github/copilot-instructions.md (GitHub Copilot), "
            ".windsurf/rules or .windsurfrules (Devin Desktop, the new name for Windsurf), "
            ".aider.conf.yml / CONVENTIONS.md (Aider), "
            "and any others confirmed in research. "
            "For each tool cover: file name and location, what the tool uses it for, "
            "character/token limits if documented, what content works best. "
            "Also produce a 'best_practices' section with community-validated advice on: "
            "what belongs in context files (architecture decisions, non-obvious constraints, "
            "rejected alternatives with reasons, output artifacts, conventions the tool should follow); "
            "what does NOT belong (task tracking, things obvious from code, debugging notes, git history); "
            "and common mistakes. "
            "Also produce a 'common_mistakes' list. "
            f"{_URL_RULE} "
            "Return a JSON object with four keys: "
            "'summary' (2-3 sentences on why context files matter and how they differ across tools), "
            "'tools' (array where each item has: name, tool (the AI coding tool), file_path (string), "
            "purpose (string), limits (string or null), tips (list of strings), url (string)), "
            "'best_practices' (array of {title, description} objects), "
            "'common_mistakes' (array of {mistake, fix} objects)."
        ),
    },
    "emerging_trends": {
        "title": "Emerging AI Trends",
        "prompt": (
            "List the TOP 10 emerging trends and technologies in AI ranked by momentum and near-term impact. "
            "Focus on trends that are gaining rapid adoption or reshaping how AI is built and used — "
            "for example: reasoning models (chain-of-thought, extended thinking), agentic/multi-agent systems, "
            "AI coding agents, inference-time compute scaling, multimodal models, computer use/UI agents, "
            "voice AI, AI in edge devices, model distillation, small language models (SLMs), "
            "AI-generated synthetic training data, LLM fine-tuning going mainstream, "
            "open-source model parity with closed models. "
            "Rank by current momentum: how fast the trend is growing, how many major players are investing in it, "
            "and how quickly it is moving from research to production. "
            "Key examples must be current and widely used: name products and model families that the research or the verified facts "
            "show are available today, and never one that was retired, replaced or renamed. Prefer a family name "
            "('Google Gemini') over a version, unless the research confirms that version is the latest. "
            "For each trend cover: a clear name, description (2-3 sentences), maturity stage "
            "(Emerging / Growing / Mainstream), key examples (companies, models, or tools driving it), "
            "why it matters (1 sentence on the real-world impact), and a representative URL "
            "(e.g. a leading paper, product, or news article). "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentence overview of where AI is heading in the next 12 months) and "
            "'trends' (array SORTED by momentum rank, where each item has: "
            "name (string), rank (int), description (string), maturity (string), "
            "examples (list of strings), why_it_matters (string), url (string))."
        ),
    },
    "local_inference": {
        "title": "Local Model Runners",
        "prompt": (
            "List the TOP 10 tools for running large language models locally on your own machine — "
            "ranked by actual developer adoption and download/install counts. "
            "These are runtimes, servers, or desktop apps that let users run open-source LLMs "
            "(Llama, Mistral, Qwen, DeepSeek, etc.) without sending data to any cloud API. "
            "Include: Ollama, LM Studio, llama.cpp, Jan, GPT4All, TextGen (formerly text-generation-webui), "
            "Kobold.cpp, Tabby (TabbyML), Open WebUI, LocalAI, and others with significant adoption. "
            "For each cover: what it is, supported platforms (Mac/Windows/Linux), "
            "supported model formats (GGUF, MLX, etc.), key features (GUI, API server, OpenAI-compatible, etc.), "
            "best for (who should use it), and official URL. "
            f"{_RANK_RULE} {_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentences on why local inference matters and when to use it vs cloud APIs) and "
            "'tools' (array SORTED by adoption rank, where each item has: "
            "name (string), rank (int), description (string), "
            "platforms (list of strings — e.g. ['Mac', 'Windows', 'Linux']), "
            "formats (list of strings — e.g. ['GGUF', 'MLX']), "
            "features (list of strings), best_for (string), url (string))."
        ),
    },
    "model_use_cases": {
        "title": "Best Model by Use Case",
        "prompt": (
            "Create a practical guide for everyday users: for each common task, recommend the BEST AI model "
            "to use, plus a runner-up. Base recommendations on real-world performance benchmarks, user "
            "reviews, and expert consensus as of 2026. Be objective — do NOT default to the same model for "
            "everything. Different tasks have genuinely different best choices. "
            "Cover exactly these 22 tasks grouped by category: "
            "WRITING: (1) Write a short essay or article, (2) Draft a professional email, "
            "(3) Write a resume or cover letter, (4) Creative writing / fiction / storytelling; "
            "LEARNING: (5) Explain a complex concept simply, (6) Help with homework or studying, "
            "(7) Learn a new language; "
            "WORK & PRODUCTIVITY: (8) Summarize a long document or report, "
            "(9) Research a topic and produce a briefing, (10) Create a presentation outline, "
            "(11) Brainstorm ideas; "
            "CODING: (12) Write or generate code, (13) Debug existing code, "
            "(14) Explain what code does; "
            "DATA & ANALYSIS: (15) Analyze data or interpret results, (16) Write SQL or spreadsheet formulas; "
            "PERSONAL: (17) Plan a trip or itinerary, (18) Get quick factual answers or Q&A; "
            "FINANCE: (19) Explain a financial concept (Roth IRA, index funds, compound interest), "
            "(20) Analyze a financial document or earnings report, "
            "(21) Model a financial scenario (retirement savings, compound growth, withdrawal rates), "
            "(22) Research a stock or company. "
            "CRITICAL — recommend ONLY models listed as current on the official vendor pages in the research data "
            "above, spelled exactly as shown there. Perplexity is also allowed. "
            "Do NOT invent names or use subscription tiers (e.g. 'Claude Pro'). "
            "For free_option, name the free consumer app or open-weight model that best suits that task. "
            f"{_OFFICIAL_RULE} "
            "Base recommendations on objective 2026 benchmark data — "
            "be unbiased across vendors; different tasks genuinely suit different models. "
            f"{_URL_RULE} "
            "Return a JSON object with two keys: "
            "'summary' (2-3 sentences on how to pick the right model for the job) and "
            "'use_cases' (array of exactly 22 items, where each has: "
            "task (string — the task name), category (string — one of: Writing, Learning, "
            "Work & Productivity, Coding, Data & Analysis, Personal, Finance), "
            "icon (string — a single relevant emoji), "
            "description (string — one sentence on what this task involves), "
            "top_model (string — the single best model name), "
            "top_model_url (string — direct URL to that model's page or chat interface), "
            "runner_up (string — second best model name), "
            "runner_up_url (string — URL for the runner-up), "
            "why (string — 1-2 sentences explaining why top_model wins for this task), "
            "free_option (string — which free tier or open-source option works for this task, e.g. "
            "'Claude.ai free / ChatGPT free' or 'Gemini free tier'))."
        ),
    },
}

CONTENT_DIR = os.path.join(os.path.dirname(__file__), "content")

# Sections that have ranked items — eligible for dual-model cross-check
RANKED_SECTIONS = {
    "code_tools", "models", "image_gen", "video_gen",
    "web_scrapers", "workspace", "ai_assistants", "fine_tuning", "ml_platforms", "enterprise_apis",
    "mcp_tools", "emerging_trends",
}

# OpenAI model used as critic, and as primary for GPT_PRIMARY_SECTIONS
OPENAI_MODEL = "gpt-6-luna"

# Sections where GPT is primary to avoid Claude self-promotion bias
GPT_PRIMARY_SECTIONS = {"model_use_cases"}

# Key of the items array within each section's JSON
_ITEMS_KEY = {
    "models": "models",
    "enterprise_apis": "platforms",
    "ml_platforms": "platforms",
    "emerging_trends": "trends",
}


def _items_key(key: str) -> str:
    return _ITEMS_KEY.get(key, "tools")


def _normalize(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]", "", name.lower())


_MAX_RETRIES = 3


def generate_section(key: str, section: dict, research_context: str = "",
                     model: str = "claude-opus-5-6") -> dict:
    import time
    from schemas import validate_section as _validate_section, format_errors_for_prompt
    from run_log import log as _log
    short = model.split("-")[1]  # "sonnet" or "opus"
    print(f"  Generating [{short}]: {section['title']}")
    context_block = ""
    if research_context:
        context_block = (
            f"## Live research data (fetched today)\n{research_context}\n\n"
            "Use the above as your primary source for current rankings, pricing, and adoption data. "
            "If the research mentions tools NOT listed in the prompt below that have significant adoption, "
            "include them — do not limit yourself only to the tools named in the prompt. "
            "Supplement with your own knowledge where the research is incomplete.\n\n"
        )
    base_prompt = (
        f"{context_block}{section['prompt']}\n\n{_NAME_RULE}\n\n{_STYLE_RULE}\n\n"
        "Respond with ONLY valid JSON, no markdown fences, no explanation."
    )
    schema_error_hint = ""
    for attempt in range(_MAX_RETRIES):
        t0 = time.time()
        parse_ok = True
        schema_valid = True
        input_tokens = output_tokens = 0
        try:
            prompt_text = base_prompt
            if schema_error_hint:
                prompt_text += f"\n\n{schema_error_hint}"
            message = client.messages.create(
                model=model,
                max_tokens=16000,  # leaves room for thinking tokens, which count toward the limit
                messages=[{"role": "user", "content": prompt_text}],
            )
            latency_ms = int((time.time() - t0) * 1000)
            input_tokens  = getattr(message.usage, "input_tokens",  0)
            output_tokens = getattr(message.usage, "output_tokens", 0)
            # Newer models may return thinking blocks before the text
            raw = "".join(b.text for b in message.content if b.type == "text").strip()
            if not raw:
                raise ValueError("empty response from API")
            try:
                data = json.loads(raw)
            except Exception:
                parse_ok = False
                raise
            # Schema validation — re-prompt with specific errors on non-final attempts
            valid, errors = _validate_section(key, data)
            errors = errors + _missing_candidates(key, data) + _leaked_phrases(data)
            valid = not errors
            schema_valid = valid
            if not valid:
                schema_error_hint = format_errors_for_prompt(errors)
                _log.llm_call(key, model, "primary", input_tokens, output_tokens,
                              latency_ms, parse_ok=True, schema_valid=False)
                if attempt < _MAX_RETRIES - 1:
                    print(f"  [{short}] {section['title']} schema errors (attempt {attempt+1}) — retrying")
                    for err in errors[:3]:
                        print(f"    {err}")
                    continue
                else:
                    print(f"  [{short}] {section['title']} schema errors on final attempt — using as-is")
                    for err in errors[:3]:
                        print(f"    {err}")
            else:
                _log.llm_call(key, model, "primary", input_tokens, output_tokens, latency_ms)
            import hashlib
            prompt_hash = hashlib.sha256(base_prompt.encode()).hexdigest()[:12]
            data["_meta"] = {
                "title": section["title"],
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "schema_valid": valid,
                "prompt_hash": prompt_hash,
                "model": model,
            }
            return data
        except Exception as e:
            latency_ms = int((time.time() - t0) * 1000)
            _log.llm_call(key, model, "primary", input_tokens, output_tokens,
                          latency_ms, parse_ok=parse_ok, schema_valid=False)
            if attempt < _MAX_RETRIES - 1:
                wait = 2 ** attempt
                print(f"  [{short}] {section['title']} attempt {attempt + 1} failed ({e}) — retrying in {wait}s")
                time.sleep(wait)
            else:
                raise


def generate_section_gpt(key: str, section: dict, research_context: str = "") -> dict:
    import time
    from run_log import log as _log
    if not _openai_client:
        raise RuntimeError("OPENAI_API_KEY not set — cannot run GPT cross-check")
    print(f"  Generating [{OPENAI_MODEL}]: {section['title']}")
    context_block = ""
    if research_context:
        context_block = (
            f"## Live research data (fetched today)\n{research_context}\n\n"
            "Use the above as your primary source for current rankings, pricing, and adoption data. "
            "If the research mentions tools NOT listed in the prompt below that have significant adoption, "
            "include them. Supplement with your own knowledge where research is incomplete.\n\n"
        )
    prompt_text = f"{context_block}{section['prompt']}\n\n{_NAME_RULE}\n\n{_STYLE_RULE}\n\nRespond with ONLY valid JSON, no markdown fences."
    for attempt in range(_MAX_RETRIES):
        t0 = time.time()
        input_tokens = output_tokens = 0
        try:
            response = _openai_client.chat.completions.create(
                model=OPENAI_MODEL,
                max_completion_tokens=16000,  # includes reasoning tokens
                response_format={"type": "json_object"},
                messages=[
                    {
                        "role": "system",
                        "content": "You are an expert analyst of the AI ecosystem. Respond with valid JSON only.",
                    },
                    {"role": "user", "content": prompt_text},
                ],
            )
            latency_ms    = int((time.time() - t0) * 1000)
            usage         = getattr(response, "usage", None)
            input_tokens  = getattr(usage, "prompt_tokens",     0) if usage else 0
            output_tokens = getattr(usage, "completion_tokens", 0) if usage else 0
            raw = response.choices[0].message.content.strip() if response.choices else ""
            if not raw:
                raise ValueError("empty response from API")
            data = json.loads(raw)
            _log.llm_call(key, OPENAI_MODEL, "critic", input_tokens, output_tokens, latency_ms)
            data["_meta"] = {
                "title": section["title"],
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
            return data
        except Exception as e:
            latency_ms = int((time.time() - t0) * 1000)
            _log.llm_call(key, OPENAI_MODEL, "critic", input_tokens, output_tokens,
                          latency_ms, parse_ok=False)
            if attempt < _MAX_RETRIES - 1:
                wait = 2 ** attempt
                print(f"  [{OPENAI_MODEL}] {section['title']} attempt {attempt + 1} failed ({e}) — retrying in {wait}s")
                time.sleep(wait)
            else:
                raise


def _match_names(primary: list[str], secondary: list[str], same_version: bool = False,
                 phrases: bool = False) -> dict[str, str]:
    """Pair names for the same product across two lists, e.g. "Gemini" and "Google Gemini".

    Each name is used once: identical names first, then the closest wording.
    same_version requires equal version numbers, so different model releases never pair up.
    phrases is for descriptive names (trends), which match when they cover the same subject.
    """
    from eval import _name_variants, _same_item, same_trend

    def closeness(a, b):
        if _normalize(a) == _normalize(b):
            return 2.0
        if same_version and re.findall(r"\d+(?:\.\d+)*", a) != re.findall(r"\d+(?:\.\d+)*", b):
            return 0.0
        shared = max(len(x & y) / len(x | y) for x in _name_variants(a) for y in _name_variants(b))
        if phrases:
            return 0.1 + shared if same_trend(a, b) else 0.0
        if _same_item(a, b):
            return shared
        # "Gemini (Nano Banana)" and "Google Nano Banana (Gemini)": compare with the brackets included
        x, y = (_name_variants(re.sub(r"[()]", " ", n))[0] for n in (a, b))
        overlap = len(x & y) / len(x | y)
        return overlap if overlap >= 0.6 else 0.0

    scored = sorted(((closeness(a, b), a, b) for a in primary for b in secondary), key=lambda t: -t[0])
    pairs = {}
    for score, a, b in scored:
        if score > 0 and a not in pairs and b not in pairs.values():
            pairs[a] = b
    return pairs


def annotate_agreement(key: str, primary: dict, secondary: dict) -> dict:
    """Compare primary (Opus) and secondary (GPT) rankings; annotate agreement level."""
    ik = _items_key(key)
    primary_items = primary.get(ik, [])
    secondary_items = secondary.get(ik, [])

    secondary_ranks = {item.get("name", ""): item.get("rank") for item in secondary_items}
    pairs = _match_names([item.get("name", "") for item in primary_items], list(secondary_ranks),
                         same_version=(key == "models"), phrases=(key == "emerging_trends"))

    for item in primary_items:
        p_rank = item.get("rank")
        s_rank = secondary_ranks.get(pairs.get(item.get("name", "")))
        item["sonnet_rank"] = s_rank
        if s_rank is None:
            item["rank_agreement"] = "excluded"   # GPT didn't include it
        elif abs(p_rank - s_rank) == 0:
            item["rank_agreement"] = "strong"
        elif abs(p_rank - s_rank) <= 2:
            item["rank_agreement"] = "minor"
        else:
            item["rank_agreement"] = "disagree"

    # Tools in GPT's top 10 that Opus didn't include
    additions = [
        item["name"] for item in secondary_items
        if item.get("rank", 99) <= 10 and item.get("name", "") not in pairs.values()
    ]
    if additions:
        primary["notable_sonnet_additions"] = additions
    else:
        primary.pop("notable_sonnet_additions", None)

    primary["cross_checked"] = True
    return primary


def _previous_trend_names() -> str:
    """Names now on the site, so the same trend keeps its name. Alphabetical, so the old order gives no hint."""
    try:
        with open(os.path.join(CONTENT_DIR, "emerging_trends.json")) as f:
            names = sorted(t["name"] for t in json.load(f)["trends"])
    except (OSError, ValueError, KeyError):
        return ""
    return (
        "\n\n## Trend names now on the site (alphabetical, not ranked)\n" + "\n".join(f"- {n}" for n in names)
        + "\nIf you include the same trend, use its name exactly as written here. This list is only for naming: "
        "choose and rank trends from current evidence, drop ones that lost momentum and add new ones."
    )


def run_generation(sections: list = None, research_data: dict = None):
    os.makedirs(CONTENT_DIR, exist_ok=True)
    targets = sections or list(SECTIONS.keys())
    print(f"[{datetime.now(timezone.utc).isoformat()}] Starting content generation...")

    if research_data is None:
        research_data = {}
        if os.environ.get("TAVILY_API_KEY"):
            print("  Running web research...")
            from research import research_all
            research_data = research_all()
        else:
            print("  No TAVILY_API_KEY found — skipping web research.")

    def _prompt_hash(key: str, context: str) -> str:
        import hashlib
        raw = SECTIONS[key]["prompt"] + _NAME_RULE + context[:200]
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def _generate_and_save(key):
        section_research = research_data.get(key, {})
        context = section_research.get("context", "") if isinstance(section_research, dict) else ""
        sources = section_research.get("sources", []) if isinstance(section_research, dict) else []
        if key == "emerging_trends":
            context += _previous_trend_names()

        # Skip if existing content was produced with the exact same prompt spec + research context.
        # This catches the case where --force was not passed but the prompt changed between runs.
        existing_path = os.path.join(CONTENT_DIR, f"{key}.json")
        current_hash = _prompt_hash(key, context)
        if os.path.exists(existing_path):
            try:
                existing = json.loads(open(existing_path).read())
                stored_hash = existing.get("_meta", {}).get("prompt_hash")
                if stored_hash and stored_hash == current_hash:
                    print(f"  [{key}] prompt+context unchanged — skipping (hash={stored_hash})")
                    return
            except Exception:
                pass

        if key in GPT_PRIMARY_SECTIONS:
            # GPT is primary (avoids Claude self-promotion bias for use-case recommendations)
            if _openai_client:
                print(f"  [{OPENAI_MODEL} primary] {SECTIONS[key]['title']}")
                data = generate_section_gpt(key, SECTIONS[key], context)
            else:
                print(f"  [{key}] No OpenAI key — falling back to Opus for GPT-primary section")
                data = generate_section(key, SECTIONS[key], context, "claude-opus-5-6")
        elif key in RANKED_SECTIONS:
            # Opus is primary; GPT cross-checks (falls back to Sonnet if no OpenAI key)
            with ThreadPoolExecutor(max_workers=2) as ex:
                f_opus = ex.submit(generate_section, key, SECTIONS[key], context, "claude-opus-5-6")
                if _openai_client:
                    f_cross = ex.submit(generate_section_gpt, key, SECTIONS[key], context)
                else:
                    f_cross = ex.submit(generate_section, key, SECTIONS[key], context, "claude-sonnet-5-6")
                opus_err = None
                try:
                    data = f_opus.result()
                except Exception as e:
                    opus_err = e
                try:
                    cross_data = f_cross.result()
                except Exception as e:
                    if opus_err is not None:
                        raise
                    print(f"  [{key}] Cross-check failed ({e}) — keeping Opus result without agreement badges")
                    cross_data = None
                if opus_err is not None:
                    from run_log import log as _log
                    print(f"  [{key}] Opus failed ({opus_err}) — using GPT result as primary")
                    _log.llm_call(key, "claude-opus-5-6", "fallback", 0, 0, 0, fallback_used=True, parse_ok=False)
                    data = cross_data
            if cross_data is not None:
                data = annotate_agreement(key, data, cross_data)
        else:
            try:
                data = generate_section(key, SECTIONS[key], context)
            except Exception as e:
                if key == "ai_news":
                    print(f"  [ai_news] Opus failed ({e}) — trying Sonnet fallback")
                    data = generate_section(key, SECTIONS[key], context, "claude-sonnet-5-6")
                else:
                    raise

        if key == "ai_news" and "items" in data:
            cutoff_strict = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d")
            cutoff_loose  = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
            before = len(data["items"])
            strict = [item for item in data["items"] if item.get("date", "") >= cutoff_strict]
            loose  = [item for item in data["items"] if item.get("date", "") >= cutoff_loose]
            if len(strict) >= 5:
                data["items"] = strict
                dropped = before - len(strict)
                if dropped:
                    print(f"  [ai_news] dropped {dropped} item(s) older than {cutoff_strict}")
            elif len(loose) >= 5:
                data["items"] = loose
                print(f"  [ai_news] only {len(strict)} within 14d — using 30d window ({len(loose)} items)")
            else:
                print(f"  [ai_news] keeping all {before} items (research may be stale or empty)")

            # Don't overwrite existing file if new generation produced 0 items
            existing_path = os.path.join(CONTENT_DIR, "ai_news.json")
            if not data.get("items") and os.path.exists(existing_path):
                print("  [ai_news] 0 items generated — keeping existing ai_news.json")
                return

        if sources:
            data["sources"] = sources
        path = os.path.join(CONTENT_DIR, f"{key}.json")
        with open(path, "w") as f:
            json.dump(data, f, indent=2)
        print(f"  Saved {path}")

    with ThreadPoolExecutor(max_workers=len(targets)) as executor:
        futures = {executor.submit(_generate_and_save, key): key for key in targets}
        for future in as_completed(futures):
            key = futures[future]
            try:
                future.result()
            except Exception as e:
                print(f"  ERROR generating {key}: {e}")
    print("Done.")


if __name__ == "__main__":
    run_generation()
