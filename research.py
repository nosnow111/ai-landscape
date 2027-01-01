"""
Web research for content generation.

Provider priority:
  1. Firecrawl — AI-optimized search + content extraction; uses FIRECRAWL_API_KEY
  2. Tavily    — best answer synthesis; uses TAVILY_API_KEY
  3. Serper    — Google results fallback; uses SERPER_API_KEY
  4. None      — skips research; Claude generates from training data only

Set whichever key(s) you have in Vault or .env. Firecrawl is tried first (1,000 free/month),
then Tavily, then Serper. All three give the same 1,000 free queries/month or better.
"""

import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin
from xml.etree import ElementTree
from vault_client import load_secrets

load_secrets()

# Current month/year injected into time-sensitive queries at module load
_THIS_MONTH = datetime.now().strftime("%B %Y")   # e.g. "October 2026"
_THIS_WEEK  = datetime.now().strftime("%Y-%m-%d") # e.g. "2026-10-30"

# Vendor blog domains + major news outlets — for extended vendor-announcement query
_VENDOR_DOMAINS_EARLY = [
    "anthropic.com", "openai.com", "deepmind.google", "blog.google",
    "ai.meta.com", "blogs.microsoft.com", "mistral.ai", "x.ai",
    "huggingface.co", "stability.ai", "groq.com", "cohere.com",
    "reuters.com", "apnews.com", "techcrunch.com", "theverge.com",
    "wired.com", "arstechnica.com", "venturebeat.com", "fortune.com",
    "bloomberg.com", "wsj.com", "cnbc.com", "nytimes.com",
]

# Vendor blogs only — direct pull for announcements not yet covered by news outlets
_VENDOR_BLOGS_ONLY = [
    "anthropic.com", "openai.com", "deepmind.google", "blog.google",
    "ai.meta.com", "blogs.microsoft.com", "mistral.ai", "x.ai",
    "huggingface.co", "cohere.com", "groq.com", "stability.ai",
    "aws.amazon.com", "azure.microsoft.com", "cloud.google.com",
]

# Vendors' own model/pricing pages: (label, url, text to start from, max chars).
# Fetched directly because search snippets often carry retired models and old prices.
_OFFICIAL_PAGES = [
    ("Anthropic", "https://docs.anthropic.com/en/docs/about-claude/models", "All models Older", 1900),
    ("Anthropic pricing", "https://docs.anthropic.com/en/docs/about-claude/pricing",
     "Claude Fable 5.2 For demanding reasoning and long-horizon agentic work $", 1500),
    ("OpenAI", "https://developers.openai.com/api/docs/pricing", "Flagship models", 5000),
    ("Google", "https://ai.google.dev/gemini-api/docs/pricing", "{#gemini-4-carbon}", 61000),
    ("xAI", "https://docs.x.ai/docs/models", "Meet grok", 2500),
    ("Mistral", "https://docs.mistral.ai/inference/pricing", "Generalist models", 1500),
    ("DeepSeek", "https://api-docs.deepseek.com/quick_start/pricing", "Model Details", 3500),
    ("Cohere", "https://cohere.com/pricing", "Command R+ 04-2024", 700),
    ("Together AI", "https://docs.together.ai/docs/serverless/models", "Chat models", 4500),
]
_OFFICIAL_SECTIONS = {"models", "model_pricing", "model_use_cases"}

# Pages that measure real use, read whole because search snippets leave out most of the tools.
# (who it covers, url, text where the useful part starts, characters to keep)
_USAGE_PAGES = {
    "video_gen": [
        ("Survey of US marketers and creatives who use AI video at work, July 2026",
         "https://www.arcade.software/state-of-ai-video", "Used, last 6 months", 900),
        ("Website traffic ranking, today. Apps and API use are not counted; Google Labs hosts more than Veo",
         "https://airankings.co/categories/video-generation", "# Tool Category", 2600),
        ("Developer API use through Vercel AI Gateway, last 3 months",
         "https://vercel.com/ai-gateway/leaderboards/video/models", "Videos Generated", 600),
    ],
}

