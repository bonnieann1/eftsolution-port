#!/usr/bin/env python3
"""
eftsolution.com static builder
------------------------------
Assembles the site from one shared shell plus one content fragment per page.

    python3 build.py

Why this exists: the Manus build kept every page's markup inside its own React
component, so the nav and footer existed in as many copies as there were pages and
drifted apart. Here the nav lives in _header.html only. Change it once, rerun,
redeploy. This mirrors ~/Claude Code/bonnieann-port, deliberately.

Outputs to dist/, which is what Netlify publishes. Also writes preview/ (the same
pages with links rewritten so they work when opened from Finder), sitemap.xml,
robots.txt, _redirects and _headers.

Nothing here needs Node or npm. The stylesheet is pre-compiled — see README.md.
"""

import base64
import datetime
import hashlib
import html
import json
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).parent
DIST = ROOT / "dist"
SITE = "https://eftsolution.com"

# Swap this for the real container once it exists. check_links.py fails while the
# placeholder is still here, so the site cannot go live with a dead tag.
GTM_ID = "GTM-KRX6Z5DB"

# ---------------------------------------------------------------- page registry
# path -> (source fragment, <title>, meta description, noindex)
PAGES = {
    "/": (
        "index.html",
        "EFT solution | Release what’s holding you back",
        "EFT solution helps high-achieving people release emotional blocks and reclaim "
        "calm, clarity, and momentum through integrative energy healing and coaching.",
        False,
    ),
    "/about/": (
        "about.html",
        "About Bonnie Collins | EFT solution",
        "Meet Bonnie Collins, an EFT and energy-healing practitioner with more than 20 "
        "years of experience supporting meaningful change.",
        False,
    ),
    "/services/": (
        "services.html",
        "Services and packages | EFT solution",
        "Explore EFT solution packages for focused clarity, deeper support, and "
        "comprehensive transformation.",
        False,
    ),
    "/clients/": (
        "clients.html",
        "Client stories | EFT solution",
        "Read personal client experiences and transformation stories from EFT solution.",
        False,
    ),
    "/blog/": (
        "blog.html",
        "The Journal | EFT solution",
        "Reflections on emotional freedom, the nervous system, energy work, and "
        "practices for more room to breathe.",
        False,
    ),
    "/consultation/": (
        "consultation.html",
        "Book a consultation | EFT solution",
        "Bring your questions to a complimentary conversation with Bonnie Collins.",
        False,
    ),
    "/terms-and-privacy/": (
        "terms-and-privacy.html",
        "Terms and privacy | EFT solution",
        "Terms of use and privacy information for EFT solution.",
        False,
    ),
    "/medical-practice-disclaimer/": (
        "medical-practice-disclaimer.html",
        "Medical and practice disclaimer | EFT solution",
        "Important information about complementary practice, medical care, and "
        "individual responsibility.",
        False,
    ),
    "/refund-policy/": (
        "refund-policy.html",
        "Refund policy | EFT solution",
        "Clear information about cancellations, package purchases, and free digital "
        "resources from EFT solution.",
        False,
    ),
    "/thank-you/": (
        "thank-you.html",
        "Thank you | EFT solution",
        "Thank you for connecting with EFT solution.",
        True,
    ),
    "/404/": (
        "404.html",
        "Page not found | EFT solution",
        "The page you are looking for can’t be found.",
        True,
    ),
}

# ------------------------------------------------------------------ blog posts
# Posts are ordinary pages that live one level down at /blog/<slug>/ and carry
# BlogPosting schema and og:type=article instead of the site defaults.
#
# To add a post: write pages/blog-<slug>.html, add a row here, add a card to
# pages/blog.html. Newest first, so this file reads in the same order as the index.
#
# path -> (source fragment, <title>, meta description, ISO date, (card png, card alt))
# ---------------------------------------------------------------- the journal
# One post a week. Anything dated in the future is not built at all — no page,
# no entry in the journal index, no line in the sitemap — until a build runs
# on or after its date. netlify.toml has a daily scheduled build so that
# happens without anyone touching it. See SNAGS S-28.
#
# Backfilled June–July, then weekly from September. Posts 14 to 23 weekly on
# Wednesdays from 9 December 2026 (Bonnie, 6 Dec 2026). Change a date here and the
# post moves; that is the only place a publication date lives.
SCHEDULE = {
    "01": "2026-06-01",
    "02": "2026-06-08",
    "03": "2026-06-15",
    "04": "2026-06-22",
    "05": "2026-06-29",
    "06": "2026-07-06",
    "07": "2026-09-07",
    "08": "2026-09-14",
    "09": "2026-09-21",
    "10": "2026-09-28",
    "11": "2026-10-05",
    "12": "2026-10-12",
    "13": "2026-10-26",
    "14": "2026-12-09",
    "15": "2026-12-16",
    "16": "2026-12-23",
    "17": "2026-12-30",
    "18": "2027-01-06",
    "19": "2027-01-13",
    "20": "2027-01-20",
    "21": "2027-01-27",
    "22": "2027-02-03",
    "23": "2027-02-10",
}


def load_generated_posts() -> dict:
    """posts-src/_registry.txt, written by convert_posts.py."""
    reg = ROOT / "posts-src" / "_registry.txt"
    if not reg.exists():
        return {}
    out = {}
    for line in reg.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        num, slug, title, desc, cover = line.split("|", 4)
        if num not in SCHEDULE:
            print(f"    WARNING: post {num} ({slug}) has no date in SCHEDULE — skipped")
            continue
        out[f"/blog/{slug}/"] = (
            f"blog-{slug}.html", title, desc, SCHEDULE[num], (cover, title),
        )
    return out


