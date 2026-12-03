#!/usr/bin/env python3
"""在 GitHub Actions 的海外 runner 上抓作者时间线，输出 feed.json。

上游用免费 Nitter 实例；本机网络到 x.com / Nitter 不通，所以抓取放在海外跑，
本机只从 raw.githubusercontent.com 读结果。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
AUTHORS_FILE = ROOT / "authors.txt"
OUTPUT_FILE = ROOT / "feed.json"

# 多个免费实例轮换，单个失效不影响整体
INSTANCES = [
    "https://nitter.mie.foundation",
    "https://nitter.tiekoetter.com",
    "https://nitter.mizuki.st",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def load_authors() -> list[str]:
    out: list[str] = []
    for raw in AUTHORS_FILE.read_text(encoding="utf-8").splitlines():
        item = raw.strip()
        if not item or item.startswith("#"):
            continue
        out.append(item.lstrip("@"))
    return out


def parse_timeline(html: str, author: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    tweets: list[dict] = []

    for item in soup.select(".timeline-item"):
        content = item.select_one(".tweet-content")
        if not content:
            continue
        text = content.get_text(" ", strip=True)
        if not text:
            continue

        tweet_id = ""
        link = item.select_one(".tweet-link") or item.select_one("a[href*='/status/']")
        if link:
            href = link.get("href", "")
            match = re.search(r"/status/(\d+)", href)
            if match:
                tweet_id = match.group(1)

        created = ""
        date_el = item.select_one(".tweet-date a")
        if date_el:
            created = date_el.get("title", "") or date_el.get_text(" ", strip=True)
        if not created:
            time_el = item.select_one("time")
            if time_el:
                created = time_el.get("datetime", "") or time_el.get("title", "")

        real_author = author
        display_name = author
        user_el = item.select_one(".username")
        if user_el:
            real_author = user_el.get_text(strip=True).lstrip("@") or author
        name_el = item.select_one(".fullname")
        if name_el:
            display_name = name_el.get_text(" ", strip=True) or author

        tweets.append(
            {
                "id": tweet_id,
                "author": real_author,
                "display_name": display_name,
                "text": text,
                "created_at": created,
                "url": f"https://x.com/{real_author}/status/{tweet_id}" if tweet_id else "",
            }
        )
    return tweets


def fetch_author(author: str) -> tuple[list[dict], str]:
    """依次尝试实例，返回第一个拿到数据的结果。"""
    for base in INSTANCES:
        url = f"{base}/{author}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            if resp.status_code == 429:
                continue
            if resp.status_code != 200:
                continue
            tweets = parse_timeline(resp.text, author)
            if tweets:
                return tweets, base
        except Exception:
            continue
        time.sleep(1)
    return [], "none"


def main() -> int:
    authors = load_authors()
    if not authors:
        raise RuntimeError("authors.txt 里没有作者")

    all_tweets: list[dict] = []
    sources: dict[str, str] = {}

    for author in authors:
        tweets, source = fetch_author(author)
        sources[author] = source
        print(f"@{author}: {len(tweets)} tweets via {source}", flush=True)
        all_tweets.extend(tweets)
        time.sleep(2)

    # 按 id 去重，按作者分组保留最近 20 条，控制文件大小
    seen: set[str] = set()
    deduped: list[dict] = []
    per_author: dict[str, int] = {}
    for item in all_tweets:
        tid = item["id"]
        if not tid or tid in seen:
            continue
        count = per_author.get(item["author"], 0)
        if count >= 20:
            continue
        seen.add(tid)
        per_author[item["author"]] = count + 1
        deduped.append(item)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "count": len(deduped),
        "tweets": deduped,
    }
    OUTPUT_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"wrote {OUTPUT_FILE}: {len(deduped)} tweets", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