# Vendors' own news feeds, newest first. Search ranks by relevance, so posts from the
# last day or two often never show up in it; the feeds list every post with its date.
_VENDOR_FEEDS = [
    ("OpenAI", "https://openai.com/news/rss.xml"),
    ("Google", "https://blog.google/innovation-and-ai/technology/ai/rss/"),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
    ("Meta", "https://about.fb.com/news/feed/"),
    ("Microsoft Azure", "https://azure.microsoft.com/en-us/blog/feed/"),
    ("Mistral", "https://mistral.ai/news/rss"),
]
_ANTHROPIC_NEWS = "https://www.anthropic.com/news"  # no RSS feed, so the page is parsed
_VENDOR_FEED_DAYS = 7
_VENDOR_FEED_MAX = 12  # posts per vendor

# Vendors' changelogs, for launches that never get a news post. (label, url, reader function name)
_CHANGELOGS = [
    ("Anthropic, Claude apps", "https://claude.com/changelog/rss.xml", "_rss_posts"),
    ("Anthropic, Claude API", "https://platform.claude.com/docs/en/release-notes/feed.xml", "_rss_posts"),
    ("Anthropic, Claude Code", "https://code.claude.com/docs/en/changelog/rss.xml", "_rss_posts"),
    ("Anthropic, product updates", "https://claude.com/resources/product-updates", "_card_posts"),
    ("OpenAI, all products", "https://openai.com/products/release-notes/rss.xml", "_rss_posts"),
    ("OpenAI, ChatGPT", "https://help.openai.com/en/articles/6825453-chatgpt-release-notes", "_dated_heading_posts"),
    ("OpenAI, Codex", "https://learn.chatgpt.com/codex/changelog/rss.xml", "_rss_posts"),
    ("Google, Gemini API", "https://aistudio.google.com/docs/changelog", "_gemini_api_posts"),
    ("Google, Gemini app", "https://gemini.google/release-notes/", "_dated_heading_posts"),
    ("Google, Gemini Enterprise",
     "https://docs.cloud.google.com/static/feeds/gemini-enterprise-agent-platform-release-notes.xml", "_rss_posts"),
    ("Google, Antigravity", "https://antigravity.google/docs/changelog/", "_antigravity_posts"),
]
_CHANGELOG_MAX = 8  # entries per changelog

# News outlets' feeds, for stories too new to show up in search. TechCrunch and
# the Guardian return 403 to scripts, so they are covered by search only.
_NEWS_FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/19854910/device/rss/rss.html"),
    ("The Verge", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("Ars Technica", "https://arstechnica.com/ai/feed/"),
    ("Wired", "https://www.wired.com/feed/tag/ai/latest/rss"),
    ("MIT Technology Review", "https://www.technologyreview.com/topic/artificial-intelligence/feed/"),
    ("Bloomberg", "https://feeds.bloomberg.com/technology/news.rss"),
]
_NEWS_FEED_DAYS = 3
_NEWS_FEED_MAX = 12  # stories per outlet
# Even the outlets' AI feeds carry unrelated stories, so title or description must match
_AI_STORY = re.compile(
    r"\b(AI|A\.I\.|artificial intelligence|machine learning|LLMs?|chatbots?|OpenAI|ChatGPT|Anthropic|Claude|"
    r"Gemini|DeepMind|Copilot|Mistral|xAI|Grok|Nvidia|data cent(?:er|re)s?)\b")

