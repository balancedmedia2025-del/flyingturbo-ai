"""
Flying Turbo AI news bot  ·  flyingturbo.com

What it does on every run:
  1. Reads aviation news feeds (Google News searches listed in config.json).
  2. Skips stories it has already handled (remembered in seen.json).
  3. Asks Google Gemini (free tier) to write an original Malayalam article
     from the headline and summary only - it is told never to invent facts.
  4. Saves each article as a DRAFT in your Blogger blog, with a yellow
     "EDITOR CHECK" box listing anything you should verify first.
  5. Also turns your own notes into articles: any Blogger draft whose title
     starts with "AI:" is rewritten into a full Malayalam article (still a draft).

Secrets it needs (GitHub -> Settings -> Secrets and variables -> Actions):
  GEMINI_API_KEY, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN,
  FLYINGTURBO_BLOG_ID
"""

import html
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
import xml.etree.ElementTree as ET

import requests

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
STYLE = (HERE / "prompts" / "style_ml.md").read_text(encoding="utf-8")
SEEN_FILE = HERE / "seen.json"
UA = {"User-Agent": "Mozilla/5.0 (FlyingTurboBot; +https://www.flyingturbo.com)"}
SUMMARY = []
RUN_START = time.time()


def minutes_left():
    """Minutes left in this run's writing budget (GitHub stops the job at 20 minutes)."""
    return CONFIG.get("run_budget_min", 13) - (time.time() - RUN_START) / 60


def log(msg):
    print(msg, flush=True)
    SUMMARY.append(msg)


def env(name):
    val = os.environ.get(name, "").strip()
    if not val:
        sys.exit(f"Missing secret: {name}. Add it in GitHub -> Settings -> Secrets and variables -> Actions.")
    return val


# ---------------------------------------------------------------- memory
def load_seen():
    if SEEN_FILE.exists():
        try:
            return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"links": [], "titles": []}


def save_seen(seen):
    seen["links"] = seen["links"][-1500:]
    seen["titles"] = seen["titles"][-1500:]
    cutoff = time.time() - 7 * 86400
    seen["recent"] = [r for r in seen.get("recent", []) if r[0] >= cutoff]
    SEEN_FILE.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")


def norm(title):
    title = re.sub(r"\s+-\s+[^-]+$", "", title)  # drop " - Source name"
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


GENERIC = set("""flight flights airline airlines airport airports aircraft aviation india indian passenger passengers
service services new says said after amid over from with will into more than about report reports news year years
day days week month today launch launches plan plans operation operations travel kerala govt government sector""".split())


BRANDS = set("""qatar airway emirate etihad indigo spicejet akasa express airbu boeing embraer lufthansa
singapore oman saudia flydubai gulf kuwait jazeera vistara alliance star united delta american british
turkish thai malaysia srilankan cathay kochi cochin cial""".split())


def key_words(title):
    out = set()
    for w in norm(title).split():
        if len(w) < 4 or w in GENERIC:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def same_story(title, seen, hours=48):
    """True if a story with 2+ of the same key words was posted in the last 48 hours.
    Stops seven posts about one SpiceJet crisis, which search engines treat as thin, repeated content."""
    kw = key_words(title)
    cutoff = time.time() - hours * 3600
    for ts, old in seen.get("recent", []):
        common = kw & key_words(old)
        # airline/maker names alone don't make two stories the same
        if ts >= cutoff and len(common) >= 2 and common - BRANDS:
            return old
    return None


def similar(a, b):
    wa, wb = set(a.split()), set(b.split())
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.7


# ---------------------------------------------------------------- feeds
AVIATION_WORDS = ("flight", "airline", "airport", "aircraft", "aviation", "airbus", "boeing", "dgca", "air india",
                  "indigo", "akasa", "spicejet", "emirates", "qatar airways", "etihad", "saudia", "air arabia",
                  "flydubai", "oman air", "gulf air", "air force", "iaf", "tejas", "hal ", "fighter jet", "pilot",
                  "runway", "terminal", "jet ", "helicopter", "airfare", "air show", "aero india", "cabin crew",
                  "atr ", "a320", "a321", "a350", "737", "787", "777", "cial")


def strip_tags(text):
    return html.unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()


