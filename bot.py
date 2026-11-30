"""margin. auto news page.

  python bot.py prepare        pick a fresh story, AI-write it, render the card -> state/pending.json
  python bot.py publish        post the pending card to Instagram (or log it, in dry-run)
  python bot.py refresh-token  print a refreshed Instagram token (used by the weekly workflow)

Secrets (env vars): GEMINI_API_KEY (or ANTHROPIC_API_KEY), IG_USER_ID, IG_ACCESS_TOKEN
"""
import calendar
import difflib
import hashlib
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import requests
import yaml

from render import render

ROOT = Path(__file__).parent
STATE = ROOT / "state" / "posted.json"
PENDING = ROOT / "state" / "pending.json"
OUT = ROOT / "out"
IST = ZoneInfo("Asia/Kolkata")
UA = {"User-Agent": "Mozilla/5.0 (compatible; margin-bot/1.0)"}
IG_API = "https://graph.instagram.com/v26.0"

CFG = yaml.safe_load((ROOT / "config.yaml").read_text())


def log(*a):
    print(datetime.now(IST).strftime("%H:%M:%S"), *a, flush=True)


# ───────────────────────── state

def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"seen": {}, "posts": []}


def save_state(st):
    # prune: forget seen links after 7 days, keep the last 500 posts
    cutoff = time.time() - 7 * 86400
    st["seen"] = {k: v for k, v in st["seen"].items() if v > cutoff}
    st["posts"] = st["posts"][-500:]
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1, ensure_ascii=False))


def key(link, title):
    return hashlib.sha1((link or title).encode()).hexdigest()[:16]


def posts_last_24h(st):
    cutoff = time.time() - 86400
    return sum(1 for p in st["posts"] if p["ts"] > cutoff and p.get("status") in ("published", "dry-run"))


# ───────────────────────── 1. fetch

def fetch_candidates(st):
    max_age = time.time() - CFG["max_story_age_hours"] * 3600
    items = []
    for url in CFG["feeds"]:
        try:
            r = requests.get(url, headers=UA, timeout=15)
            r.raise_for_status()
            feed = feedparser.parse(r.content)
        except Exception as e:
            log("feed failed, skipping:", url[:70], "-", e)
            continue
        for e in feed.entries:
            t = e.get("published_parsed") or e.get("updated_parsed")
            ts = calendar.timegm(t) if t else time.time()
            if ts < max_age:
                continue
            title = html.unescape(e.get("title", "")).strip()
            source = (e.get("source") or {}).get("title") or feed.feed.get("title", "")
            # Google News appends " - Publisher" to titles
            if source and title.endswith(" - " + source):
                title = title[: -len(source) - 3]
            k = key(e.get("link"), title)
            if not title or k in st["seen"]:
                continue
            items.append({
                "key": k, "ts": ts, "title": title, "link": e.get("link", ""),
                "summary": _strip(e.get("summary", ""))[:800],
                "source": _clean_source(source),
            })
    # newest first, drop near-duplicate headlines (same story from several outlets)
    items.sort(key=lambda x: -x["ts"])
    recent = [p["title"].lower() for p in st["posts"][-80:]]
    out = []
    for it in items:
        t = it["title"].lower()
        if any(difflib.SequenceMatcher(None, t, r).ratio() > 0.72 for r in recent):
            st["seen"][it["key"]] = time.time()
            continue
        recent.append(t)
        out.append(it)
    log(f"{len(out)} fresh candidates")
    return out