# 2-3 queries per section; ai_news gets 3 = ~28/run × 30 days = ~840/month
QUERIES = {
    "code_tools": [
        "most popular AI code generation tools developer adoption 2026",
        "GitHub Copilot vs Grok Build (formerly Cursor) vs Claude Code usage statistics 2026",
        "Stack Overflow Developer Survey 2026 AI coding agents percent used Codex Copilot Claude Code Cursor",
        "JetBrains developer survey 2026 AI coding agents used at work percent Codex Copilot Claude Code Cursor",
    ],
    "models": [
        "most used large language models developers 2026 currently available not retired",
        "GPT Claude Gemini Llama DeepSeek current models available API 2026 latest versions",
    ],
    "repositories": [
        "Hugging Face model downloads statistics 2026",
        "top AI model repositories platforms adoption 2026",
    ],
    "enterprise_apis": [
        "AWS Bedrock vs Azure OpenAI vs Google Gemini platform (Vertex AI) enterprise adoption 2026",
        "Snowflake Cortex IBM watsonx enterprise AI platform adoption 2026",
    ],
    "ml_platforms": [
        "AWS SageMaker vs Google Gemini platform (Vertex AI) vs Azure ML adoption 2026",
        "Databricks vs SageMaker ML platform comparison 2026",
    ],
    "databases": [
        "AI features databases Snowflake BigQuery PostgreSQL pgvector 2026",
        "vector database adoption enterprise AI 2026",
    ],
    "observability": [
        "LLM observability monitoring tools adoption 2026",
        "AI cost monitoring LangSmith Helicone usage 2026",
    ],
    "voice_gen": [
        "best text-to-speech AI tools 2026 ElevenLabs OpenAI TTS adoption",
        "best speech-to-text transcription AI tools 2026 Deepgram Whisper AssemblyAI comparison",
    ],
    "image_gen": [
        "most popular AI image generation tools users 2026 rankings",
        "survey which AI image generator do people use most to create images 2026 percent",
        "number of images generated 2026 ChatGPT Nano Banana Midjourney Adobe Firefly Canva statistics",
    ],
    "video_gen": [
        f"survey which AI video generation tools marketers and creators use {_THIS_MONTH}",
        f"AI video generation tools share of website traffic ranking {_THIS_MONTH}",
        "most used AI video model API usage share Vercel AI Gateway Seedance Grok Imagine Veo Kling",
    ],
    "llm_optimization": [
        "LLM cost optimization techniques reduce token usage 2026",
        "prompt caching semantic caching LLM API cost reduction 2026",
    ],
    "fine_tuning": [
        "LLM fine-tuning platforms tools adoption 2026 developer survey",
        "OpenAI fine-tuning vs Hugging Face AutoTrain vs Together AI comparison 2026",
    ],
    "mcp_tools": [
        "most popular MCP servers aggregators developer adoption 2026",
        "Composio Smithery agentgateway Playwright MCP GitHub MCP usage statistics 2026",
    ],
    "web_scrapers": [
        "top AI web scraping browser automation tools developers 2026",
        "Firecrawl Apify AgentQL Browserbase adoption 2026",
    ],
    "ai_assistants": [
        "most popular AI chatbot assistant monthly active users 2026 ChatGPT Claude Gemini Copilot",
        "AI assistant adoption statistics consumer usage 2026 Grok Perplexity Meta AI Character AI",
        f"new AI assistant app launched released {_THIS_MONTH} 2026 Claude Duet Grok Bot consumer",
    ],
    "workspace": [
        "most popular AI productivity workspace tools 2026 adoption",
        "NotebookLM Gemini Notebook Microsoft Copilot M365 Notion AI usage 2026",
        f"new AI agent productivity app launched {_THIS_MONTH} 2026 Claude Duet Grok Bot autonomous",
    ],
    "ai_news": [
        f"AI news today {_THIS_WEEK} breaking announcements",
        f"AI news yesterday latest {_THIS_MONTH}",
        f"Anthropic OpenAI Google Meta Microsoft AI release announcement {_THIS_WEEK}",
        f"AI funding regulation enterprise deal {_THIS_WEEK}",
        # Vendor queries use short windows: over 30 days, the month's biggest stories filled every
        # result slot and new launches never surfaced. Older items stay visible via the vendor cache.
        ("Anthropic OpenAI Google Meta Microsoft xAI launches releases new AI model product", 4, _VENDOR_DOMAINS_EARLY),
        # direct pull from vendor blogs — "general" topic, because blogs are not indexed as news
        ("introducing new AI model release product announcement", 7, _VENDOR_BLOGS_ONLY, "general"),
    ],
    "coding_context": [
        "CLAUDE.md best practices AI coding context file 2026 what to include",
        "cursorrules copilot-instructions windsurf rules AI coding assistant context file comparison 2026",
        "CLAUDE.md examples community tips writing project instructions Claude Code 2026",
    ],
    "emerging_trends": [
        "emerging AI trends 2026 gaining momentum",
        "AI reasoning models agents inference compute multimodal trends 2026",
    ],
    "model_pricing": [
        f"OpenAI Claude Gemini API pricing per million tokens {_THIS_MONTH}",
        f"LLM API cost comparison input output tokens 2026 {_THIS_MONTH}",
    ],
    "local_inference": [
        "best local LLM runners Ollama LM Studio llama.cpp adoption downloads 2026",
        "run AI models locally privacy offline Ollama Jan GPT4All TextGen comparison 2026",
    ],
    "model_use_cases": [
        "best AI model for writing essays emails resumes 2026 ChatGPT Claude Gemini comparison",
        "best AI model for coding debugging homework data analysis 2026 benchmark comparison",
    ],
}


