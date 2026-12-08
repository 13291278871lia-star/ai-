#!/usr/bin/env python3
"""保險情報 · 新聞線索收集器

用途
----
從 Google News RSS 抓取香港／內地／新加坡的保險新聞「線索」，寫入
`assets/insurance-insights/news-draft.json`，交由同事逐條核對原文後，
再把已核對的項目合併到 `assets/insurance-insights/news.json`。

設計原則
--------
1. 只收集標題、日期、來源及連結，不自動生成摘要或前線意義。
2. 預設輸出草稿檔，不會改動正式資料。
3. 只有 `verified: true` 且已填 summary 的草稿，才會被 `--publish` 合併。
4. 使用系統 `curl` 抓取，避免部分電腦 Python HTTPS 憑證問題。

用法
----
    python3 tools/collect-insurance-news.py                 # 產生/更新草稿
    python3 tools/collect-insurance-news.py --days 14       # 只看近 14 天
    python3 tools/collect-insurance-news.py --limit 8       # 每條搜尋最多 8 則
    python3 tools/collect-insurance-news.py --publish       # 合併已核對草稿
    python3 tools/collect-insurance-news.py --dry-run       # 只印出結果

注意：Google News 的連結是轉址連結。核對時請先開啟連結，取得原始媒體／
官方網址後，把 `sourceUrl` 改成原始連結，再將 `verified` 設為 true。
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote_plus
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "assets" / "insurance-insights"
DRAFT_PATH = DATA_DIR / "news-draft.json"
NEWS_PATH = DATA_DIR / "news.json"
AIA_MEDIA_URL = "https://www.aia.com.hk/zh-hk/about-aia/about-us/media-centre"
AIA_PRESS_BASE = "https://www.aia.com.hk/zh-hk/about-aia/about-us/media-centre/press-releases"

# 每條搜尋：地區、類別、查詢字串（Google News 支援 OR、引號及 when: 語法）
QUERIES = [
    ("香港", "監管", '"保監局" OR "保險業監管局"'),
    ("香港", "市場", '"香港保險業" OR "新造保單" OR "保費收入"'),
    ("香港", "產品", '"自願醫保" OR "延期年金" OR "分紅保單" OR "危疾保險"'),
    ("內地", "監管", '"金融監管總局" 保險'),
    ("內地", "市場", '"預定利率" OR "人身險" OR "保險資金"'),
    ("內地", "政策", '"跨境" 保險 香港 OR 大灣區 保險'),
    ("新加坡", "監管", 'site:mas.gov.sg insurance'),
    ("新加坡", "監管", '新加坡 金管局 保險'),
    ("新加坡", "市場", 'site:businesstimes.com.sg insurance'),
    ("新加坡", "市場", '新加坡 保險 OR 保單'),
]

# 明顯與壽險／理財業務無關的標題，避免汽車、旅遊等消費文章混入。
EXCLUDE_TERMS = (
    "電動車", "汽車", "車款", "車保", "泊車", "旅遊保險", "寵物保險",
    "機票", "演唱會", "酒店優惠", "信用卡優惠",
)

# 標題至少要有一個保險相關詞，避免地產、基金等新聞混入。
INSURANCE_TERMS = (
    "保險", "保單", "保費", "人壽", "危疾", "醫療", "年金", "理賠", "核保",
    "insurance", "mas", "lia",
)

# Google News 會混入其他市場的新聞，用標題關鍵字粗略校正地區。
TAIWAN_MARKERS = ("台灣", "臺灣", "金管會", "彰銀", "壽險公會", "聯合報", "中時", "UDN", "中央社")
HK_MARKERS = ("香港", "港人", "保監局", "保險業監管局", "大灣區", "北都", "自願醫保", "新造保單", "保費融資")
MAINLAND_MARKERS = ("內地", "中國", "金融監管總局", "金管總局", "預定利率", "人身險", "保險資金")
SG_MARKERS = ("新加坡", "Singapore", "MAS", "LIA", "Straits Times", "Business Times")

HEADERS = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def curl(url: str) -> bytes:
    """Fetch a URL with the system curl (more reliable than urllib on some Macs)."""
    result = subprocess.run(
        ["curl", "-sS", "-L", "--max-time", "25", "-A", HEADERS, url],
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip() or "curl failed")
    return result.stdout


def feed_url(query: str) -> str:
    return (
        "https://news.google.com/rss/search?q="
        + quote_plus(f"{query} when:60d")
        + "&hl=zh-HK&gl=HK&ceid=HK:zh-Hant"
    )


def clean_title(raw: str, source_name: str) -> str:
    title = html.unescape((raw or "").strip())
    # Google News 標題尾部通常是「 - 來源」
    if source_name and title.endswith(f" - {source_name}"):
        title = title[: -(len(source_name) + 3)]
    return re.sub(r"\s+", " ", title).strip()


def classify_region(default: str, title: str, source_name: str):
    """Relabel or drop items that Google News returned from the wrong market."""
    if any(marker in f"{title} {source_name}" for marker in TAIWAN_MARKERS):
        return None
    if any(marker in title for marker in SG_MARKERS):
        return "新加坡"
    if any(marker in title for marker in HK_MARKERS):
        return "香港"
    if any(marker in title for marker in MAINLAND_MARKERS):
        return "內地"
    # 官方網站／當地媒體的站內搜尋，標題未必寫出地區。
    if default == "新加坡" and any(host in source_name for host in ("MAS", "Business Times", "Straits Times")):
        return "新加坡"
    # 完全沒有地區線索的文章不收录，留給人工搜尋。
    return None


def parse_feed(xml_bytes: bytes, region: str, category: str, days: int):
    try:
        root = ElementTree.fromstring(xml_bytes)
    except ElementTree.ParseError as exc:
        raise RuntimeError(f"RSS 解析失敗：{exc}") from exc

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    items = []
    for node in root.iter("item"):
        title_node = node.find("title")
        link_node = node.find("link")
        date_node = node.find("pubDate")
        source_node = node.find("source")
        if title_node is None or link_node is None:
            continue

        source_name = (source_node.text or "").strip() if source_node is not None else ""
        title = clean_title(title_node.text or "", source_name)
        low = title.casefold()
        if not title or any(term in title for term in EXCLUDE_TERMS):
            continue
        if not any(term in low for term in INSURANCE_TERMS):
            continue
        item_region = classify_region(region, title, source_name)
        if item_region is None:
            continue

        published = None
        if date_node is not None and date_node.text:
            try:
                published = parsedate_to_datetime(date_node.text)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                published = None
        if published and published < cutoff:
            continue

        items.append({
            "region": item_region,
            "category": category,
            "title": title,
            "sourceName": source_name or "Google News",
            "sourceUrl": (link_node.text or "").strip(),
            "sourceDate": published.strftime("%Y-%m-%d") if published else "",
        })
    return items


def slug(text: str) -> str:
    return "draft-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def load_json(path: Path, fallback):
    if not path.is_file():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"[錯誤] {path.name} 不是有效 JSON：{exc}")


def write_json(path: Path, payload) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def normalize_key(title: str) -> str:
    return re.sub(r"[\s\W_]+", "", title).casefold()


def collect_aia(limit: int = 6):
    """Fetch the latest AIA Hong Kong press releases shown on the media centre."""
    listing = curl(AIA_MEDIA_URL).decode("utf-8", "replace")
    slugs = []
    for year, slug in re.findall(r"/press-releases/(\d{4})/([a-z0-9\-]+)", listing):
        pair = (year, slug)
        if pair not in slugs:
            slugs.append(pair)

    items = []
    for year, slug in slugs[:limit]:
        match = re.search(r"(\d{4})(\d{2})(\d{2})$", slug)
        if not match:
            continue
        date = "-".join(match.groups())
        try:
            page = curl(f"{AIA_PRESS_BASE}/{year}/{slug}").decode("utf-8", "replace")
        except Exception:
            continue
        title_match = re.search(r"<title>(.*?)</title>", page, re.S)
        title = html.unescape(title_match.group(1)).split("|")[0].strip() if title_match else ""
        if not title:
            continue
        items.append({
            "id": f"aia-{slug}",
            "region": "香港",
            "category": "AIA 動態",
            "title": title,
            "sourceName": "友邦香港 · 新聞稿",
            "sourceUrl": f"{AIA_PRESS_BASE}/{year}/{slug}",
            "sourceDate": date,
        })
    return items


def collect(days: int, limit: int):
    seen = set()
    collected = []
    failures = []

    try:
        aia_items = collect_aia()
        collected.extend(aia_items)
        seen.update(normalize_key(item["title"]) for item in aia_items)
        print(f"  · AIA 新聞稿: 新增 {len(aia_items)} 則")
    except Exception as exc:  # noqa: BLE001 - AIA 官網失敗不應中斷其他來源
        failures.append(f"AIA 新聞稿: {exc}")

    for region, category, query in QUERIES:
        entries = None
        last_error = None
        # Google News 偶爾回傳非 XML 內容；去掉引號再試一次。
        for attempt in (query, query.replace('"', "")):
            try:
                entries = parse_feed(curl(feed_url(attempt)), region, category, days)
                break
            except Exception as exc:  # noqa: BLE001 - 逐條查詢失敗不應中斷整批
                last_error = exc
        if entries is None:
            failures.append(f"{query}: {last_error}")
            continue

        added = 0
        for entry in entries:
            key = normalize_key(entry["title"])
            if not key or key in seen:
                continue
            if added >= limit:
                break
            seen.add(key)
            entry["id"] = slug(key)
            collected.append(entry)
            added += 1
        print(f"  · {region}/{category}: 新增 {added} 則")

    return collected, failures


def build_draft(collected, existing):
    """Merge new leads into an existing draft without losing manual edits."""
    old_items = {
        normalize_key(item.get("title", "")): item
        for item in (existing.get("items") or [])
        if item.get("title")
    }
    merged = []
    for entry in collected:
        key = normalize_key(entry["title"])
        if key in old_items:
            merged.append(old_items.pop(key))
        else:
            merged.append({
                "id": entry["id"],
                "date": entry["sourceDate"] or datetime.now().strftime("%Y-%m-%d"),
                "region": entry["region"],
                "category": entry["category"],
                "title": entry["title"],
                "summary": "",
                "impact": "",
                "clientQuestion": "",
                "sourceName": entry["sourceName"],
                "sourceUrl": entry["sourceUrl"],
                "sourceDate": entry["sourceDate"],
                "verified": False,
            })
    # 未再出現的舊草稿仍保留，避免手動填寫的內容消失
    merged.extend(old_items.values())
    merged.sort(key=lambda item: (item.get("date") or "", item.get("title") or ""), reverse=True)
    return {
        "generatedAt": datetime.now().strftime("%Y-%m-%d"),
        "note": "草稿：請逐條開啟來源核對，填寫 summary / impact / clientQuestion，並把 verified 設為 true，再執行 --publish。",
        "items": merged,
    }


def publish(draft):
    news = load_json(NEWS_PATH, {"updatedAt": "", "disclaimer": "", "items": []})
    existing = {
        normalize_key(item.get("title", "")): item
        for item in (news.get("items") or [])
        if item.get("title")
    }
    added = 0
    skipped = 0
    for item in draft.get("items") or []:
        if not item.get("verified"):
            skipped += 1
            continue
        if not (item.get("summary") or "").strip():
            print(f"  ! 已核對但沒有摘要，略過：{item.get('title', '')[:40]}")
            skipped += 1
            continue
        key = normalize_key(item["title"])
        if key in existing:
            skipped += 1
            continue
        existing[key] = item
        added += 1

    items = sorted(existing.values(), key=lambda item: item.get("date") or "", reverse=True)[:40]
    news["items"] = items
    news["updatedAt"] = datetime.now().strftime("%Y-%m-%d")
    write_json(NEWS_PATH, news)
    print(f"已合併 {added} 則；略過 {skipped} 則（未核對、無摘要或重複）。")
    try:
        shown = NEWS_PATH.relative_to(ROOT)
    except ValueError:
        shown = NEWS_PATH
    print(f"正式資料現有 {len(items)} 則：{shown}")


def main():
    parser = argparse.ArgumentParser(description="收集保險新聞線索到 news-draft.json")
    parser.add_argument("--days", type=int, default=45, help="只保留最近 N 天（預設 45）")
    parser.add_argument("--limit", type=int, default=6, help="每條搜尋最多 N 則（預設 6）")
    parser.add_argument("--publish", action="store_true", help="把已核對草稿合併到 news.json")
    parser.add_argument("--dry-run", action="store_true", help="只顯示結果，不寫入檔案")
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if args.publish:
        if not DRAFT_PATH.is_file():
            sys.exit("[錯誤] 尚未有 news-draft.json，請先執行收集。")
        publish(load_json(DRAFT_PATH, {}))
        return

    print(f"抓取保險新聞線索（近 {args.days} 天，每條最多 {args.limit} 則）…")
    collected, failures = collect(args.days, args.limit)
    if failures:
        print("\n[部分查詢失敗]")
        for failure in failures:
            print(f"  - {failure}")
    if not collected:
        sys.exit("\n[錯誤] 沒有取得任何新聞。請檢查網絡，或稍後再試。")

    draft = build_draft(collected, load_json(DRAFT_PATH, {}))
    print(f"\n合共 {len(draft['items'])} 則草稿（新收集 {len(collected)} 則）。")

    if args.dry_run:
        for item in draft["items"][:20]:
            print(f"  [{item['date']}] {item['region']}/{item['category']} · {item['title']} · {item['sourceName']}")
        print("\n（--dry-run：未寫入檔案）")
        return

    write_json(DRAFT_PATH, draft)
    print(f"草稿已寫入：{DRAFT_PATH.relative_to(ROOT)}")
    print("下一步：逐條核對原文 → 填寫摘要與前線意義 → verified 設為 true → --publish")


if __name__ == "__main__":
    main()