POSTS = {
    "/blog/why-smart-people-stay-stuck-even-when-they-know-what-to-do/": (
        "blog-why-smart-people-stay-stuck-even-when-they-know-what-to-do.html",
        "Why Smart People Stay Stuck, Even When They Know Exactly What to Do",
        "Understanding a pattern and being free of it are two different events. Where "
        "persistent patterns live, and what can begin to move them.",
        "2026-07-01",
        (
            "journal-why-smart-people-stuck-cover.jpg",
            "A figure beside a translucent map with an open doorway beyond it.",
        ),
    ),
}

POSTS.update(load_generated_posts())

# ------------------------------------------------- search titles and descriptions
# What search results and shared links show for a post, where that differs from
# the heading on the page. slug -> (title, meta description). Approved by Bonnie,
# 1 January 2027. The page heading, the journal list and the schema headline keep
# the post's own title. A post with no row here uses its own title and its
# opening paragraph. Aim for 60 characters or fewer, and 120 to 155.
SEARCH_META = {
    "why-smart-people-stay-stuck-even-when-they-know-what-to-do": (
        "Why Smart People Stay Stuck When They Know What to Do",
        "Understanding a pattern and being free of it are two different events. Where persistent patterns live, and what can begin to move them.",
    ),
    "why-anxiety-returns-after-therapy": (
        "Why Anxiety Can Return After Therapy",
        "You did the work in therapy and the anxiety came back. That is not failure. One way to understand why a pattern can return even when you can explain it.",
    ),
    "cortisol-connection-distance-healing": (
        "Cortisol, EFT and Distance Healing: A Look at the Research",
        "A 2012 trial measured cortisol after one hour of in-person EFT. Here is what it found, what is still being explored, and what a remote session involves.",
    ),
    "seekers-dilemma-successful-professionals": (
        "Why Successful Professionals Still Feel Empty",
        "You built the career and the reputation, and something still feels missing. Why accomplished people wait the longest, and what a session asks of you.",
    ),
    "beyond-talk-therapy-somatic-trauma": (
        "When Insight Isn't Enough: Understanding How Trauma Stays",
        "Some patterns stay even after you understand them. A clear definition of trauma, how the body can keep responding, and when to turn to crisis support.",
    ),
    "revenue-ceiling-business-blocks": (
        "The Revenue Ceiling: 5 Business Blocks Beyond Strategy",
        "You rebuilt the funnel, refined the message and met the same ceiling again. Here are the five blocks I see most often in capable entrepreneurs.",
    ),
    "what-happens-in-a-session": (
        "What Happens in a 90-Minute Energy Healing Session",
        "We talk first. Then we tap on one specific thing, follow what surfaces, and leave time to settle. Here is a 90-minute session from start to finish.",
    ),
    "quantum-entanglement-distance-healing": (
        "Quantum Entanglement and Distance Healing: An Honest Look",
        "Quantum entanglement is real. Its link to healing is an open question. See what is established, what is contested, and what I bring to a remote session.",
    ),
    "migraines-ibs-chronic-pain": (
        "Migraines, IBS and Chronic Pain: The Stress Connection",
        "You've had the scans and seen the specialists. Learn how stress and the nervous system can shape chronic symptoms, and three patterns worth noticing.",
    ),
    "why-eft-results-vary": (
        "Why EFT Results Vary, and Why the Practitioner Matters",
        "You tried tapping and it only partly worked. Learn what self-practice does well, where it has limits, and what to ask before you choose a practitioner.",
    ),
    "nlp-eft-energy-healing-difference": (
        "EFT, NLP and Energy Healing: What's the Difference?",
        "EFT works with the body's stress response. NLP works with language and inner pictures. Energy healing works with the field. Here is why I use all three.",
    ),
    "relationship-healing-without-couples-therapy": (
        "When Your Partner Won't Go to Couples Therapy: Your Side",
        "Your partner doesn't have to be in the room for you to begin. See which relationship patterns you can work on alone, even after a relationship has ended.",
    ),
    "how-to-choose-an-energy-healer": (
        "How to Choose an Energy Healer: 7 Things That Matter",
        "Look for someone who is specific, honest about limits, and clear about when to refer you elsewhere. Seven things to check before you book with anyone.",
    ),
    "insomnia-and-the-nervous-system": (
        "Insomnia and the Nervous System: Why Trying Harder Fails",
        "It's two in the morning and you've done everything on the list. Why effort can keep you awake, where cortisol comes in, and when to see a doctor first.",
    ),
    "fear-of-being-found-out": (
        "Imposter Syndrome: The Fear of Being Found Out",
        "People trust your judgment, and you still wait to be exposed. Why proof never settles this fear, what it costs you, and how I work with it in a session.",
    ),
    "when-nothing-feels-like-enough": (
        "When Nothing You Achieve Feels Like Enough",
        "You reach the goal and the finish line moves. Find out where your sense of \"enough\" was first decided, and why the next achievement won't settle it.",
    ),
    "why-capable-people-wait-to-ask-for-help": (
        "Why Capable People Wait So Long to Ask for Help",
        "You're the one everyone else calls. Here is why asking for help feels so unfamiliar, what waiting costs, and what a first conversation looks like.",
    ),
    "who-you-are-when-the-work-stops": (
        "Who Are You When the Work Stops? Identity After Retirement",
        "Retirement can feel like loss, even when you chose it. See what tends to surface when the pace slows, and how to meet yourself without the job title.",
    ),
}
_unknown = [s for s in SEARCH_META if f"/blog/{s}/" not in POSTS]
if _unknown:
    sys.exit(f"SEARCH_META names posts that do not exist: {', '.join(_unknown)}")