# ── Firecrawl ──────────────────────────────────────────────────────────────

def _firecrawl_search(query: str, retries: int = 3) -> dict | None:
    """Returns normalized response dict (Tavily-like shape), or None."""
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key:
        return None
    import requests as _requests
    for attempt in range(retries):
        try:
            resp = _requests.post(
                "https://api.firecrawl.dev/v2/search",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"query": query, "limit": 5},
                timeout=15,
            )
            if resp.status_code == 429:
                wait = 2 ** attempt
                print(f"  Firecrawl rate limited — retrying in {wait}s")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()
            results = []
            for item in data.get("data", {}).get("web", [])[:3]:
                results.append({
                    "url": item.get("url", ""),
                    "content": item.get("description") or item.get("markdown", "")[:400],
                })
            return {"answer": "", "results": results}
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
            else:
                print(f"  Firecrawl error for '{query[:50]}': {e}")
                return None
    return None


# ── Tavily ─────────────────────────────────────────────────────────────────

# Trusted domains for AI news — Tavily restricts its news search to these only.
_NEWS_DOMAINS = [
    "reuters.com", "apnews.com", "techcrunch.com", "theverge.com",
    "wired.com", "arstechnica.com", "technologyreview.com", "venturebeat.com",
    "fortune.com", "forbes.com", "cnbc.com", "marketwatch.com",
    "bbc.com", "bbc.co.uk", "theguardian.com", "bloomberg.com",
    "wsj.com", "ft.com", "nytimes.com", "businessinsider.com",
    "washingtonpost.com", "economist.com", "nature.com", "science.org",
    "axios.com", "theatlantic.com", "fastcompany.com",
]



def _tavily_search(query: str, retries: int = 3, news_mode: bool = False, days: int = 14,
                   domains_override: list | None = None, topic: str = "news") -> dict | None:
    """Returns Tavily response dict, or None if unavailable/rate-limited."""
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        return None
    try:
        from tavily import TavilyClient
        client = TavilyClient(api_key=key)
    except ImportError:
        return None

    for attempt in range(retries):
        try:
            kwargs = dict(
                query=query,
                search_depth="advanced" if news_mode else "basic",
                max_results=3,
                include_answer=True,
            )
            if news_mode:
                kwargs["topic"] = topic
                kwargs["start_date"] = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
                kwargs["include_published_date"] = True
                kwargs["max_results"] = 10
                kwargs["include_domains"] = domains_override if domains_override is not None else _NEWS_DOMAINS
            return client.search(**kwargs)
        except Exception as e:
            msg = str(e)
            if ("429" in msg or "432" in msg or "quota" in msg.lower()) and attempt < retries - 1:
                wait = 2 ** attempt
                print(f"  Tavily rate limited — retrying in {wait}s")
                time.sleep(wait)
            else:
                print(f"  Tavily error for '{query[:50]}': {e}")
                return None
    return None


# ── Serper ─────────────────────────────────────────────────────────────────

