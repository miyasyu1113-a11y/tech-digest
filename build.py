#!/usr/bin/env python3
import hashlib
import html
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).parent
CONFIG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
DATA = ROOT / "data"
DOCS = ROOT / "docs"
DATA.mkdir(exist_ok=True)
DOCS.mkdir(exist_ok=True)

ITEMS_FILE = DATA / "items.json"
COMMENTS_FILE = DATA / "comments.yaml"
JST = timezone(timedelta(hours=9))


def item_id(url):
    return hashlib.sha1(url.encode()).hexdigest()[:10]


def clean(text, limit=200):
    text = re.sub(r"<[^>]+>", "", text or "")
    text = html.unescape(text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def load_items():
    if ITEMS_FILE.exists():
        return {i["id"]: i for i in json.loads(ITEMS_FILE.read_text(encoding="utf-8"))}
    return {}


def fetch_new(items):
    include = [k.lower() for k in CONFIG.get("include_keywords", [])]
    exclude = [k.lower() for k in CONFIG.get("exclude_keywords", [])]
    added = 0
    for feed in CONFIG["feeds"]:
        try:
            parsed = feedparser.parse(feed["url"])
        except Exception as e:
            print(f"[skip] {feed['name']}: {e}")
            continue
        for e in parsed.entries[: CONFIG["max_items_per_run"]]:
            url = e.get("link")
            if not url:
                continue
            title = clean(e.get("title", ""), 120)
            blob = (title + clean(e.get("summary", ""), 400)).lower()
            if include and not any(k in blob for k in include):
                continue
            if any(k in blob for k in exclude):
                continue
            iid = item_id(url)
            if iid in items:
                continue
            ts = e.get("published_parsed") or e.get("updated_parsed")
            dt = datetime.fromtimestamp(time.mktime(ts), JST) if ts else datetime.now(JST)
            items[iid] = {
                "id": iid,
                "title": title,
                "url": url,
                "summary": clean(e.get("summary", "")),
                "source": feed["name"],
                "date": dt.isoformat(),
            }
            added += 1
    return added


def prune(items):
    cutoff = datetime.now(JST) - timedelta(days=CONFIG["keep_days"])
    return {k: v for k, v in items.items() if datetime.fromisoformat(v["date"]) >= cutoff}


def load_comments():
    if COMMENTS_FILE.exists():
        return yaml.safe_load(COMMENTS_FILE.read_text(encoding="utf-8")) or {}
    return {}


def render(items, comments):
    env = Environment(
        loader=FileSystemLoader(ROOT / "templates"),
        autoescape=select_autoescape(["html", "xml"]),
    )
    rows = list(items.values())
    for r in rows:
        r["comment"] = comments.get(r["id"], "")
        r["date_label"] = datetime.fromisoformat(r["date"]).strftime("%Y-%m-%d")
    rows = sorted(rows, key=lambda r: (bool(r["comment"]), r["date"]), reverse=True)

    ctx = {
        "site": CONFIG["site"],
        "mon": CONFIG["monetization"],
        "items": rows,
        "built": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
    }
    (DOCS / "index.html").write_text(env.get_template("index.html").render(**ctx), encoding="utf-8")
    (DOCS / "feed.xml").write_text(env.get_template("feed.xml").render(**ctx), encoding="utf-8")
    base = CONFIG["site"]["base_url"].rstrip("/")
    (DOCS / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{base}/</loc></url></urlset>",
        encoding="utf-8",
    )
    (DOCS / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n", encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")


def write_todo(items, comments):
    todo = [
        f"{i['id']}: {i['title']}  ({i['url']})"
        for i in sorted(items.values(), key=lambda x: x["date"], reverse=True)
        if i["id"] not in comments
    ][:20]
    (DATA / "comments_todo.txt").write_text("\n".join(todo) + "\n", encoding="utf-8")


def main():
    items = load_items()
    added = fetch_new(items)
    items = prune(items)
    ITEMS_FILE.write_text(json.dumps(list(items.values()), ensure_ascii=False, indent=1), encoding="utf-8")
    comments = load_comments()
    write_todo(items, comments)
    render(items, comments)
    print(f"new={added} total={len(items)} commented={sum(1 for i in items if i in comments)}")


if __name__ == "__main__":
    main()
