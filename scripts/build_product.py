#!/usr/bin/env python3
"""Build the product-oriented copy of the site at /product/.

The main site positions Scott as a growth design leader. /product/ is the same
site with product-management positioning, for sharing alongside the strategy CV.
It is generated from the built pages as last committed (git HEAD), so uncommitted
drafts never leak into it. Commit the main site first, then run this last:

    python3 scripts/build_work.py
    python3 scripts/build_agent.py
    python3 scripts/build_product.py

What it does:
  - copies index.html and the case studies in PRODUCT_SLUGS into product/, with
    their own work grid (product/work.json) and next-project links
  - swaps the positioning copy listed below (every swap must match, or the build
    fails, so a copy edit on the main site can't silently leave this one stale)
  - keeps every internal link inside /product/ and points assets at the root
  - drops the agent view, Content link and Person schema, which all describe the
    design positioning, and gives the Ask AI links a prompt that points at /product/
  - marks the pages noindex; nothing on the main site links here

Never edit files in product/ by hand. Edit the swaps here and rebuild.
"""
import csv
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "product"
BASE = "/product"
CV_SOURCE = ROOT / "applications" / "byu-strat-392" / "Scott_Christensen_CV_Strategy.pdf"
CV_NAME = "Scott_Christensen_CV.pdf"

TITLE = "Product and Growth Leader"
FOOTER = (
    "I’m Scott, a growth design leader and founder based in SLC.",
    "I’m Scott, a product and growth leader and founder based in SLC.",
)

OLD_DESC = ("Salt Lake City-based growth design leader with 15 years of experience, specializing in "
            "early-stage growth and team leadership. Let&#x27;s solve impactful product problems together!")
NEW_DESC = ("Salt Lake City-based product and growth leader with 15 years of experience, "
            "from management consulting to startup founder.")

HOME_SWAPS = [
    ("Scott Christensen · Growth Design Leader", f"Scott Christensen · {TITLE}"),
    (OLD_DESC, NEW_DESC),
    ("<em>Growth Design Leader</em>", f"<em>{TITLE}</em>"),
    # Overview
    ("Before that, I was lead growth designer at", "Before that, I led product and design for growth at"),
    ("</span> head of product design at", "</span> was head of product design at"),
    ("</span> and design leader at", "</span> and led growth initiatives at"),
    # About
    ("a growth design leader with 15 years experience connecting design craft to strategy and growth.",
     "a product and growth leader with 15 years of experience, working where product management, "
     "design, and strategy meet."),
    ("Most recently, I led growth design at", "Most recently, I led product and design for growth at"),
    ("Before H1, I was founding designer at", "Before H1, I was product manager at"),
    ("a Slack community for growth designers that has grown to 2,000+ members.",
     "a Slack community for growth designers that has grown to 2,000+ members, and I co-teach its "
     "Growth Design School."),
    ('<p>I began my career at <a href="https://www.pwc.com/us/en/services/consulting/business-transformation/customer-transformation/experience-center.html" target="_blank" class="text-style-link">PwC</a> building zero-to-one products, then led',
     '<p>I began my career as a management consultant at PwC&#x27;s Strategy&amp;, built zero-to-one products at <a href="https://www.pwc.com/us/en/services/consulting/business-transformation/customer-transformation/experience-center.html" target="_blank" class="text-style-link">PwC&#x27;s Experience Center</a>, then led'),
    # Experience
    ('<h3 class="text-weight-regular">Design Lead, Growth</h3>',
     '<h3 class="text-weight-regular">Product and Design Lead, Growth</h3>'),
    ('<h3 class="text-weight-regular">Founding Designer</h3>',
     '<h3 class="text-weight-regular">Product Manager</h3>'),
    ("<h3>Egencia, an Expedia Co.</h3>", "<h3>Expedia</h3>"),
    ('<h3 class="text-weight-regular">Lead Designer / Design Manager</h3>',
     '<h3 class="text-weight-regular">Product Design Lead and Manager, Growth</h3>'),
    ('<h3 class="text-weight-regular">Product Designer / Sr. Designer</h3>',
     '<h3 class="text-weight-regular">Product Designer, Zero-to-One Products</h3>'),
    FOOTER,
]

# Skills list, replaced in one pass because old and new names overlap.
SKILLS = {
    "Design leadership": "Product strategy",
    "Growth design": "Growth strategy",
    "Product strategy": "Experimentation",
    "Product operations": "Team leadership",
    "Systems thinking": "Systems thinking",
}