def _serper_search(query: str) -> dict | None:
    """Returns normalized response dict (Tavily-like shape), or None."""
    key = os.environ.get("SERPER_API_KEY")
    if not key:
        return None
    try:
        import requests
        resp = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": query, "num": 5},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        results = []
        for item in data.get("organic", [])[:3]:
            results.append({
                "url": item.get("link", ""),
                "content": item.get("snippet", ""),
            })
        answer = data.get("answerBox", {}).get("answer") or data.get("answerBox", {}).get("snippet", "")
        return {"answer": answer, "results": results}
    except Exception as e:
        print(f"  Serper error for '{query[:50]}': {e}")
        return None


# ── unified search ─────────────────────────────────────────────────────────

def _search(query: str, news_mode: bool = False, days: int = 14,
            domains_override: list | None = None, topic: str = "news") -> dict:
    """Try providers in order; for news_mode skip Firecrawl and Serper (no recency filter on either)."""
    if not news_mode:
        result = _firecrawl_search(query)
        if result is not None:
            return result
    result = _tavily_search(query, news_mode=news_mode, days=days,
                            domains_override=domains_override, topic=topic)
    if result is not None:
        return result
    if not news_mode:
        result = _serper_search(query)
        if result is not None:
            return result
    return {}


def _active_provider() -> str:
    if os.environ.get("FIRECRAWL_API_KEY"):
        return "Firecrawl"
    if os.environ.get("TAVILY_API_KEY"):
        return "Tavily"
    if os.environ.get("SERPER_API_KEY"):
        return "Serper"
    return "none"


# ── section research ───────────────────────────────────────────────────────

def _published_day(result: dict) -> str:
    """Published date of a search result as YYYY-MM-DD, or "" if unknown."""
    raw = result.get("published_date") or ""
    try:
        return datetime.fromisoformat(raw[:10]).strftime("%Y-%m-%d")
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(raw).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


def _fetch_official_page(label: str, url: str, start: str, limit: int) -> str:
    """Plain text of a vendor page from `start` onward, or "" if it can't be fetched."""
    import requests as _requests
    from bs4 import BeautifulSoup
    try:
        resp = _requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        text = " ".join(soup.get_text(" ").split())
    except Exception as e:
        print(f"  Official page failed ({label}): {e}")
        return ""
    at = text.find(start)
    if at < 0:
        print(f"  Official page ({label}): '{start}' not found, page layout may have changed")
        at = 0
    return text[at:at + limit]


def official_pages_context() -> tuple[str, list[str]]:
    """Returns (context_text, list_of_source_urls) from the vendors' own pages."""
    with ThreadPoolExecutor(max_workers=len(_OFFICIAL_PAGES)) as ex:
        texts = list(ex.map(lambda p: _fetch_official_page(*p), _OFFICIAL_PAGES))
    blocks, sources = [], []
    for (label, url, _, _), text in zip(_OFFICIAL_PAGES, texts):
        if text:
            blocks.append(f"### {label} ({url})\n{text}")
            sources.append(url)
    if not blocks:
        return "", []
    return f"## Official vendor pages, fetched {_THIS_WEEK}\n" + "\n\n".join(blocks), sources


def usage_pages_context(key: str) -> tuple[str, list[str]]:
    """Returns (context_text, list_of_source_urls) from pages that measure use of this section's tools."""
    blocks, sources = [], []
    for label, url, start, limit in _USAGE_PAGES.get(key, []):
        text = _fetch_official_page(label, url, start, limit)
        if text:
            blocks.append(f"### {label} ({url})\n{text}")
            sources.append(url)
    return ("## Measured usage, full tables\n" + "\n\n".join(blocks) if blocks else ""), sources


