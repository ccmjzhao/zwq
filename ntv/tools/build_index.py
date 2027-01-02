#!/usr/bin/env python3
# 生成红果短剧搜索索引（ntv/hongguo-index.json）
# 用法：python3 build_index.py [输出文件]
# 数据来源（都是官网允许抓取、服务端渲染出数据的页面）：
#   /category、/category/<type>（真人剧/漫剧/AI剧）、?tab=2 切片、四个榜单 /rank/<slug>
import json
import sys
import time
import urllib.request

BASE = "https://hongguoduanju.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CATEGORIES = ["/category", "/category/real-drama", "/category/comic-drama", "/category/ai-drama"]
BOARDS = ["hot-drama", "hot-real-drama", "hot-comic-drama", "hot-ai-drama"]
MAX_PAGES = 40


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": BASE + "/"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read().decode("utf-8", "replace")


def router_data(html):
    key = "_ROUTER_DATA = "
    at = html.find(key)
    if at < 0:
        return None
    start = html.find("{", at + len(key) - 1)
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(html)):
        ch = html[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(html[start:i + 1])
    return None


def page_of(data):
    loader = (data or {}).get("loaderData") or {}
    for name, value in loader.items():
        if isinstance(value, dict) and ("recommendList" in value or "rankList" in value
                                       or "content" in value or "pagination" in value):
            return value
    return {}


def list_of(page):
    for key in ("recommendList", "rankList"):
        rows = page.get(key)
        if isinstance(rows, list):
            return rows
    content = page.get("content")
    if isinstance(content, dict):
        for key in ("rankList", "videoList", "recommendList", "list"):
            rows = content.get(key)
            if isinstance(rows, list):
                return rows
    return []


def pages_of(page):
    pagination = page.get("pagination")
    if not isinstance(pagination, dict) and isinstance(page.get("content"), dict):
        pagination = page["content"].get("pagination")
    return int((pagination or {}).get("totalPages") or 1)


def cover_key(url):
    """封面压成哈希，JS 侧拼回完整地址。"""
    if not url:
        return ""
    marker = "/novel-pic/"
    if marker in url and "~tplv-" in url:
        return url.split(marker, 1)[1].split("~tplv-", 1)[0]
    return url


def add(items, row):
    sid = str(row.get("series_id") or row.get("id") or "")
    name = (row.get("series_name") or row.get("title") or "").strip()
    if not sid or not name:
        return
    if sid in items:
        return
    items[sid] = [sid, name, cover_key(row.get("series_cover") or row.get("cover") or ""),
                  (row.get("episode_right_text") or "").strip()]


def crawl_category(items, source):
    data = page_of(router_data(get(BASE + source)))
    pages = min(pages_of(data), MAX_PAGES)
    print(f"{source}: {pages} 页")
    count = 0
    for page in range(1, pages + 1):
        url = BASE + source + ("" if page == 1 else f"?page={page}")
        try:
            body = page_of(router_data(get(url)))
        except Exception as error:
            print(f"  第{page}页失败：{error}")
            continue
        rows = list_of(body)
        if not rows and page > 1:
            break
        for row in rows:
            add(items, row)
            count += 1
        time.sleep(0.1)
    print(f"  本条累计 {len(items)} 条（本次 {count} 行）")


def crawl_board(items, board):
    pages = 0
    for page in range(1, 6):
        url = BASE + "/rank/" + board + ("" if page == 1 else f"?page={page}")
        try:
            rows = list_of(page_of(router_data(get(url))))
        except Exception as error:
            print(f"  榜单 {board} 第{page}页失败：{error}")
            break
        if not rows:
            break
        for row in rows:
            add(items, row)
        pages += 1
    print(f"榜 {board}: {pages} 页，累计 {len(items)} 条")


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "hongguo-index.json"
    items = {}
    for source in CATEGORIES:
        crawl_category(items, source)
    for source in ["/category?tab=2", "/category/real-drama?tab=2",
                   "/category/comic-drama?tab=2", "/category/ai-drama?tab=2"]:
        try:
            crawl_category(items, source)
        except Exception as error:
            print(f"{source} 失败：{error}")
    for board in BOARDS:
        crawl_board(items, board)

    rows = sorted(items.values(), key=lambda item: item[1])
    payload = {
        "v": 1,
        "built": time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime()),
        "cover_base": "https://p3-novel.byteimg.com/novel-pic/",
        "cover_tail": "~tplv-shrink:640:0.image",
        "count": len(rows),
        "items": rows,
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with open(out, "w", encoding="utf-8") as handle:
        handle.write(text)
    print(f"写入 {out}：{len(rows)} 条 / {len(text.encode('utf-8'))} 字节")


if __name__ == "__main__":
    main()