# Case studies on /product/, in grid order. These need not match the main site's grid.
PRODUCT_SLUGS = ["sendsight", "mercury-focused-funding", "mercury-viral-upsell", "h1-browser-extension"]

CASE_SWAPS = {
    "sendsight": [("Design, front end,", "Product, design, front end,")],
    "mercury-focused-funding": [
        ("Lead Growth Designer,", "Product and Design Lead,"),
        ("the kind of friction growth designers usually avoid", "the kind of friction growth teams usually avoid"),
    ],
    "mercury-viral-upsell": [("Lead Growth Designer,", "Product and Design Lead,")],
    "h1-browser-extension": [
        ("I led the design for H1's exploratory browser extension",
         "I led product and design for H1's exploratory browser extension"),
        ("Head of Product Design<br/>PM (interim)", "PM (interim) and<br/>Head of Product Design"),
    ],
    # Not on /product/ now. Kept so it can be swapped back in: the PM on this team was
    # Mystery's co-founder; Scott was acting PM on the project.
    "mystery-onboarding": [
        ("Lead Product Designer", "Acting PM and Design Lead"),
        ("1 x PM<br/>2 x engineers", "1 x Co-founder<br/>2 x engineers"),
    ],
}

NOINDEX = '<meta name="robots" content="noindex, nofollow">'
AGENT_VIEW_RE = re.compile(r"\s*<!-- agent-view -->.*?<!-- /agent-view -->", re.S)
SCHEMA_RE = re.compile(r'\s*<script type="application/ld\+json" id="person-schema">.*?</script>', re.S)
CONTENT_LINK_RE = re.compile(
    r'\s*<a\b[^>]*\bhref="(?:\.\./\.\./)?content\.html"[^>]*>.*?</a>', re.S)
NEXT_LINK_RE = re.compile(
    r'(<a class="text-style-link is-next-project-link w-inline-block" href=")[^"]*'
    r'(">\s*<h3 class="heading-xlarge"[^>]*>)[^<]*(</h3>)')
ASSET_DIRS = "css|js|images|documents"
SITE = "https://scottchristensen.design"


def ask_ai_prompt(slugs) -> str:
    """Prompt the Ask AI links prefill on /product/. Keep it within what these pages say."""
    lines = [
        "Tell me about Scott Christensen, the product and growth leader and cofounder of SendSight, "
        "based in Salt Lake City. He studied business strategy at BYU and started his career in "
        "management consulting at PwC's Strategy&. (Not the painter or any other Scott Christensen.)",
        "",
        "Please read these first:",
        f"- Portfolio: {SITE}{BASE}/",
    ]
    lines += [f"- Case study: {SITE}{BASE}/work/{slug}/" for slug in slugs]
    lines += [
        "- LinkedIn: https://www.linkedin.com/in/scottcharleschristensen/",
        "- His company, SendSight: https://sendsight.ai",
        "",
        "Then give me a short overview: who he is, his career (Mercury, H1, Mystery, Expedia, PwC), "
        "his strongest case studies and their results, and what he's working on now.",
        "",
        "Stick to what those sources say. If you can't open them, tell me rather than guessing.",
    ]
    return "\n".join(lines)


def read_committed(path: str) -> str:
    """A file as of git HEAD, so the build ignores uncommitted drafts."""
    try:
        return subprocess.run(["git", "show", f"HEAD:{path}"], cwd=ROOT, check=True,
                              capture_output=True).stdout.decode("utf-8")
    except subprocess.CalledProcessError as e:
        sys.exit(f"build_product: {path} is not committed:\n  {e.stderr.decode().strip()}")


def grid_entries(slugs):
    rows = {r["Slug"]: r for r in csv.DictReader(io.StringIO(read_committed("data/work.csv")))}
    missing = [s for s in slugs if s not in rows]
    if missing:
        sys.exit(f"build_product: {missing} not in data/work.csv")
    return [{"slug": s, "title": rows[s]["Grid title"], "subtitle": rows[s]["Grid description"],
             "image": rows[s]["Grid Image"]} for s in slugs]


def swap(html: str, pairs, page: str) -> str:
    for old, new in pairs:
        if old not in html:
            sys.exit(f"build_product: expected text not found in {page}:\n  {old[:100]}")
        html = html.replace(old, new)
    return html


def strip(html: str, pattern: re.Pattern, page: str, what: str) -> str:
    html, n = pattern.subn("", html)
    if n == 0:
        sys.exit(f"build_product: could not find {what} in {page}")
    return html


