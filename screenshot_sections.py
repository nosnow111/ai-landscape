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

# Each entry: (section_id, num, title, subtitle [, sub_id, sub_num, sub_title])
# When sub_id is present, the screenshot targets that element ID directly (not the full section).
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
    # Section 12: split into sub-sections
    ("methodology", "12-1", "Design Methodology — Spec-Driven Design",       "Spec-Driven Design for AI Systems",                   "methodology-spec"),
    ("methodology", "12-2", "Design Methodology — Research-First",           "Research-First vs Iterative Generation",              "methodology-research"),
    ("methodology", "12-3", "Design Methodology — What We'd Do Differently", "Retrospective lessons and trade-offs",                "methodology-different"),
    ("methodology", "12-4", "Design Methodology — Design Principles",        "Design Principles Summary",                           "methodology-principles"),
    # Section 13: split into sub-sections
    ("claudemd",    "13-1", "CLAUDE.md — Overview &amp; Section Skeleton",   "Project context file intro and structure",             "claudemd-overview"),
    ("claudemd",    "13-2", "CLAUDE.md — Best Practices",                    "Output rules, process, and anti-patterns",            "claudemd-practices"),
    # Section 14: single screenshot
    ("roadmap",     "14", "Production Readiness Roadmap",                   "Known gaps between current state and a fully production-grade system (reviewed by DeepSeek V3)"),
    # Section 15: split into sub-sections
    ("key-rotation","15-1", "API Key Rotation — Strategy Overview",          "Three-tier comparison: OpenAI / Anthropic / manual",  "key-rotation-tiers"),
    ("key-rotation","15-2", "API Key Rotation — OpenAI Automated Flow",      "Fully automated 3-step cycle via Admin API",          "key-rotation-openai"),
    ("key-rotation","15-3", "API Key Rotation — Anthropic Semi-Automated",   "Semi-automated flow with manual key creation",        "key-rotation-anthropic"),
    ("key-rotation","15-4", "API Key Rotation — Safety Notes &amp; Commands","Abort safety, admin-key separation, command reference","key-rotation-safety"),
]


def screenshot_element(page, element_id, out_path):
    """Screenshot a specific element by ID (used for sub-sections)."""
    page.evaluate(f"""() => {{
        const main = document.querySelector('main');
        if (main) {{
            main.dataset.__origMaxWidth = main.style.maxWidth;
            main.style.maxWidth = '1200px';
        }}
        const el = document.getElementById('{element_id}');
        el.querySelectorAll('.overflow-x-auto').forEach(el2 => {{
            el2.dataset.__origOverflow = el2.style.overflow;
            el2.dataset.__origMinWidth = el2.style.minWidth;
            el2.style.overflow = 'visible';
            el2.style.minWidth = el2.scrollWidth + 'px';
        }});
    }}""")
    page.wait_for_timeout(200)

    el = page.locator(f"#{element_id}")
    el.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    el.screenshot(path=out_path)

    page.evaluate(f"""() => {{
        const el = document.getElementById('{element_id}');
        el.querySelectorAll('[data-__orig-overflow]').forEach(el2 => {{
            el2.style.overflow = el2.dataset.__origOverflow || '';
            el2.style.minWidth = el2.dataset.__origMinWidth || '';
            delete el2.dataset.__origOverflow;
            delete el2.dataset.__origMinWidth;
        }});
        const main = document.querySelector('main');
        if (main) {{
            main.style.maxWidth = main.dataset.__origMaxWidth || '';
            delete main.dataset.__origMaxWidth;
        }}
    }}""")


def screenshot_section_content(page, section_id, out_path):
    """Screenshot the content area of a section (all children after the first/header div)."""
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


def _img_filename(sec_id, num):
    """Return e.g. section_12-1_methodology-spec.png"""
    slug = num.replace(".", "-")
    return f"section_{slug.zfill(2) if '-' not in slug else slug}_{sec_id}.png"


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--sections", metavar="ID[,ID...]",
                        help="Comma-separated section IDs or sub-IDs to re-screenshot. "
                             "Use base IDs (e.g. methodology) to match all sub-sections, "
                             "or sub-IDs (e.g. methodology-spec) to target specific ones. "
                             "Omit to do all.")
    args = parser.parse_args()
    targets = set(args.sections.split(",")) if args.sections else None

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(HTML_URL, wait_until="networkidle")
        page.wait_for_timeout(1000)

        for entry in SECTIONS:
            sec_id, num, title = entry[0], entry[1], entry[2]
            has_sub = len(entry) == 5
            sub_id = entry[4] if has_sub else None

            if targets:
                # Match by base section ID or by specific sub_id
                match = (sec_id in targets) or (sub_id and sub_id in targets) or (num in targets)
                if not match:
                    continue

            img_file = _img_filename(sub_id or sec_id, num)
            out_path = os.path.join(IMG_DIR, img_file)
            label = sub_id or sec_id
            print(f"  Screenshotting {num}: {title}")

            if has_sub:
                screenshot_element(page, sub_id, out_path)
            else:
                screenshot_section_content(page, sec_id, out_path)

            print(f"    → {out_path}")

        browser.close()
    print("\nDone.")

if __name__ == "__main__":
    main()