# Posts edited since they were published. slug -> date of the last real edit. It
# feeds dateModified and the sitemap's lastmod. Add a row only when the post itself
# changes; search engines stop trusting a date that moves on its own.
UPDATED = {
    "why-anxiety-returns-after-therapy": "2027-01-01",
    "cortisol-connection-distance-healing": "2027-01-01",
    "beyond-talk-therapy-somatic-trauma": "2027-01-01",
    "revenue-ceiling-business-blocks": "2027-01-01",
    "migraines-ibs-chronic-pain": "2027-01-01",
}

# The site-wide card, used by every page that has no card of its own
DEFAULT_CARD = ("share-card.jpg", "EFT solution — release what’s holding you back.")

# Pages built but deliberately kept out of sitemap.xml
SITEMAP_EXCLUDE = {"/404/", "/thank-you/"}

# ---------------------------------------------------------------- 301 redirects
# Ported from the Manus build's client/public/redirects.json, which was itself
# derived from a 76-row legacy inventory that did NOT survive the export. Both the
# bare and trailing-slash form of each source is emitted — the Manus manifest only
# carried one of the two in several places, which would have left live 404s.
REDIRECTS = {
    "/home": "/",
    "/my-story": "/about/",
    "/clients": "/clients/",
    "/services": "/services/",
    "/packages": "/services/",
    "/contact": "/consultation/",
    "/articles": "/blog/",
    "/blog": "/blog/",
    "/coaching": "/services/",
    "/coaching/clarity": "/services/#clarity",
    "/coaching/abundance1": "/services/#abundance",
    "/coaching/vipsuccess": "/services/#vip",
    "/take-action": "/services/",
    "/benefits": "/services/",
    "/terms": "/terms-and-privacy/",
    "/medical-disclaimer": "/medical-practice-disclaimer/",
    "/refund-policy": "/refund-policy/",
    "/thank-you": "/thank-you/",
    "/typ": "/thank-you/",
    "/welcome": "/thank-you/",
    "/home-alt-bedford": "/",
    # --- added 31 Aug 2026 from GA4 evidence, not guesswork -----------------
    # Every path below drew real traffic on the live Squarespace site between
    # Jan 2024 and Aug 2026 and had NO redirect. See SNAGS S-06.
    "/work-with-me": "/services/",      # 27 views across both forms
    "/privacy-policy": "/terms-and-privacy/",
    "/cart": "/services/",              # Squarespace commerce, dies with it
    "/checkout": "/services/",
    "/search": "/",
}

# ------------------------------------------------------------ wildcard 301s
# Netlify placeholder and splat rules, emitted verbatim after the exact rules.
# These are deliberately NOT forced (no "!"), so a real file always wins first —
# which is what stops /blog/:year/... from swallowing the live journal post at
# /blog/why-smart-people-stay-stuck-even-when-they-know-what-to-do/.
#
# Squarespace dated the blog as /blog/YYYY/M/D/slug and exposed /blog/tag/* and
# /blog/category/* taxonomy pages. Twelve dated posts and three taxonomy pages
# drew traffic. The posts themselves were deliberately dropped from the Journal
# during the Manus build, so the honest destination is the Journal index rather
# than a 404.
WILDCARDS = [
    ("/blog/:year/:month/:day/:slug", "/blog/", 301),
    ("/blog/tag/*", "/blog/", 301),
    ("/blog/category/*", "/blog/", 301),
    ("/commerce/*", "/", 301),
    # Domain canonicalisation (S-15). eftsolution.com with no www is the real
    # address — every canonical tag and the sitemap already say so. Netlify's
    # primary-domain setting normally handles this; the rule is here as well so
    # the redirect survives a drag-and-drop deploy or a missed domain setting.
    ("https://www.eftsolution.com/*", "https://eftsolution.com/:splat", "301!"),
]