def read_feeds():
    items = []
    now = datetime.now(timezone.utc)
    for url in CONFIG["feeds"]:
        try:
            r = requests.get(url, headers=UA, timeout=25)
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception as e:  # one bad feed should not stop the run
            log(f"⚠️ Feed skipped ({e.__class__.__name__}): {url[:80]}")
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            source = (it.findtext("source") or "").strip()
            desc = strip_tags(it.findtext("description"))
            pub = it.findtext("pubDate")
            try:
                when = parsedate_to_datetime(pub)
            except Exception:
                when = now
            age_h = (now - when).total_seconds() / 3600
            if title and link and age_h <= CONFIG.get("max_age_hours", 30):
                items.append({"title": title, "link": link, "source": source,
                              "summary": desc, "when": when.isoformat(), "age": age_h})
    items.sort(key=lambda x: x["age"])
    return items


# ---------------------------------------------------------------- photos
LIB = "balancedmedia2025-del/flyingturbo-images"
CDN = "https://cdn.jsdelivr.net/gh/" + LIB + "@main/"
CARD = {"News": "news", "Airlines": "airlines", "Airports": "airports", "Routes": "routes", "Aircraft": "aircraft",
        "Reviews": "reviews", "Defence": "defence", "Air Shows": "air-shows"}
_lib_files = None


def library_files():
    """Photo paths in the flyingturbo-images library (public repo, read with the free GitHub API)."""
    global _lib_files
    if _lib_files is None:
        _lib_files = []
        try:
            r = requests.get(f"https://api.github.com/repos/{LIB}/git/trees/main?recursive=1", headers=UA, timeout=20)
            for t in r.json().get("tree", []):
                p = t.get("path", "")
                if re.search(r"\.(jpe?g|png|webp)$", p, re.I) and not p.startswith(("logo/", "cards/", "theme/")):
                    _lib_files.append(p)
        except Exception as e:
            log(f"⚠️ Image library not reachable ({e.__class__.__name__})")
    return _lib_files


def words(text):
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 1 and w not in ("the", "and", "of", "in")]


MAKERS = {"airbus", "boeing", "atr", "embraer", "bombardier", "comac", "cessna", "dassault", "hal"}


def from_library(query):
    q = set(words(query))
    best, score = None, 0
    for p in library_files():
        if p.startswith("general/"):
            continue  # general photos are only a last resort (see from_general)
        stem = p.rsplit(".", 1)[0]
        fw = words(stem.rsplit("/", 1)[-1])
        if p.startswith("airlines/"):
            # the airline name (words before the maker) must all be in the story,
            # so a SpiceJet photo never goes on an Emirates story and an
            # Air India Express photo never goes on an Air India story
            airline = []
            for w in fw:
                if w in MAKERS:
                    break
                airline.append(w)
            if not airline or not set(airline) <= q:
                continue
        hit = len(q & set(words(stem)))
        if hit > score:
            best, score = p, hit
    if best and score >= 1:
        return lib_photo(best)
    return None


def lib_photo(path):
    """A library file as a photo. Names ending '-by-first-last-unsplash' credit that photographer."""
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    credit = "Flying Turbo"
    m = re.match(r"(.+?)-by-(.+)-unsplash$", stem)
    if m:
        stem, credit = m.group(1), m.group(2).replace("-", " ").title() + " / Unsplash"
    return {"src": CDN + path, "credit": credit, "name": re.sub(r"[-_]+", " ", stem).strip().title()}


def from_general():
    """A plain plane photo from general/, used when nothing better is found."""
    files = [p for p in library_files() if p.startswith("general/")]
    return lib_photo(random.choice(files)) if files else None


def from_wikimedia(query):
    """Freely licensed photo from Wikimedia Commons, with the photographer and licence kept for credit."""
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=25, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 10,
            "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo",
            "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 1200})
        pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    except Exception:
        return None
    for pg in pages:
        ii = (pg.get("imageinfo") or [{}])[0]
        if ii.get("mime") != "image/jpeg" or ii.get("width", 0) < 800 or ii.get("width", 0) < ii.get("height", 0):
            continue
        meta = ii.get("extmetadata", {})
        lic = strip_tags(meta.get("LicenseShortName", {}).get("value", ""))
        if not lic or "fair use" in lic.lower():
            continue
        artist = strip_tags(meta.get("Artist", {}).get("value", "")) or "Wikimedia Commons"
        name = re.sub(r"^File:|\.[a-z]+$", "", pg.get("title", ""), flags=re.I).replace("_", " ")
        return {"src": ii.get("thumburl") or ii.get("url"), "credit": f"{artist[:60]} / Wikimedia Commons ({lic})",
                "name": name[:90]}
    return None


def pick_photo(query, label, caption=None):
    photo = (from_library(query) if query else None) or (from_wikimedia(query) if query else None) or from_general()
    if not photo:
        photo = {"src": CDN + "cards/" + CARD.get(label, "news") + ".jpg", "credit": "Flying Turbo", "name": label}
    if caption:
        photo["name"] = caption
    return photo