def _strip(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _clean_source(s):
    s = re.sub(r"\s*[-|:].*$", "", s or "").strip()  # "Mint - Companies" -> "Mint"
    fixed = {"livemint": "Mint", "mint": "Mint", "The Economic Times": "Economic Times"}.get(s, s)
    if fixed and fixed.islower():
        fixed = fixed.title()  # "moneycontrol" -> "Moneycontrol"
    return fixed[:40]


def article_text(link):
    """Best-effort: grab meta description + first paragraphs. Fine if it fails."""
    try:
        r = requests.get(link, headers=UA, timeout=10, allow_redirects=True)
        page = r.text
    except Exception:
        return ""
    meta = re.search(r'<meta[^>]+(?:property|name)="(?:og:)?description"[^>]+content="([^"]+)"', page)
    paras = [_strip(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S)]
    paras = [p for p in paras if len(p) > 60]
    text = (html.unescape(meta.group(1)) + "\n" if meta else "") + "\n".join(paras)
    return text[:3000]


# ───────────────────────── 2. AI write

PROMPT = """You write posts for "{name}.", an Instagram news page.
Page niche: {niche}

Turn the story below into one post. Return ONLY a JSON object:
{{
  "skip": false,              // true if off-niche, not real news, an ad/sponsored, a stock tip, opinion, or the same story as one in RECENT
  "skip_reason": "",
  "category": "one of {cats}",
  "headline": "max 12 words, plain and specific, no clickbait, no colon-titles",
  "dek": "one sentence, max 22 words, adds the key context the headline doesn't",
  "number": "the single most striking figure IN THE SOURCE, short like ₹4,200 Cr / $120M / 18% / 3.2 Lakh — or null",
  "number_label": "2-4 words saying what the number is, e.g. 'Series C', 'Q2 profit', 'Sensex today' — or null",
  "trend": "up | down | none",
  "caption": "2-3 short lines in plain English on what happened and why it matters. No emojis, no hashtags, no 'breaking'."
}}

Hard rules:
- Use ONLY facts stated in the source text. Never guess or add numbers, names or dates. If unsure of a figure, number = null.
- The number must be what the headline is about (the deal size, the raise, the % move in the story). If the only figures are side facts (e.g. a stock's YTD gain in a story about a contract), number = null.
- Use correct capitalisation for company and brand names.
- Indian money format: ₹ with Cr / Lakh; keep $ figures as given.
- Write it fresh in your own words; don't copy sentences from the source.

RECENT (already posted, skip if it's the same story):
{recent}

SOURCE ({source}):
Title: {title}
{body}
"""


def call_ai(prompt):
    """Returns the model's text. Provider is set in config.yaml (gemini = free tier, claude = paid)."""
    provider = CFG["ai"].get("provider", "gemini")
    model = CFG["ai"]["model"]
    if provider == "gemini":
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"], "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 800,
                                       "temperature": 0.4}},
            timeout=60,
        )
        if r.status_code == 429:
            raise RuntimeError("Gemini free-tier limit hit for today (resets midnight US Pacific)")
        r.raise_for_status()
        parts = r.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)
    import anthropic
    msg = anthropic.Anthropic().messages.create(
        model=model, max_tokens=700, messages=[{"role": "user", "content": prompt}]
    )
    return "".join(b.text for b in msg.content if b.type == "text")


def ai_write(item, st):
    body = item["summary"]
    extra = article_text(item["link"])
    if extra:
        body = (body + "\n" + extra).strip()
    recent = "\n".join("- " + p["title"] for p in st["posts"][-30:]) or "(none)"
    prompt = PROMPT.format(
        name=CFG["brand"]["name"], niche=CFG["niche"].strip(), cats=", ".join(CFG["categories"]),
        recent=recent, source=item["source"] or "unknown", title=item["title"], body=body[:3500],
    )
    text = call_ai(prompt)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("AI returned no JSON: " + text[:200])
    data = json.loads(m.group(0))
    if data.get("category", "").upper() not in CFG["categories"]:
        data["category"] = CFG["categories"][0]
    return data


def build_caption(post, item):
    tags = list(dict.fromkeys(CFG.get("hashtags_base", []) + ["#" + post["category"].lower()]))
    src = f"Source: {item['source']}" if item["source"] else ""
    return "\n\n".join(x for x in [post["caption"].strip(), src, " ".join(tags)] if x)[:2200]


# ───────────────────────── commands

def in_quiet_hours():
    q = CFG.get("quiet_hours_ist")
    if not q:
        return False
    h = datetime.now(IST).hour
    start, end = q
    return start <= h < end if start < end else (h >= start or h < end)


