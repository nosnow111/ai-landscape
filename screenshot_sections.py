"""
Screenshot each section's content area from technical.html,
then build technical_medium.html with text headers + images.
"""
import os, json, re
from playwright.sync_api import sync_playwright

DOCS_DIR  = os.path.join(os.path.dirname(__file__), "docs")
STAFF_DIR = os.path.expanduser("~/GITHUB_medium/ai_dashboard_medium_drafts")
IMG_DIR   = os.path.join(STAFF_DIR, "medium_images")
os.makedirs(IMG_DIR, exist_ok=True)

HTML_URL = "http://localhost:8742/technical.html"

SECTIONS = [
    ("overview",    "1",  "System Overview",                                "What this system is and what problem it solves"),
    ("pipeline",    "2",  "Pipeline Architecture — 4-Stage Orchestration",  "Checkpoint-based resumability, parallelism, partial runs"),
    ("agents",      "3",  "Agent Architecture",                             "Six specialized agents with distinct roles"),
    ("spec",        "4",  "Spec-Driven Content Generation",                 "Section prompt specs as typed contracts"),
    ("rag",         "5",  "Web-Search Grounding",                           "Retrieval-augmented prompting — web search + context injection before every generation run"),
    ("crossval",    "6",  "Dual-Model Cross-Validation",                    "Opus primary + GPT-4o critic with consensus scoring"),
    ("fallback",    "7",  "Fallback Chain Architecture",                    "Two independent degradation chains"),
    ("parallel",    "8",  "Parallel Execution &amp; Coordination",          "Nested concurrency — 2–3× faster than sequential (rate-limit-bound in practice)"),
    ("reliability", "9",  "Reliability Patterns",                           "Defense-in-depth: pipeline never hard-fails"),
    ("schedule",    "10", "Refresh Schedule &amp; Cost Model",              "Split-cadence strategy: daily news, monthly ranked"),
    ("deployment",  "11", "Deployment Architecture",                        "Static hosting with automated publishing and email failure alerting"),
    ("methodology", "12", "Design Methodology &amp; Lessons Learned",       "Spec-driven design, test via pipeline, ship daily"),
    ("claudemd",    "13", "CLAUDE.md — Project Context File",               "The project-level instruction file Claude Code reads"),
    ("roadmap",     "14", "Production Readiness Roadmap",                   "Known gaps between current state and a fully production-grade system (reviewed by DeepSeek V3)"),
]

def screenshot_section_content(page, section_id, out_path):
    """Screenshot the content area of a section (all children after the first/header div)."""
    # Temporarily widen the main container + un-clip overflow-x-auto so full flow is visible
    page.evaluate(f"""() => {{
        const main = document.querySelector('main');
        if (main) {{
            main.dataset.__origMaxWidth = main.style.maxWidth;
            main.style.maxWidth = '1200px';
        }}
        const sec = document.getElementById('{section_id}');
        sec.querySelectorAll('.overflow-x-auto').forEach(el => {{
            el.dataset.__origOverflow = el.style.overflow;
            el.dataset.__origMinWidth = el.style.minWidth;
            el.style.overflow = 'visible';
            el.style.minWidth = el.scrollWidth + 'px';
        }});
    }}""")

    # Wrap content children in a temporary wrapper, screenshot it, then unwrap
    page.evaluate(f"""() => {{
        const sec = document.getElementById('{section_id}');
        const children = Array.from(sec.children);
        // first child is always the header row — wrap the rest
        const content = children.slice(1);
        if (content.length === 0) return;
        const wrap = document.createElement('div');
        wrap.id = '__screenshot_wrap__';
        wrap.style.background = '#f8fafc';
        wrap.style.padding = '0';
        sec.appendChild(wrap);
        content.forEach(c => wrap.appendChild(c));
    }}""")
    page.wait_for_timeout(200)

    wrap = page.locator("#__screenshot_wrap__")
    wrap.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    wrap.screenshot(path=out_path)

    # Restore original structure and overflow
    page.evaluate(f"""() => {{
        const wrap = document.getElementById('__screenshot_wrap__');
        if (!wrap) return;
        const sec = document.getElementById('{section_id}');
        Array.from(wrap.children).forEach(c => sec.appendChild(c));
        wrap.remove();
        sec.querySelectorAll('.overflow-x-auto, [data-__orig-overflow]').forEach(el => {{
            el.style.overflow = el.dataset.__origOverflow || '';
            el.style.minWidth = el.dataset.__origMinWidth || '';
            delete el.dataset.__origOverflow;
            delete el.dataset.__origMinWidth;
        }});
        const main = document.querySelector('main');
        if (main) {{
            main.style.maxWidth = main.dataset.__origMaxWidth || '';
            delete main.dataset.__origMaxWidth;
        }}
    }}""");