def figure(photo):
    """Photo at the top of the post. The caption sits in data-cap (shown by the theme), so Google's
    description starts with the news, not the caption."""
    alt = html.escape(photo["name"], quote=True)
    return (f'<figure data-cap="{alt}"><img src="{html.escape(photo["src"], quote=True)}" alt="{alt}" '
            f'title="Photo: {html.escape(photo["credit"], quote=True)}" loading="lazy"/></figure>')


# ---------------------------------------------------------------- Gemini
class QuotaReached(Exception):
    pass


def gemini(system, user):
    key = env("GEMINI_API_KEY")
    models = [CONFIG["model"]] + CONFIG.get("fallback_models", [])
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 8000, "responseMimeType": "application/json"},
    }
    last = ""
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(2):
            if minutes_left() < 3:
                raise QuotaReached("run time almost used up")
            try:
                r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=180)
            except requests.exceptions.RequestException as e:  # slow or dropped: try the next, faster model
                last = f"{model}: {e.__class__.__name__}"
                break
            if r.status_code == 200:
                try:
                    parts = r.json()["candidates"][0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
                    return json.loads(text)
                except (KeyError, IndexError, ValueError) as e:
                    last = f"{model}: unreadable answer ({e.__class__.__name__})"
                    break
            if r.status_code == 429:
                raise QuotaReached("Gemini free-tier limit reached for now")
            last = f"{model}: {r.status_code} {r.text[:160]}"
            if r.status_code in (500, 502, 503, 504):
                time.sleep(15 * (attempt + 1))
                continue
            break  # other errors: try the next model
    raise RuntimeError(last)


def write_article(material):
    user = (
        "Allowed labels: " + ", ".join(CONFIG["labels"]) + "\n\n"
        "MATERIAL (the only facts you may use):\n" + material
    )
    art = gemini(STYLE, user)
    if art.get("relevant") is False:
        raise RuntimeError("not aviation news, skipped")
    for k in ("title", "html"):
        if not art.get(k):
            raise RuntimeError(f"answer had no {k}")
    if art.get("label") not in CONFIG["labels"]:
        art["label"] = "News"
    subj = (art.get("subject") or "").strip()
    if subj and re.match(r"[A-Za-z]", subj) and not re.match(r"[A-Za-z0-9]", art["title"].strip()):
        art["title"] = f"{subj}: {art['title'].strip()}"  # headline must start with the English name people search for
    return art


def slug_title(art):
    """English words Blogger turns into the web address, e.g. /2026/12/spicejet-left-with-3-aircraft.html"""
    slug = re.sub(r"[^a-z0-9]+", " ", (art.get("slug") or art.get("photo_name") or "").lower()).split()
    return " ".join(slug[:8])


def publish_with_address(token, post, art):
    """Blogger makes the address from the title at the moment of publishing, and Malayalam letters give
    addresses like blog-post_11.html. So publish under the English slug, then put the real headline back."""
    slug = slug_title(art)
    if not slug:
        return blogger("POST", "/posts", token, params={"isDraft": "false"}, json=post)
    res = blogger("POST", "/posts", token, params={"isDraft": "false"}, json=dict(post, title=slug))
    res = blogger("PATCH", f"/posts/{res['id']}", token, json={"title": post["title"]})
    return res


# ---------------------------------------------------------------- Blogger
def access_token():
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": env("GOOGLE_CLIENT_ID"),
        "client_secret": env("GOOGLE_CLIENT_SECRET"),
        "refresh_token": env("GOOGLE_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    }, timeout=30)
    if r.status_code != 200:
        sys.exit(f"Google login failed ({r.status_code}): {r.text[:200]}\n"
                 "Check GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN.")
    return r.json()["access_token"]


def blogger(method, path, token, **kw):
    url = "https://www.googleapis.com/blogger/v3/blogs/" + env("FLYINGTURBO_BLOG_ID") + path
    r = requests.request(method, url, headers={"Authorization": "Bearer " + token}, timeout=60, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f"Blogger {r.status_code}: {r.text[:200]}")
    return r.json() if r.text else {}


BOX_RE = re.compile(r'<div[^>]*>\s*<strong>\s*EDITOR CHECK.*?</ul>\s*</div>', re.S | re.I)


def build_html(art, source_line):
    """Article body plus the source link. Points to verify go to the GitHub run summary, not the post."""
    checks = [str(c).strip() for c in (art.get("check") or []) if str(c).strip()]
    for c in checks:
        log(f"   🔎 Check before publishing: {c}")
    return art["html"] + source_line


def publish_bot_drafts(token):
    """With auto_publish on: publish drafts the bot wrote earlier (never your own drafts or AI: notes)."""
    if not CONFIG.get("auto_publish"):
        return
    skip = [t for t in CONFIG.get("skip_draft_titles", []) + CONFIG.get("unpublish_titles", []) if t]
    data = blogger("GET", "/posts", token, params={"status": "draft", "fetchBodies": "true", "maxResults": 50})
    for post in data.get("items", []):
        title, body = post.get("title", ""), post.get("content", "")
        if title.strip().upper().startswith("AI:") or any(t in title for t in skip):
            continue
        if "Source:" not in body or "nofollow" not in body:
            continue  # not written by the bot
        blogger("POST", f"/posts/{post['id']}/publish", token)
        log(f"✅ Published earlier draft: {title}")


def unpublish_listed(token):
    """Move posts whose title matches config "unpublish_titles" back to drafts."""
    words = [w for w in CONFIG.get("unpublish_titles", []) if w]
    if not words:
        return
    data = blogger("GET", "/posts", token, params={"status": "live", "maxResults": 50})
    for post in data.get("items", []):
        if any(w in post.get("title", "") for w in words):
            blogger("POST", f"/posts/{post['id']}/revert", token)
            log(f"↩️ Moved back to drafts (off-topic): {post.get('title', '')}")


def ensure_pages(token):
    """Create the site's static pages (About Us, Contact, ...) if they don't exist yet."""
    have = set()
    for st in ("live", "draft"):
        try:
            for pgi in blogger("GET", "/pages", token, params={"status": st, "fetchBodies": "false"}).get("items", []):
                have.add(pgi.get("title", "").strip().lower())
        except RuntimeError:
            pass
    for item in json.loads((HERE / "pages" / "pages.json").read_text(encoding="utf-8")):
        if item["title"].strip().lower() in have:
            continue
        body = (HERE / "pages" / item["file"]).read_text(encoding="utf-8")
        res = blogger("POST", "/pages", token, params={"isDraft": "false"}, json={"title": item["title"], "content": body})
        log(f"📄 Page created: {item['title']}  {res.get('url', '')}")


def add_missing_photos(token):
    """Give every published post a photo: search by the English names in its headline."""
    data = blogger("GET", "/posts", token, params={"status": "live", "fetchBodies": "true", "maxResults": 50})
    for post in data.get("items", []):
        body = post.get("content", "")
        if "<img" in body:
            continue
        label = (post.get("labels") or ["News"])[0]
        query = " ".join(re.findall(r"[A-Za-z][A-Za-z0-9-]+", post.get("title", ""))[:5])
        photo = pick_photo(query, label)
        blogger("PATCH", f"/posts/{post['id']}", token, json={"content": figure(photo) + body})
        log(f"🖼️ Photo added to: {post.get('title', '')}  ({photo['credit']})")


def clean_old_boxes(token):
    """Remove the old yellow EDITOR CHECK box from drafts and posts made by earlier versions."""
    for status in ("draft", "live"):
        try:
            data = blogger("GET", "/posts", token, params={"status": status, "fetchBodies": "true", "maxResults": 50})
        except RuntimeError:
            continue
        for post in data.get("items", []):
            body = post.get("content", "")
            new = BOX_RE.sub("", body)
            if new != body:
                blogger("PATCH", f"/posts/{post['id']}", token, json={"content": new})
                log(f"🧹 Removed the yellow box from: {post.get('title', '')}")


# ---------------------------------------------------------------- jobs
def do_note_drafts(token, budget):
    """Turn your own 'AI:' drafts into full articles."""
    done = 0
    data = blogger("GET", "/posts", token, params={"status": "draft", "fetchBodies": "true", "maxResults": 20})
    for post in data.get("items", []):
        if done >= budget:
            break
        if not post.get("title", "").strip().upper().startswith("AI:"):
            continue
        notes = strip_tags(post.get("content", ""))
        topic = post["title"].split(":", 1)[1].strip()
        material = f"Topic: {topic}\nEditor's notes:\n{notes}"
        art = write_article(material)
        body = build_html(art, "")
        blogger("PUT", f"/posts/{post['id']}", token, json={
            "id": post["id"], "title": art["title"], "content": body,
            "labels": [art["label"]],
        })
        log(f"✍️ Your note turned into a draft: {art['title']}")
        done += 1
        time.sleep(CONFIG.get("pause_seconds", 15))
    return done


def do_feed_news(token, budget, seen):
    made = 0
    items = read_feeds()
    log(f"📰 Found {len(items)} recent aviation stories in the feeds")
    for it in items:
        if made >= budget:
            break
        if minutes_left() < 4:
            log("⏱️ Stopping early so this run finishes inside GitHub's time limit. The rest wait for the next run.")
            break
        n = norm(it["title"])
        text = (it["title"] + " " + it["summary"]).lower()
        if not any(w in text for w in AVIATION_WORDS):
            continue
        if it["link"] in seen["links"] or any(similar(n, t) for t in seen["titles"]):
            continue
        dup = same_story(it["title"], seen)
        if dup:
            seen["links"].append(it["link"])
            log(f"🔁 Skipped, same story as one posted recently: {it['title'][:70]}  (like: {dup[:50]})")
            continue
        seen["links"].append(it["link"])
        seen["titles"].append(n)
        material = (f"Headline: {it['title']}\nPublished: {it['when']}\n"
                    f"Source: {it['source']}\nSummary: {it['summary']}")
        try:
            art = write_article(material)
        except QuotaReached:
            seen["links"].pop(); seen["titles"].pop()  # retry next run
            raise
        except Exception as e:
            seen["links"].pop(); seen["titles"].pop()
            if "time" in str(e).lower() and minutes_left() < 4:
                break
            log(f"⏭️ Could not write '{it['title'][:70]}': {e}. Will retry next run.")
            continue
        src = (f'<p style="font-size:14px;color:#5a6b80">Source: '
               f'<a href="{html.escape(it["link"])}" rel="nofollow noopener" target="_blank">'
               f'{html.escape(it["source"] or "original report")}</a></p>')
        photo = pick_photo(art.get("photo_query") or "", art["label"], art.get("photo_name"))
        post = {"title": art["title"], "content": figure(photo) + build_html(art, src), "labels": [art["label"]]}
        publish = bool(CONFIG.get("auto_publish"))
        try:
            if publish:
                res = publish_with_address(token, post, art)
            else:
                res = blogger("POST", "/posts", token, params={"isDraft": "true"}, json=post)
        except RuntimeError as e:
            if "403" not in str(e):
                raise
            try:
                res = blogger("POST", "/posts", token, params={"isDraft": "true"}, json=dict(post, title=slug_title(art) or post["title"]))
                blogger("PATCH", f"/posts/{res['id']}", token, json={"title": post["title"]})
                publish = False
                log("⚠️ Blogger refused to PUBLISH (403) but accepted a draft. Blogger is holding new posts for review.")
            except RuntimeError:
                seen["links"].pop(); seen["titles"].pop()
                log("⛔ Blogger refused to create posts (403 'caller does not have permission'). "
                    "Usually Blogger's spam check pausing a new blog that posts a lot. Open blogger.com "
                    "and look for a notice or a 'request review' link. Stopping this run; nothing lost.")
                save_seen(seen)
                return made
        log(f"{'✅ Published' if publish else '📝 New draft'}: {art['title']}  [{art['label']}]  {res.get('url', '')}")
        seen.setdefault("recent", []).append([time.time(), it["title"]])
        made += 1
        save_seen(seen)
        time.sleep(CONFIG.get("pause_seconds", 15))
    return made


def main():
    if not os.environ.get("FLYINGTURBO_BLOG_ID", "").strip():
        log("⏸️ FLYINGTURBO_BLOG_ID secret not added yet. Skipping this run. "
            "Add it in Settings -> Secrets and variables -> Actions.")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write("## Flying Turbo bot\n\n- " + SUMMARY[-1] + "\n")
        return
    seen = load_seen()
    token = access_token()
    budget = int(CONFIG.get("max_drafts_per_run", 4))
    clean_old_boxes(token)
    try:
        unpublish_listed(token)
    except RuntimeError as e:
        log(f"⚠️ Could not move off-topic posts: {e}")
    try:
        ensure_pages(token)
    except RuntimeError as e:
        log(f"⚠️ Could not create pages: {e}")
    try:
        add_missing_photos(token)
    except RuntimeError as e:
        log(f"⚠️ Could not add photos: {e}")
    try:
        publish_bot_drafts(token)
    except RuntimeError as e:
        log(f"⚠️ Could not publish earlier drafts: {e}")
    try:
        budget -= do_note_drafts(token, budget)
        if budget > 0:
            do_feed_news(token, budget, seen)
    except QuotaReached as e:
        log(f"⏸️ {e}. The bot stops here and continues on the next run. No charge.")
    finally:
        save_seen(seen)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write("## Flying Turbo bot run\n\n" + "\n".join(f"- {m}" for m in SUMMARY) + "\n")


if __name__ == "__main__":
    main()