def common(html: str, page: str) -> str:
    html = strip(html, AGENT_VIEW_RE, page, "the agent-view block")
    html = strip(html, CONTENT_LINK_RE, page, "the Content nav link")
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n  ' + NOINDEX, 1)
    return html


def fix_paths(html: str) -> str:
    """Point assets at the site root and keep page links inside /product/."""
    cv = rf'(href)="(?:\.\./\.\./)?documents/Scott_Christensen_CV\.pdf"'
    html = re.sub(cv, rf'\1="{BASE}/{CV_NAME}"', html)
    html = re.sub(rf'(href|src)="(?:\.\./\.\./)?((?:{ASSET_DIRS})/)', r'\1="/\2', html)
    html = re.sub(r'(srcset=")([^"]+)"',
                  lambda m: m.group(1) + re.sub(r"(^|,\s*)images/", r"\1/images/", m.group(2)) + '"', html)
    html = re.sub(r'href="(?:\.\./\.\./)?index\.html(#[^"]*)?"',
                  lambda m: f'href="{BASE}/{m.group(1) or ""}"', html)
    html = re.sub(r'href="/work/([a-z0-9-]+)/"', rf'href="{BASE}/work/\1/"', html)
    return html


def build_home(slugs) -> str:
    page = "index.html"
    html = read_committed(page)
    html = common(html, page)
    html = strip(html, SCHEMA_RE, page, "the Person schema")
    html = swap(html, HOME_SWAPS, page)
    prompt = json.dumps(ask_ai_prompt(slugs)).replace("</", "<\\/")
    html = swap(html, [('<script src="js/ask-ai.js" defer></script>',
                        f'<script>window.ASK_AI_PROMPT = {prompt};</script>'
                        '<script src="js/ask-ai.js" defer></script>')], page)

    def skill(m):
        return m.group(1) + SKILLS[m.group(2)] + m.group(3)

    names = "|".join(re.escape(k) for k in SKILLS)
    html, n = re.subn(rf'(class="heading-xlarge">)({names})(</h3>)', skill, html)
    if n != len(SKILLS):
        sys.exit(f"build_product: expected {len(SKILLS)} skills on the homepage, found {n}")

    # js/work.js reads these to load this site's grid and link it inside /product/.
    html = swap(html, [('<script src="js/work.js"></script>',
                        f'<script>window.SITE_BASE = "{BASE}"; window.WORK_DATA_URL = "{BASE}/work.json";</script>\n'
                        '<script src="js/work.js"></script>')], page)
    return fix_paths(html)


def build_case(slug: str, nxt: dict) -> str:
    page = f"work/{slug}/index.html"
    html = read_committed(page)
    html = common(html, page)
    html = swap(html, CASE_SWAPS[slug] + [FOOTER], page)
    # Next-project link follows the /product/ grid order, wrapping back to the start.
    html, n = NEXT_LINK_RE.subn(lambda m: f'{m.group(1)}{BASE}/work/{nxt["slug"]}/{m.group(2)}'
                                          f'{nxt["title"]}{m.group(3)}', html)
    if n != 1:
        sys.exit(f"build_product: expected one next-project link in {page}, found {n}")
    return fix_paths(html)


def main():
    slugs = PRODUCT_SLUGS
    entries = grid_entries(slugs)
    missing = [s for s in slugs if s not in CASE_SWAPS]
    if missing:
        sys.exit(f"build_product: no CASE_SWAPS entry for {missing}; add one (it can be empty)")

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    (OUT / "index.html").write_text(build_home(slugs), encoding="utf-8")
    (OUT / "work.json").write_text(json.dumps({"featured": [], "grid": entries}, indent=2), encoding="utf-8")
    print("  wrote product/index.html and product/work.json")
    for i, slug in enumerate(slugs):
        d = OUT / "work" / slug
        d.mkdir(parents=True)
        (d / "index.html").write_text(build_case(slug, entries[(i + 1) % len(entries)]), encoding="utf-8")
        print(f"  wrote product/work/{slug}/index.html")

    if CV_SOURCE.exists():
        shutil.copyfile(CV_SOURCE, OUT / CV_NAME)
        print(f"  copied the strategy CV to product/{CV_NAME}")
    else:
        print(f"  WARNING: {CV_SOURCE.relative_to(ROOT)} not found; the CV link in /product/ will 404")


if __name__ == "__main__":
    main()