def _candidates_context(key: str) -> tuple[str, list[str]]:
    """Search results and GitHub stars for each tool in candidates.json, so none is judged from memory."""
    import requests as _requests
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "candidates.json")) as f:
        candidates = json.load(f).get(key, [])
    kind = {"code_tools": "coding tool", "video_gen": "AI video generator"}[key] if candidates else ""
    lines, sources = [], []
    for c in candidates:
        lines.append(f"### {c['name']}")
        if c.get("repo"):
            try:
                resp = _requests.get(f"https://api.github.com/repos/{c['repo']}", timeout=15)
                resp.raise_for_status()
                repo = resp.json()
                lines.append(f"GitHub {c['repo']}: {repo['stargazers_count']:,} stars, last push {repo['pushed_at'][:10]}")
            except Exception as e:
                print(f"  GitHub lookup failed ({c['repo']}): {e}")
        found = _search(f"{c['name']} {kind} number of active users adoption {_THIS_MONTH}")
        for r in found.get("results", []):
            if r.get("content"):
                lines.append(f"Source ({r['url']}): {r['content'][:400]}")
                sources.append(r["url"])
        time.sleep(0.3)
    if not lines:
        return "", []
    return "## Evidence per candidate\n" + "\n".join(lines), sources


_ATOM = "{http://www.w3.org/2005/Atom}"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"


def _rss_posts(url: str) -> list[tuple]:
    """(day, title, link, description) for each post in an RSS or Atom feed."""
    import requests as _requests
    resp = _requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    posts = []
    root = ElementTree.fromstring(resp.content)
    for entry in root.iter(f"{_ATOM}entry"):
        day = _published_day({"published_date": entry.findtext(f"{_ATOM}published") or entry.findtext(f"{_ATOM}updated")})
        link = next((a.get("href") for a in entry.findall(f"{_ATOM}link") if a.get("rel", "alternate") == "alternate"), None)
        desc = entry.findtext(f"{_ATOM}summary") or entry.findtext(f"{_ATOM}content")
        posts.append((day, entry.findtext(f"{_ATOM}title"), link, desc))
    for item in root.iter("item"):
        day = _published_day({"published_date": item.findtext("pubDate")})
        title, desc = item.findtext("title") or "", item.findtext("description") or ""
        if len(desc) <= len(title):  # changelogs often repeat the title here and put the text in content:encoded
            desc = item.findtext(_CONTENT) or desc
        posts.append((day, title, item.findtext("link"), desc))
    return posts


def _anthropic_posts(url: str) -> list[tuple]:
    """Same shape as _rss_posts, read from the dated links on Anthropic's news page."""
    import requests as _requests
    from bs4 import BeautifulSoup
    resp = _requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    posts = []
    for stamp in BeautifulSoup(resp.content, "html.parser").find_all("time"):
        try:
            day = datetime.strptime(stamp.get_text(strip=True), "%b %d, %Y").strftime("%Y-%m-%d")
        except ValueError:
            continue
        # Nearest link with text around the date. A card's <header> only links to its category.
        link = next((a for p in stamp.parents for a in p.find_all("a", href=True)
                     if a.get_text(strip=True) and not a.find_parent("header")), None)
        if link:
            posts.append((day, link.get_text(" ", strip=True), urljoin(url, link["href"]), ""))
    return posts