def build_medium_html(screenshots):
    header_bg = "background: linear-gradient(135deg, #1e3a8a 0%, #1d4ed8 60%, #2563eb 100%)"
    rows = []
    for (sec_id, num, title, subtitle), img_file in zip(SECTIONS, screenshots):
        rows.append(f"""
  <!-- ── Section {num}: {title} ── -->
  <div class="section-block">
    <div class="section-header">
      <span class="sec-num">{num}</span>
      <div>
        <h2 class="sec-title">{title}</h2>
        <p class="sec-sub">{subtitle}</p>
      </div>
    </div>
    <div class="section-img">
      <img src="medium_images/{img_file}" alt="{title}" />
    </div>
  </div>""")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI Landscape Dashboard · Technical Architecture (Medium)</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: 'Segoe UI', system-ui, sans-serif; background: #f8fafc; color: #1e293b; }}
    header {{
      {header_bg};
      color: white; padding: 48px 40px; text-align: center;
    }}
    header h1 {{ font-size: 2.2rem; font-weight: 800; letter-spacing: -0.5px; }}
    header p  {{ margin-top: 8px; color: #bfdbfe; font-size: 1.05rem; }}
    .badge {{ display:inline-block; background:#6366f1; color:white;
              font-size:0.75rem; font-weight:700; padding:3px 10px;
              border-radius:999px; margin-bottom:16px; letter-spacing:.05em; text-transform:uppercase; }}
    main {{ max-width: 900px; margin: 0 auto; padding: 40px 24px; }}
    .intro {{ background: white; border-radius: 12px; padding: 28px 32px;
              border: 1px solid #e2e8f0; margin-bottom: 40px;
              box-shadow: 0 1px 4px rgba(0,0,0,.06); }}
    .intro h2 {{ font-size: 1.25rem; font-weight: 700; color: #1e3a8a; margin-bottom: 10px; }}
    .intro p  {{ color: #475569; line-height: 1.7; margin-bottom: 10px; }}
    .intro a  {{ color: #4f46e5; text-decoration: underline; }}
    .section-block {{ margin-bottom: 48px; }}
    .section-header {{
      display: flex; align-items: flex-start; gap: 14px;
      padding: 16px 20px; background: white;
      border: 1px solid #e2e8f0; border-bottom: none;
      border-radius: 12px 12px 0 0;
      border-left: 4px solid #4f46e5;
    }}
    .sec-num {{
      background: #eef2ff; color: #4f46e5;
      font-size: 0.85rem; font-weight: 800;
      border-radius: 999px; min-width: 28px; height: 28px;
      display: flex; align-items: center; justify-content: center;
      flex-shrink: 0;
    }}
    .sec-title {{ font-size: 1.1rem; font-weight: 700; color: #1e3a8a; }}
    .sec-sub   {{ font-size: 0.82rem; color: #64748b; margin-top: 2px; }}
    .section-img {{
      border: 1px solid #e2e8f0; border-radius: 0 0 12px 12px;
      overflow: hidden; background: white;
    }}
    .section-img img {{ width: 100%; display: block; }}
    footer {{ text-align: center; padding: 32px; color: #94a3b8; font-size: 0.8rem; border-top: 1px solid #e2e8f0; margin-top: 20px; }}
    footer a {{ color: #6366f1; }}
  </style>
</head>
<body>

<header>
  <span class="badge">Technical Reference</span>
  <h1>AI Landscape Dashboard</h1>
  <p>How an automated multi-agent pipeline keeps 22 AI ecosystem sections current — zero ops overhead</p>
</header>

<main>
  <div class="intro">
    <h2>What this document covers</h2>
    <p>This is the technical architecture behind the <a href="https://nosnow111.github.io/ai-landscape/" target="_blank">AI Landscape Dashboard</a> — a static website that auto-generates structured AI ecosystem intelligence using a multi-agent pipeline.</p>
    <p>The system uses Claude Opus 4.8 as primary agent and GPT-4o as cross-validator. Web research (Firecrawl → Tavily → Serper) runs before every generation call to ground content in live data. GitHub Actions runs the pipeline on a monthly + daily schedule and commits the result to GitHub Pages.</p>
    <p>The 13 sections below walk through the architecture from problem statement through deployment, covering agent design, RAG grounding, cross-validation, fallback chains, parallel execution, reliability patterns, and cost model.</p>
  </div>

{''.join(rows)}
</main>

<footer>
  <p>AI Landscape Dashboard · <a href="https://nosnow111.github.io/ai-landscape/">Live site</a> · <a href="https://nosnow111.github.io/ai-landscape/technical.html">Full interactive version</a></p>
</footer>

</body>
</html>
"""

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--sections", metavar="ID[,ID...]",
                        help="Comma-separated section IDs to re-screenshot (e.g. rag,crossval,roadmap). Omit to do all.")
    args = parser.parse_args()
    targets = set(args.sections.split(",")) if args.sections else None

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(HTML_URL, wait_until="networkidle")
        page.wait_for_timeout(1000)

        for (sec_id, num, title, subtitle) in SECTIONS:
            if targets and sec_id not in targets:
                continue
            img_file = f"section_{num.zfill(2)}_{sec_id}.png"
            out_path = os.path.join(IMG_DIR, img_file)
            print(f"  Screenshotting section {num}: {title}")
            screenshot_section_content(page, sec_id, out_path)
            print(f"    → {out_path}")

        browser.close()
    print("\nDone.")

if __name__ == "__main__":
    main()