def data_uri(path: pathlib.Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def esc(s: str) -> str:
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def out_name(path: str) -> str:
    """Every page is a directory index, so the canonical URL keeps its trailing slash.

    /            -> index.html
    /about/      -> about/index.html
    /blog/slug/  -> blog/slug/index.html
    """
    return "index.html" if path == "/" else path.strip("/") + "/index.html"


def flat_name(path: str) -> str:
    """preview/ cannot use directory indexes — a bare filename inside preview/blog/
    would resolve against the wrong folder. Flattening keeps every preview page in
    one directory and every link live when opened from Finder."""
    return "index.html" if path == "/" else path.strip("/").replace("/", "-") + ".html"


def json_ld(data: dict) -> str:
    """Structured data as real JSON.

    A <script> is not HTML-decoded, so escaping a quotation mark as &quot; puts
    that literal text in front of Google. json.dumps escapes it the JSON way. "<"
    is written as \\u003c so no text can close the script tag early.
    """
    body = json.dumps(data, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    return f'    <script type="application/ld+json">\n{body}\n    </script>'


def slug_of(path: str) -> str:
    return path.strip("/").split("/")[-1]


def modified(path: str, published: str) -> str:
    return max(published, UPDATED.get(slug_of(path), published))


def category_of(src: str) -> str:
    """The eyebrow above a post's title, read from the page itself."""
    frag = (ROOT / "pages" / src).read_text(encoding="utf-8")
    m = re.search(r'<p class="eyebrow mt-16">(.*?)</p>', frag, re.S)
    return text_of(m.group(1)) if m else ""


def breadcrumb_schema(path: str, heading: str) -> str:
    trail = [("Home", "/"), ("The Journal", "/blog/"), (heading, path)]
    return json_ld({
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "@id": f"{SITE}{path}#breadcrumb",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": f"{SITE}{p}"}
            for i, (name, p) in enumerate(trail, 1)
        ],
    })


def blog_schema(live: dict) -> str:
    """The journal index as a Blog, newest first, from whatever is published."""
    rows = sorted(live.items(), key=lambda kv: kv[1][3], reverse=True)
    return json_ld({
        "@context": "https://schema.org",
        "@type": "Blog",
        "@id": f"{SITE}/blog/#blog",
        "name": "The Journal",
        "url": f"{SITE}/blog/",
        "inLanguage": "en",
        "publisher": {"@id": f"{SITE}/#organization"},
        "isPartOf": {"@id": f"{SITE}/#website"},
        "blogPost": [
            {
                "@type": "BlogPosting",
                "@id": f"{SITE}{p}#post",
                "headline": title,
                "url": f"{SITE}{p}",
                "datePublished": pub,
                "author": {"@id": f"{SITE}/#bonnie"},
            }
            for p, (_src, title, _desc, pub, _card) in rows
        ],
    })


def related_posts(path: str, live: dict, count: int = 3) -> str:
    """Links to other published posts: same category first, then the next ones along.

    Reading on from each post in turn, rather than always offering the newest,
    gives every post links from other posts.
    """
    order = sorted(live, key=lambda p: (live[p][3], p))
    at = order.index(path)
    others = order[at + 1:] + order[:at]
    mine = category_of(live[path][0])
    others.sort(key=lambda p: category_of(live[p][0]) != mine)  # stable
    # two from the same category, the rest from elsewhere, so no group is an island
    same = [p for p in others if category_of(live[p][0]) == mine][:count - 1]
    picks = same + [p for p in others if category_of(live[p][0]) != mine]

    def link_text(p: str) -> str:
        """The short search title where there is one; long titles wrap badly on a phone."""
        return SEARCH_META.get(slug_of(p), (live[p][1], ""))[0]

    items = "\n".join(
        f'          <li><a href="{p}" class="editorial-link">{esc(link_text(p))}</a></li>'
        for p in picks[:count]
    )
    return (
        '      <nav aria-label="Related articles" class="mt-12 border-t border-ink/15 pt-8">\n'
        '        <p class="eyebrow">Related articles</p>\n'
        f'        <ul class="mt-4 text-lg leading-9">\n{items}\n        </ul>\n'
        "      </nav>\n"
    )


def post_schema(path: str, headline: str, desc: str, published: str, card: str,
                section: str) -> str:
    url = f"{SITE}{path}"
    return json_ld({
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "@id": f"{url}#post",
        "headline": headline,
        "description": desc,
        "url": url,
        "mainEntityOfPage": url,
        "datePublished": published,
        "dateModified": modified(path, published),
        "articleSection": section,
        "image": f"{SITE}/assets/{card}",
        "inLanguage": "en",
        "author": {"@id": f"{SITE}/#bonnie"},
        "publisher": {"@id": f"{SITE}/#organization"},
        "isPartOf": {"@id": f"{SITE}/#website"},
    })


def text_of(fragment: str) -> str:
    """The words a visitor reads: tags out, entities decoded, whitespace tidied."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", fragment)).split())


# Pages whose questions are published as an FAQPage. The questions are read from
# the page itself, so the page stays the only place the wording lives.
FAQ_PAGES = {"/services/", "/consultation/"}


def faq_schema(path: str, content: str) -> str:
    pairs = re.findall(
        r"<details\b[^>]*>\s*<summary\b[^>]*>\s*<span>(.*?)</span>.*?</summary>"
        r"\s*<p\b[^>]*>(.*?)</p>\s*</details>",
        content, re.S,
    )
    if not pairs or len(pairs) != content.count("<details"):
        raise SystemExit(f"{path}: could not read every question for the FAQPage data")
    return json_ld({
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "@id": f"{SITE}{path}#faq",
        "url": f"{SITE}{path}",
        "isPartOf": {"@id": f"{SITE}/#website"},
        "mainEntity": [
            {
                "@type": "Question",
                "name": text_of(q),
                "acceptedAnswer": {"@type": "Answer", "text": text_of(a)},
            }
            for q, a in pairs
        ],
    })


def offers_schema(path: str, content: str) -> str:
    """The package names, session lines and prices, read from the package cards.

    No price is typed here. Change it on the page and this follows.
    """
    cards = re.findall(
        r'<article id="([a-z]+)".*?<h2\b[^>]*>(.*?)</h2>'
        r"\s*<p\b[^>]*>(\$[\d,]+)</p>\s*<p\b[^>]*>(.*?)</p>",
        content, re.S,
    )
    if not cards or len(cards) != content.count("<article "):
        raise SystemExit(f"{path}: could not read every package card for the offer catalog")
    return json_ld({
        "@context": "https://schema.org",
        "@type": "Service",
        "@id": f"{SITE}/#practice",
        "hasOfferCatalog": {
            "@type": "OfferCatalog",
            "@id": f"{SITE}{path}#packages",
            "name": "Services & packages",
            "itemListElement": [
                {
                    "@type": "Offer",
                    "name": text_of(name),
                    "description": f"{text_of(sessions)}. {price}.",
                    "url": f"{SITE}{path}#{anchor}",
                }
                for anchor, name, price, sessions in cards
            ],
        },
    })


def image_size(path: pathlib.Path) -> tuple[int, int]:
    """Width and height of a PNG or JPEG, from its header.

    Standard library only: Netlify installs nothing, so an image package that
    happens to exist on a laptop would leave these tags out of the live site.
    """
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                break
            marker = data[i + 1]
            if marker == 0xFF:  # padding
                i += 1
                continue
            # SOF0-SOF15 hold the size; C4, C8 and CC share the range but do not
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return (int.from_bytes(data[i + 7:i + 9], "big"),
                        int.from_bytes(data[i + 5:i + 7], "big"))
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    raise SystemExit(f"{path.name}: could not read the image size")


def pretty_date(iso: str) -> str:
    """2026-06-01 -> 1 June 2026."""
    d = datetime.date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B')} {d.year}"


def read_minutes(src: str) -> int:
    """Rough reading time from the built fragment, at 220 words a minute."""
    frag = ROOT / "pages" / src
    if not frag.exists():
        return 0
    words = len(re.sub(r"<[^>]+>", " ", frag.read_text(encoding="utf-8")).split())
    return max(1, round(words / 220))


def render_post_list(live: dict) -> str:
    """The journal index, newest first, built from whatever is published."""
    rows = sorted(live.items(), key=lambda kv: kv[1][3], reverse=True)
    out = []
    for path, (src, title, desc, pub, _card) in rows:
        d = datetime.date.fromisoformat(pub)
        when = f"{d.strftime('%B')} {d.year}"
        out.append(
            '        <article class="group grid gap-6 border-b border-ink/15 py-9 '
            'lg:grid-cols-[0.28fr_1fr_0.8fr] lg:items-start">\n'
            '          <div class="flex items-center gap-2 text-xs uppercase tracking-[0.13em] '
            'text-sage"><svg class="i" width="14" height="14" aria-hidden="true">'
            f'<use href="#i-calendar-days"/></svg>{esc(when)}</div>\n'
            "          <div>\n"
            '            <h3 class="font-display mt-3 max-w-2xl text-3xl leading-[0.95] text-ink '
            'transition-colors group-hover:text-[#b3904c] sm:text-4xl">'
            f'<a href="{path}">{esc(title)}</a></h3>\n'
            "          </div>\n"
            "          <div>\n"
            f'            <p class="text-sm leading-7 text-ink/65">{esc(desc)}</p>\n'
            f'            <a href="{path}" class="editorial-link mt-5 inline-flex items-center '
            'gap-2 text-sm">Read the essay <svg class="i" width="15" height="15" '
            'aria-hidden="true"><use href="#i-arrow-up-right"/></svg></a>\n'
            "          </div>\n"
            "        </article>"
        )
    return "\n".join(out)


# How wide each photo is shown, so the browser can pick the smallest copy that stays
# sharp. Measured in the browser at 390, 768, 1024, 1440 and 1920 wide. A photo with no
# row here is a full-width journal cover. The phone hero is cropped to a tall box, so it
# needs more width than the screen has.
PHOTO_SIZES = {
    "logo.png": "44px",
    "hero-water-ripple.jpg": "(min-width:1280px) 735px, (min-width:1024px) 46vw, (min-width:768px) 92vw, 700px",
    "bonnie-portrait.jpg": "(min-width:640px) 662px, 352px",
    "botanical-still-life.jpg": "(min-width:1280px) 720px, (min-width:1024px) 46vw, 88vw",
    "orbit-art.jpg": "(min-width:640px) 662px, 88vw",
    "journal-why-smart-people-stuck-cover.jpg": "(min-width:1024px) 611px, (min-width:640px) 61vw, 92vw",
    "journal-why-smart-people-stuck-body.jpg": "(min-width:1024px) 293px, (min-width:640px) 30vw, 92vw",
    "journal-why-smart-people-stuck-reflection.jpg": "(min-width:1024px) 293px, (min-width:640px) 30vw, 92vw",
}
COVER_SIZES = "(min-width:1024px) 928px, 92vw"


def load_photos() -> dict:
    """photos.json, minus any photo changed since make_photos.py last ran."""
    out = {}
    reg = ROOT / "photos.json"
    for name, meta in (json.loads(reg.read_text(encoding="utf-8")) if reg.exists() else {}).items():
        src = ROOT / "assets" / name
        if src.exists() and hashlib.sha256(src.read_bytes()).hexdigest() == meta["sha256"]:
            out[name] = meta["widths"]
    return out


def small_photos(page: str, photos: dict) -> str:
    """Offer each <img> in the smaller WebP copies. The <img> itself is unchanged, and
    the two display styles keep the wrapper and its <source> out of the layout."""
    def wrap(m) -> str:
        name = m.group(1)
        if name not in photos:
            print(f"    WARNING: no small copies of assets/{name}, run make_photos.py")
            return m.group(0)
        stem = name.rsplit(".", 1)[0]
        srcset = ", ".join(f"/assets/{stem}-{w}.webp {w}w" for w in photos[name])
        sizes = PHOTO_SIZES.get(name, COVER_SIZES)
        return (f'<picture style="display:contents"><source style="display:none" type="image/webp" srcset="{srcset}" '
                f'sizes="{sizes}" />{m.group(0)}</picture>')
    return re.sub(r'<img [^>]*?src="/assets/([^"]+)"[^>]*>', wrap, page)


def build() -> int:
    template = (ROOT / "template.html").read_text(encoding="utf-8")
    css = (ROOT / "shared.css").read_text(encoding="utf-8")
    header = (ROOT / "_header.html").read_text(encoding="utf-8")
    footer = (ROOT / "_footer.html").read_text(encoding="utf-8")
    script = (ROOT / "_script.html").read_text(encoding="utf-8")
    sprite = (ROOT / "_sprite.html").read_text(encoding="utf-8")
    consent = (ROOT / "_consent.html").read_text(encoding="utf-8").replace("{{GTM_ID}}", GTM_ID)

    favicon_src = ROOT / "assets" / "favicon-32.png"
    favicon = data_uri(favicon_src) if favicon_src.exists() else "/assets/favicon-32.png"

    year = str(datetime.date.today().year)
    footer = footer.replace("{{YEAR}}", year)

    photos = load_photos()
    DIST.mkdir(exist_ok=True)
    built, missing = [], []

    entries = [(p, s, t, d, nx, None, None) for p, (s, t, d, nx) in PAGES.items()]

    # Scheduled posts. A post dated in the future does not exist as far as the
    # rest of the build is concerned — it is not written, not linked from the
    # journal, and not in the sitemap. Google is told about it on the morning
    # it appears and not a day sooner.
    today = datetime.date.today().isoformat()
    live_posts, pending = {}, []
    for path, (src, title, desc, pub, card) in POSTS.items():
        if pub > today:
            pending.append((pub, title))
        else:
            live_posts[path] = (src, title, desc, pub, card)
    entries += [(p, s, t, d, False, pub, card) for p, (s, t, d, pub, card) in live_posts.items()]

    for pub, title in sorted(pending):
        print(f"  pending  {pub}  {title[:64]}")
    if pending:
        print(f"  {len(pending)} post(s) scheduled but not yet published\n")

    # The journal index lists exactly what was built, newest first.
    postlist = render_post_list(live_posts)

    for path, src, title, desc, noindex, published, card in entries:
        card_img, card_alt = card or DEFAULT_CARD
        frag = ROOT / "pages" / src
        if not frag.exists():
            missing.append(src)
            continue

        # mark the current page in the nav so it isn't a self-link
        nav = header.replace(f'href="{path}"', f'href="{path}" aria-current="page"')

        content = frag.read_text(encoding="utf-8")
        head_extra = []
        if published:
            heading = title
            title, desc = SEARCH_META.get(path.split("/")[2], (title, desc))
            head_extra.append(
                post_schema(path, heading, desc, published, card_img, category_of(src)))
            head_extra.append(breadcrumb_schema(path, heading))
            end = "    </div>\n  </article>"
            if content.count(end) != 1:
                raise SystemExit(f"{src}: could not find where the article ends")
            content = content.replace(end, related_posts(path, live_posts) + end)
            # the cover is the largest thing on screen, so ask for it first
            content = content.replace('<img src="/assets/', '<img fetchpriority="high" src="/assets/', 1)
        if path == "/blog/":
            head_extra.append(blog_schema(live_posts))
        if path in FAQ_PAGES:
            head_extra.append(faq_schema(path, content))
        if path == "/services/":
            head_extra.append(offers_schema(path, content))
        og_width, og_height = image_size(ROOT / "assets" / card_img)

        out = (
            template.replace("{{CSS}}", css)
            .replace("{{SPRITE}}", sprite.strip())
            .replace("{{HEADER}}", nav)
            .replace("{{FOOTER}}", footer)
            .replace("{{SCRIPT}}", script)
            .replace("{{CONSENT}}", consent)
            .replace("{{GTM_ID}}", GTM_ID)
            .replace("{{CONTENT}}", content)
            .replace("{{POSTLIST}}", postlist)
            .replace("{{POSTDATE}}", pretty_date(published) if published else "")
            .replace("{{TITLE}}", esc(title))
            .replace("{{DESC}}", esc(desc))
            .replace("{{PATH}}", path)
            .replace("{{FAVICON}}", favicon)
            .replace("{{ROBOTS}}", "noindex, nofollow" if noindex else "index, follow")
            .replace("{{OGTYPE}}", "article" if published else "website")
            .replace("{{OGIMAGE}}", card_img)
            .replace("{{OGIMAGEALT}}", esc(card_alt))
            .replace("{{OGWIDTH}}", str(og_width))
            .replace("{{OGHEIGHT}}", str(og_height))
            .replace("{{HEAD_EXTRA}}", "\n".join(head_extra))
        )

        out = small_photos(out, photos)
        name = out_name(path)
        (DIST / name).parent.mkdir(parents=True, exist_ok=True)
        (DIST / name).write_text(out, encoding="utf-8")
        built.append((path, name, len(out)))

    # Netlify serves dist/404.html for unmatched paths. The page also lives at
    # /404/ so the build treats it like any other page.
    if (DIST / "404" / "index.html").exists():
        shutil.copy2(DIST / "404" / "index.html", DIST / "404.html")

    prune_stale(built)
    copy_assets()
    write_redirects()
    write_headers()
    write_sitemap()
    write_llms(live_posts)
    write_preview()

    for path, name, size in built:
        print(f"  built  {path:58} -> dist/{name:56} {size/1024:6.1f} KB")
    if missing:
        print("\n  not yet written:")
        for m in missing:
            print(f"    pages/{m}")
    print(f"\n{len(built)} of {len(PAGES) + len(POSTS)} pages built ({len(POSTS)} blog post(s)).")
    if GTM_ID == "GTM-XXXXXXX":
        print("\n  NOTE: GTM_ID is still the placeholder. check_links.py will fail on this.")
    return 0 if not missing else 1


def prune_stale(built) -> None:
    """Delete pages in dist/ that PAGES and POSTS no longer name.

    build.py writes files but never used to remove them, so a page dropped from
    the registry kept shipping — dist/packages/ survived S-01 and was still being
    deployed as a live duplicate of /services/. check_links.py caught it, which is
    the only reason it did not reach Netlify. Now the build cleans up after itself.
    """
    keep = {DIST / name for _, name, _ in built} | {DIST / "404.html"}
    removed = []
    for f in sorted(DIST.rglob("index.html")):
        if f not in keep:
            f.unlink()
            removed.append(f.relative_to(DIST).as_posix())
            # drop the directory too, if the page was the only thing in it
            try:
                f.parent.rmdir()
            except OSError:
                pass
    for name in removed:
        print(f"  pruned  dist/{name}  (no longer in PAGES or POSTS)")


def copy_assets() -> None:
    """Copy assets/ into dist/assets/.

    og:image and the JSON-LD logo are absolute paths. Only dist/ ships, so without
    this the share card 404s on every link shared to LinkedIn or WhatsApp even
    though the file exists here.
    """
    src = ROOT / "assets"
    dst = DIST / "assets"
    src.mkdir(exist_ok=True)
    dst.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.iterdir()):
        if f.is_file() and not f.name.startswith("."):
            shutil.copy2(f, dst / f.name)
    names = sorted(f.name for f in dst.iterdir() if f.is_file() and not f.name.startswith("."))
    for n in sorted(n for n in names if not (src / n).exists()):
        print(f"    NOTE: dist/assets/{n} is not in assets/ — delete it by hand")
    print(f"\n  assets   {len(names)} file(s) -> dist/assets/")

    required = {
        "logo.png",
        "share-card.jpg",
        "hero-water-ripple.jpg",
        "bonnie-portrait.jpg",
        "botanical-still-life.jpg",
        "orbit-art.jpg",
        "paper-texture.jpg",
        "journal-why-smart-people-stuck-cover.jpg",
        "journal-why-smart-people-stuck-body.jpg",
        "journal-why-smart-people-stuck-reflection.jpg",
    }
    for r in sorted(required - set(names)):
        print(f"    WARNING: assets/{r} is missing — the page referencing it will 404")


def norm(path: str) -> str:
    """Netlify's redirect matcher ignores trailing slashes; this mirrors that,
    so two spellings of the same path compare equal. Root stays "/"."""
    return path.rstrip("/") or "/"


def write_redirects() -> None:
    """Netlify _redirects. Lives in dist/ because dist/ is the publish directory."""
    lines = ["# generated by build.py - do not hand-edit", ""]
    exact = 0
    for frm, to in REDIRECTS.items():
        # **Netlify ignores trailing slashes when matching redirect rules**, so
        # /services and /services/ are the same path to the matching engine. A
        # rule like "/services -> /services/" therefore also matches /services/
        # and sends it to itself: an infinite loop that, being forced (301!),
        # beats the real page. Rules that only add a slash are pointless anyway —
        # Netlify already serves a directory index at either spelling — so drop
        # the whole entry, not just the trailing-slash variant.
        if norm(frm) == norm(to.split("#")[0]):
            continue
        for src in (frm, frm + "/"):
            lines.append(f"{src:<26} {to:<36} 301!")
            exact += 1
    lines += ["", "# wildcards - not forced, so a real page always wins first"]
    for frm, to, code in WILDCARDS:
        lines.append(f"{frm:<34} {to:<36} {code}")
    lines += ["", "/*                                 /404.html                            404", ""]
    (DIST / "_redirects").write_text("\n".join(lines), encoding="utf-8")
    print(
        f"  redirects {exact} exact + {len(WILDCARDS)} wildcard "
        "rule(s) -> dist/_redirects"
    )


def write_headers() -> None:
    """Netlify _headers, mirroring the [[headers]] blocks in netlify.toml.

    Why both: netlify.toml is only read when the deploy starts from the repo root.
    A drag-and-drop of dist/ alone never sees it and the security headers would
    silently vanish — the site still works, so nothing tells you they are gone.
    This file ships inside dist/, so the headers survive every deploy method.
    """
    lines = [
        "# generated by build.py - do not hand-edit",
        "# mirrors the [[headers]] blocks in netlify.toml; keep the two in step",
        "",
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  X-Frame-Options: SAMEORIGIN",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  Permissions-Policy: geolocation=(), microphone=(), camera=()",
        "",
        "/assets/*",
        "  Cache-Control: public, max-age=31536000, immutable",
        "",
        "/*.html",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "",
    ]
    (DIST / "_headers").write_text("\n".join(lines), encoding="utf-8")
    print("  headers   4 security + 2 cache rules -> dist/_headers")


def write_sitemap() -> None:
    prio = {"/": "1.0", "/services/": "0.9", "/blog/": "0.8"}
    freq = {"/": "weekly", "/blog/": "weekly", "/services/": "monthly"}
    legal_paths = {"/terms-and-privacy/", "/medical-practice-disclaimer/", "/refund-policy/"}

    rows = []
    for p in PAGES:
        if p in SITEMAP_EXCLUDE or not (ROOT / "pages" / PAGES[p][0]).exists():
            continue
        legal = p in legal_paths
        rows.append(
            "  <url>\n"
            f"    <loc>{SITE}{p}</loc>\n"
            f"    <changefreq>{freq.get(p, 'yearly' if legal else 'monthly')}</changefreq>\n"
            f"    <priority>{prio.get(p, '0.5' if legal else '0.8')}</priority>\n"
            "  </url>"
        )
    # A scheduled post must not be announced to Google before it exists. The
    # same gate as build(): dated in the future means absent from the sitemap.
    today = datetime.date.today().isoformat()
    for p, meta in POSTS.items():
        if not (ROOT / "pages" / meta[0]).exists() or meta[3] > today:
            continue
        rows.append(
            "  <url>\n"
            f"    <loc>{SITE}{p}</loc>\n"
            f"    <lastmod>{modified(p, meta[3])}</lastmod>\n"
            "    <changefreq>yearly</changefreq>\n"
            "    <priority>0.7</priority>\n"
            "  </url>"
        )

    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(rows)
        + "\n</urlset>\n",
        encoding="utf-8",
    )
    (DIST / "robots.txt").write_text(
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /thank-you/\n"
        "Disallow: /404/\n"
        f"\nSitemap: {SITE}/sitemap.xml\n"
        "\n# A plain-language summary of this site for AI assistants:\n"
        f"# {SITE}/llms.txt\n",
        encoding="utf-8",
    )
    print(f"  sitemap   {len(rows)} URL(s) -> dist/sitemap.xml")


def write_llms(live: dict) -> None:
    """llms.txt is written by hand at the repo root. The list of published essays is
    added under the Journal line, so it never names a post before it is live."""
    src = ROOT / "llms.txt"
    if not src.exists():
        raise SystemExit("llms.txt is missing from the repo root")
    lines = src.read_text(encoding="utf-8").split("\n")
    at = [i for i, l in enumerate(lines) if l.startswith("- [The Journal](")]
    if len(at) != 1:
        raise SystemExit("llms.txt: could not find the Journal line")
    rows = sorted(live.items(), key=lambda kv: kv[1][3], reverse=True)
    essays = []
    for p, (_src, title, desc, _pub, _card) in rows:
        title, desc = SEARCH_META.get(slug_of(p), (title, desc))
        essays.append(f"  - [{title}]({SITE}{p}): {desc}")
    lines[at[0] + 1:at[0] + 1] = essays
    (DIST / "llms.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"  llms.txt  {len(essays)} essay(s) -> dist/llms.txt")


def write_preview() -> None:
    """Mirror dist/ into preview/ with clickable local links.

    dist/ uses absolute paths (/about/) because that is what Netlify serves. Those
    break when a file is opened from Finder, so this rewrites them to flat local
    filenames purely for previewing.
    """
    prev = ROOT / "preview"
    prev.mkdir(exist_ok=True)

    routes = {p: PAGES[p][0] for p in PAGES}
    routes.update({p: POSTS[p][0] for p in POSTS})
    routes = {p: s for p, s in routes.items() if (ROOT / "pages" / s).exists()}
    mapping = {p: flat_name(p) for p in routes}

    count = 0
    for path in mapping:
        src = DIST / out_name(path)
        if not src.exists():
            continue
        html = src.read_text(encoding="utf-8")
        # longest paths first so /packages/ isn't clipped by a shorter prefix
        for p, target in sorted(mapping.items(), key=lambda kv: -len(kv[0])):
            html = html.replace(f'href="{p}#', f'href="{target}#')
            html = html.replace(f'href="{p}"', f'href="{target}"')
        html = html.replace('href="/assets/', 'href="../assets/')
        html = html.replace('src="/assets/', 'src="../assets/')
        html = re.sub(r'srcset="[^"]*"', lambda m: m.group(0).replace("/assets/", "../assets/"), html)
        html = html.replace('url("/assets/', 'url("../assets/')
        html = html.replace(
            "<body>",
            '<body>\n<div style="background:#19304d;color:#fbf8f1;font:400 13px/1.5 '
            '\'DM Sans\',sans-serif;padding:9px 16px;text-align:center;letter-spacing:.02em">'
            "LOCAL PREVIEW — links rewritten for your browser. Deploy <strong>dist/</strong>, "
            "never this folder.</div>",
            1,
        )
        (prev / mapping[path]).write_text(html, encoding="utf-8")
        count += 1
    print(f"\n  preview  {count} pages -> preview/index.html  (open this one in a browser)")


if __name__ == "__main__":
    sys.exit(build())