def cmd_prepare():
    PENDING.unlink(missing_ok=True)
    if in_quiet_hours():
        log("quiet hours, nothing to do")
        return
    st = load_state()
    if posts_last_24h(st) >= CFG["max_posts_per_day"]:
        log("daily cap reached")
        return
    tries = 0
    for item in fetch_candidates(st):
        if tries >= 6:  # don't burn AI calls on a bad batch
            break
        tries += 1
        st["seen"][item["key"]] = time.time()
        try:
            post = ai_write(item, st)
        except Exception as e:
            log("AI failed:", e)
            continue
        if post.get("skip"):
            log("skip:", item["title"][:70], "->", post.get("skip_reason", ""))
            continue
        post["source"] = item["source"]
        stamp = datetime.now(IST).strftime("%Y%m%d-%H%M%S")
        fname = f"{stamp}-{item['key'][:6]}.jpg"
        render(post, CFG["brand"], OUT / fname)
        PENDING.write_text(json.dumps({
            "file": f"out/{fname}", "filename": fname, "title": item["title"],
            "link": item["link"], "caption": build_caption(post, item), "post": post,
        }, indent=1, ensure_ascii=False))
        log("ready:", post["headline"])
        break
    else:
        log("nothing worth posting right now")
    save_state(st)


def cmd_publish():
    if not PENDING.exists():
        log("no pending post")
        return
    p = json.loads(PENDING.read_text())
    st = load_state()
    rec = {"ts": time.time(), "title": p["title"], "headline": p["post"]["headline"], "file": p["filename"]}

    if CFG.get("dry_run", True):
        rec["status"] = "dry-run"
        log("DRY RUN, not posting:", p["post"]["headline"])
    else:
        image_url = os.environ["IMAGE_BASE_URL"].rstrip("/") + "/" + p["filename"]
        try:
            rec["media_id"] = ig_publish(image_url, p["caption"], p["post"]["headline"])
            rec["status"] = "published"
            log("published:", rec["media_id"])
        except Exception as e:
            rec["status"] = "failed"
            rec["error"] = str(e)[:300]
            log("PUBLISH FAILED:", e)
            st["posts"].append(rec)
            save_state(st)
            PENDING.unlink(missing_ok=True)
            sys.exit(1)  # make the GitHub run show red so you notice
    st["posts"].append(rec)
    save_state(st)
    PENDING.unlink(missing_ok=True)


def ig_publish(image_url, caption, alt):
    uid, tok = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    auth = {"Authorization": f"Bearer {tok}"}
    # 1. create container (retry: the image host can take a few seconds to serve a new file)
    for attempt in range(4):
        r = requests.post(f"{IG_API}/{uid}/media", headers=auth, timeout=60,
                          json={"image_url": image_url, "caption": caption, "alt_text": alt[:1000]})
        if r.ok:
            break
        log("container attempt", attempt + 1, "failed:", r.text[:200])
        time.sleep(15)
    r.raise_for_status()
    cid = r.json()["id"]
    # 2. wait until Instagram has processed it
    for _ in range(10):
        s = requests.get(f"{IG_API}/{cid}", headers=auth, params={"fields": "status_code"}, timeout=30).json()
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {s}")
        time.sleep(6)
    # 3. publish
    r = requests.post(f"{IG_API}/{uid}/media_publish", headers=auth, json={"creation_id": cid}, timeout=60)
    if not r.ok:
        raise RuntimeError(r.text[:300])
    return r.json()["id"]


def cmd_merge_state(local_path):
    """Merge this run's state into the latest state on GitHub (so overlapping runs never clash)."""
    local = json.loads(Path(local_path).read_text())
    remote = load_state()
    seen = {**remote.get("seen", {})}
    for k, v in local.get("seen", {}).items():
        seen[k] = max(v, seen.get(k, 0))
    posts = {(p["ts"], p.get("file")): p for p in remote.get("posts", []) + local.get("posts", [])}
    save_state({"seen": seen, "posts": sorted(posts.values(), key=lambda p: p["ts"])})


def cmd_refresh_token():
    r = requests.get("https://graph.instagram.com/refresh_access_token", timeout=30,
                     params={"grant_type": "ig_refresh_token", "access_token": os.environ["IG_ACCESS_TOKEN"]})
    r.raise_for_status()
    print(r.json()["access_token"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "merge-state":
        cmd_merge_state(sys.argv[2])
    else:
        {"prepare": cmd_prepare, "publish": cmd_publish, "refresh-token": cmd_refresh_token}.get(
            cmd, lambda: sys.exit(__doc__))()