def _day(text: str) -> str:
    """'December 24, 2026', 'Dec 24, 2026' or '2026.12.24' as YYYY-MM-DD, or "" if it is not a date."""
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y.%m.%d"):
        try:
            return datetime.strptime(text.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _text_link(url: str, title: str) -> str:
    """Link that scrolls to `title`; gives each entry on a single-page changelog its own URL."""
    return f"{url}#:~:text={quote(title, safe='').replace('-', '%2D')}"


def _page(url: str) -> bytes:
    import requests as _requests
    resp = _requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    return resp.content


def _card_posts(url: str) -> list[tuple]:
    """Same shape as _rss_posts, from linked cards that hold a date, an <h3> title and a <p>."""
    from bs4 import BeautifulSoup
    posts = []
    for card in BeautifulSoup(_page(url), "html.parser").find_all("a", href=True):
        day = next((d for d in map(_day, card.stripped_strings) if d), "")
        if day and card.h3:
            desc = card.p.get_text(" ", strip=True) if card.p else ""
            posts.append((day, card.h3.get_text(" ", strip=True), urljoin(url, card["href"]), desc))
    return posts


def _dated_heading_posts(url: str) -> list[tuple]:
    """Same shape as _rss_posts, from a page with a heading per date and the next heading level per entry."""
    from bs4 import BeautifulSoup
    posts, day, level = [], "", 0
    for h in BeautifulSoup(_page(url), "html.parser").find_all(["h1", "h2", "h3", "h4"]):
        text = h.get_text(" ", strip=True)
        if _day(text):
            day, level = _day(text), int(h.name[1])
        elif day and text and int(h.name[1]) == level + 1:
            desc = []
            for sib in h.find_next_siblings():
                if sib.name == h.name:
                    break
                desc.append(sib.get_text(" ", strip=True))
            posts.append((day, text, _text_link(url, text), " ".join(desc)))
    return posts


def _gemini_api_posts(url: str) -> list[tuple]:
    """Same shape as _rss_posts, from the Markdown embedded in the Gemini API changelog page."""
    parts = re.split(r"^## (\w+ \d{1,2}, \d{4}).*$", html.unescape(_page(url).decode("utf-8")), flags=re.M)
    posts = []
    for date, body in zip(parts[1::2], parts[2::2]):
        for entry in re.split(r"^\*\s+", body, flags=re.M)[1:]:
            text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", " ".join(entry.split())).replace("`", "")
            bold = re.match(r"\*\*(.+?)\*\*:?\s*", text)
            title, desc = (bold[1], text[bold.end():]) if bold else (text[:120], text[120:])
            posts.append((_day(date), title, _text_link(url, title), desc))
    return posts


def _antigravity_posts(url: str) -> list[tuple]:
    """Same shape as _rss_posts, from the <article> per release on the Antigravity changelog."""
    from bs4 import BeautifulSoup
    posts = []
    for article in BeautifulSoup(_page(url), "html.parser").find_all("article", id=True):
        title = next((h for h in article.find_all("h3") if not h.a), None)  # the linked <h3> is the version
        if title and article.time:
            desc = article.p.get_text(" ", strip=True) if article.p else ""
            posts.append((_day(article.time.get_text()), title.get_text(" ", strip=True), f"{url}#{article['id']}", desc))
    return posts


def _feeds_context(kind: str, heading: str, feeds: list, days: int, limit: int, match=None) -> tuple[str, list[str]]:
    """Returns (context_text, list_of_source_urls) of recent posts from (label, url, reader) feeds.

    If `match` is given, only posts whose title or description matches it are kept.
    """
    from bs4 import BeautifulSoup
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

    def _recent(feed):
        label, url, read = feed
        try:
            posts = read(url)
        except Exception as e:
            print(f"  {kind} feed failed ({label}): {e}")
            return []
        if not posts:
            print(f"  {kind} feed ({label}): no posts found, page layout may have changed")
        by_link = {p[2]: p for p in posts if p[0] >= cutoff and p[1] and p[2]
                   and (not match or match.search(f"{p[1]} {p[3] or ''}"))}
        return sorted(by_link.values(), key=lambda p: p[0], reverse=True)[:limit]

    with ThreadPoolExecutor(max_workers=len(feeds)) as ex:
        found = list(ex.map(_recent, feeds))
    lines, sources = [], []
    for (label, _, _), posts in zip(feeds, found):
        for day, title, link, desc in posts:
            desc = " ".join(BeautifulSoup(desc or "", "html.parser").get_text(" ").split())[:300]
            lines.append(f"- {label}, published {day}: {title.strip()} ({link}) {desc}".rstrip())
            sources.append(link)
    print(f"  {kind} feeds: {len(lines)} posts from the last {days} days")
    if not lines:
        return "", []
    return f"## {heading}\n" + "\n".join(lines), sources


def vendor_feeds_context() -> tuple[str, list[str]]:
    """Recent posts from the vendors' own feeds."""
    feeds = [("Anthropic", _ANTHROPIC_NEWS, _anthropic_posts)]
    feeds += [(label, url, _rss_posts) for label, url in _VENDOR_FEEDS]
    return _feeds_context("Vendor", "Vendor announcement feeds", feeds, _VENDOR_FEED_DAYS, _VENDOR_FEED_MAX)


def changelogs_context() -> tuple[str, list[str]]:
    """Recent entries from the vendors' product changelogs."""
    feeds = [(label, url, globals()[reader]) for label, url, reader in _CHANGELOGS]
    return _feeds_context("Changelog", "Vendor changelogs", feeds, _VENDOR_FEED_DAYS, _CHANGELOG_MAX)


def news_feeds_context() -> tuple[str, list[str]]:
    """Recent AI stories from the news outlets' feeds."""
    feeds = [(label, url, _rss_posts) for label, url in _NEWS_FEEDS]
    return _feeds_context("News", "News outlet feeds", feeds, _NEWS_FEED_DAYS, _NEWS_FEED_MAX, _AI_STORY)


def research_section(key: str) -> tuple[str, list[str]]:
    """Returns (context_text, list_of_source_urls)"""
    queries = QUERIES.get(key, [])
    news_mode = (key == "ai_news")
    results = []
    sources = []
    if news_mode:
        for feeds, urls in (vendor_feeds_context(), changelogs_context(), news_feeds_context()):
            if feeds:
                results.append(feeds)
                sources += urls
    for i, query in enumerate(queries):
        if i > 0:
            time.sleep(0.3)
        # support (query, days), (query, days, domains) or (query, days, domains, topic) tuples
        days_override = 14
        domains_override = None
        topic = "news"
        if isinstance(query, tuple):
            query, days_override, *rest = query
            domains_override = rest[0] if rest else None
            topic = rest[1] if len(rest) > 1 else "news"
        try:
            response = _search(query, news_mode=news_mode, days=days_override,
                               domains_override=domains_override, topic=topic)
            if response.get("answer"):
                results.append(f"Q: {query}\nA: {response['answer']}")
            for r in response.get("results", []):
                url = r.get("url", "")
                snippet = r.get("content", "")[:600]
                if snippet:
                    day = _published_day(r)
                    label = f"{url}, published {day}" if day else url
                    results.append(f"Source ({label}): {snippet}")
                if url and url not in sources:
                    sources.append(url)
        except Exception as e:
            print(f"  Search error for '{query}': {e}")
    usage, usage_urls = usage_pages_context(key)
    if usage:
        results.insert(0, usage)
        sources = usage_urls + [u for u in sources if u not in usage_urls]
    candidates, candidate_urls = _candidates_context(key)
    if candidates:
        results.append(candidates)
        sources += [u for u in dict.fromkeys(candidate_urls) if u not in sources]
    return "\n\n".join(results), sources


def research_all(sections: list = None) -> dict:
    """Returns dict of key -> {'context': str, 'sources': list}"""
    provider = _active_provider()
    if provider == "none":
        print("  No search API key found — skipping web research.")
        return {}

    print(f"  Search provider: {provider}")
    keys = [k for k in (sections or list(QUERIES.keys())) if k in QUERIES]

    def _research(args):
        key, stagger = args
        if stagger > 0:
            time.sleep(stagger * 0.5)
        print(f"  Researching: {key}")
        context, sources = research_section(key)
        return key, {"context": context, "sources": sources}

    official, official_urls = "", []
    if _OFFICIAL_SECTIONS & set(keys):
        print("  Fetching official vendor pages...")
        official, official_urls = official_pages_context()

    data = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {
            executor.submit(_research, (key, i)): key
            for i, key in enumerate(keys)
        }
        for future in as_completed(futures):
            key, result = future.result()
            if key in _OFFICIAL_SECTIONS and official:
                result["context"] = f"{official}\n\n## Web search results\n{result['context']}"
                result["sources"] = official_urls + [u for u in result["sources"] if u not in official_urls]
            data[key] = result
    return data


if __name__ == "__main__":
    results = research_all()
    for k, v in results.items():
        print(f"\n=== {k} ===\n{v['context'][:300]}...")
        print(f"Sources: {v['sources']}")
