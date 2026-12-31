#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
河北内网源自动采集脚本
======================

把公开维护的河北 IPTV 内网源（联通/电信组播、udpxy/rtp2httpd 代理）自动聚合、清洗、
去重，输出 nTv / tvbox / DIYP 等播放器可直接订阅的 txt 与 m3u 列表。

用法：
    python3 hebei/hebei_source.py                        # 采集并输出到当前目录
    python3 hebei/hebei_source.py --verify               # 额外做拉流可用性检测（需能访问代理）
    python3 hebei/hebei_source.py --out-dir . --verify --workers 32
    python3 hebei/hebei_source.py --sources hebei/sources.txt

输出：
    hebei_inner.txt    分组 txt（频道名,地址），nTv 订阅地址直接填这个文件
    hebei_inner.m3u    m3u 播放列表，带 group-title
    hebei_report.json  本次采集统计（每个源抓到多少条、去重后多少条）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

try:
    import requests
except ImportError:
    sys.exit("缺少依赖，请先执行：pip install requests")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 可播放/可识别的地址前缀
PLAYABLE_PREFIX = ("http://", "https://", "rtp://", "udp://", "igmp://", "rtsp://")

# 河北本地频道关键字（用于分组优先展示）
HEBEI_CITIES = ("河北", "石家庄", "唐山", "秦皇岛", "邯郸", "邢台", "保定", "张家口",
                "承德", "沧州", "廊坊", "衡水", "雄安", "定州", "辛集", "涿州", "三河")

# 频道名归一化：此处为精确替换表，顺序有讲究（先长后短）
NAME_RULES = [
    ("中央", "CCTV"), ("CCTV-", "CCTV"), ("CCTV ", "CCTV"),
    ("高清", ""), ("超高清", "4K"), ("标清", ""), ("蓝光", ""),
    ("HD", ""), ("SD", ""), ("频道", ""),
    ("PLUS", "+"), ("plus", "+"), ("＋", "+"),
    ("（", "("), ("）", ")"), ("(", ""), (")", ""),
    (" ", ""), ("　", ""), ("-", ""), ("_", ""),
    ("CCTV1综合", "CCTV1"), ("CCTV2财经", "CCTV2"), ("CCTV3综艺", "CCTV3"),
    ("CCTV4国际", "CCTV4"), ("CCTV4中文国际", "CCTV4"), ("CCTV5体育", "CCTV5"),
    ("CCTV5+体育赛事", "CCTV5+"), ("CCTV5+体育赛视", "CCTV5+"),
    ("CCTV6电影", "CCTV6"), ("CCTV7军事", "CCTV7"), ("CCTV7军农", "CCTV7"),
    ("CCTV7国防军事", "CCTV7"), ("CCTV8电视剧", "CCTV8"),
    ("CCTV9记录", "CCTV9"), ("CCTV9纪录", "CCTV9"),
    ("CCTV10科教", "CCTV10"), ("CCTV11戏曲", "CCTV11"),
    ("CCTV12社会与法", "CCTV12"), ("CCTV13新闻", "CCTV13"), ("CCTV新闻", "CCTV13"),
    ("CCTV14少儿", "CCTV14"), ("CCTV15音乐", "CCTV15"),
    ("CCTV16奥林匹克", "CCTV16"), ("CCTV17农业农村", "CCTV17"),
]

GENRE_RE = re.compile(r"^#*\s*(?P<name>[^,，]+?)\s*[，,]\s*#genre#\s*$", re.I)
LINE_RE = re.compile(r"^(?P<name>[^,，]+?)\s*[，,]\s*(?P<url>(?:https?|rtp|udp|igmp|rtsp)://\S+)$", re.I)
EXTINF_RE = re.compile(r'^#EXTINF:.*?(?:tvg-name="(?P<tvg>[^"]*)")?.*?,(?P<name>.*)$', re.I)


def log(msg: str) -> None:
    print(msg, flush=True)


def fetch(url: str, timeout: float = 15.0) -> str | None:
    """下载一个源文件，失败返回 None（不中断整体流程）。"""
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": UA})
        if resp.status_code != 200:
            log(f"  ! {resp.status_code}  {url}")
            return None
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text
    except Exception as exc:  # noqa: BLE001
        log(f"  ! 抓取失败 {type(exc).__name__}: {url}")
        return None


def normalize(name: str) -> str:
    name = name.strip()
    for old, new in NAME_RULES:
        name = name.replace(old, new)
    name = name.strip("-—_ ")
    return name


def parse_text(text: str):
    """解析 txt / 类 m3u 文本，返回 [(group, name, url), ...]。"""
    rows = []
    group = ""
    pending_extinf = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("---") or line.startswith("//"):
            continue

        m = GENRE_RE.match(line)
        if m:
            group = m.group("name").strip().lstrip("#").strip()
            continue

        if line.upper().startswith("#EXTINF"):
            pending_extinf = EXTINF_RE.match(line)
            continue

        if pending_extinf is not None:
            if line.lower().startswith(PLAYABLE_PREFIX):
                nm = (pending_extinf.group("tvg") or pending_extinf.group("name") or "").strip()
                rows.append((group, nm, line))
                pending_extinf = None
                continue
            pending_extinf = None

        line = re.sub(r"^[-*+]\s*", "", line)  # 去掉 markdown 列表符号
        if line.lower().startswith(PLAYABLE_PREFIX):
            continue
        m = LINE_RE.match(line)
        if m:
            rows.append((group, m.group("name"), m.group("url").strip()))
    return rows


def classify(name: str) -> str:
    if name.upper().startswith(("CCTV", "CGTN")):
        return "央视频道"
    if name.endswith("卫视") or "卫视" in name:
        return "卫视频道"
    if any(city in name for city in HEBEI_CITIES):
        return "河北本地"
    if name.startswith("CETV") or "教育" in name:
        return "教育频道"
    return "其他频道"


def is_multicast(url: str) -> bool:
    return url.lower().startswith(("rtp://", "udp://", "igmp://", "rtsp://"))


PRIVATE_RE = re.compile(r"://(?:10\.|127\.|169\.254\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)")


def is_private_host(url: str) -> bool:
    """指向别人家局域网（192.168/10/172.16 等）的地址，对其他人无意义。"""
    return bool(PRIVATE_RE.search(url))


def url_rank(url: str) -> int:
    """排序权重：公网 http 代理最容易直接用，组播/内网直连次之。"""
    low = url.lower()
    if low.startswith("https://"):
        return 0
    if low.startswith("http://"):
        return 1
    if low.startswith(("rtp://", "udp://")):
        return 2
    return 3  # igmp:// / rtsp://


def channel_rank(name: str) -> tuple:
    """频道排序：河北卫视置顶，河北本地按城市顺序，央视按台号，其余按名称。"""
    if name.startswith("河北卫视"):
        return (-1, 0, name)
    for idx, city in enumerate(HEBEI_CITIES):
        if city in name:
            return (idx, len(name), name)
    cctv = re.match(r"^CCTV(\d+)", name)
    if cctv:
        return (100, int(cctv.group(1)), name)
    return (200, len(name), name)


def probe(url: str, timeout: float = 5.0) -> bool:
    """粗粒度可用性检测：http(s) 代理地址尝试读 4KB，TS 流看 0x47 同步字节。"""
    if is_multicast(url):
        return False  # 组播地址只能在运营商内网验证，跳过
    try:
        with requests.get(url, timeout=timeout, stream=True, headers={"User-Agent": UA}) as resp:
            if resp.status_code not in (200, 206):
                return False
            head = b""
            for chunk in resp.iter_content(1024):
                head += chunk
                if len(head) >= 4096:
                    break
            if b"#EXTM3U" in head:
                return True
            return b"\x47" in head[:2048]  # MPEG-TS 包同步字节
    except Exception:  # noqa: BLE001
        return False


def load_source_list(path: str) -> list[str]:
    urls = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            urls.append(line)
    return urls


def main() -> int:
    ap = argparse.ArgumentParser(description="河北内网源自动采集")
    ap.add_argument("--sources", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.txt"),
                    help="源地址清单文件，一行一个 URL")
    ap.add_argument("--out-dir", default=".", help="输出目录，默认当前目录")
    ap.add_argument("--verify", action="store_true", help="做拉流可用性检测（需要能访问代理地址）")
    ap.add_argument("--timeout", type=float, default=15.0, help="下载超时秒数")
    ap.add_argument("--probe-timeout", type=float, default=5.0, help="检测超时秒数")
    ap.add_argument("--workers", type=int, default=32, help="并发检测线程数")
    ap.add_argument("--max-per-channel", type=int, default=3, help="同名频道最多保留几个备用地址")
    ap.add_argument("--keep-multicast", action="store_true", default=True,
                    help="保留 rtp/udp/igmp 原始组播地址（默认保留）")
    ap.add_argument("--keep-private", action="store_true",
                    help="保留指向他人局域网(192.168/10.x/172.16.x)的地址，默认剔除")
    args = ap.parse_args()

    src_list = load_source_list(args.sources)
    if not src_list:
        log(f"源清单为空：{args.sources}")
        return 1
    log(f"共 {len(src_list)} 个源，开始抓取……")

    report = {"generated_at": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S"),
              "sources": [], "raw_entries": 0, "channels": 0}
    merged: dict[str, dict] = {}   # 规范化频道名 -> {"display": 原始名, "urls": [...]}

    for url in src_list:
        log(f"- {url}")
        text = fetch(url, args.timeout)
        rows = parse_text(text) if text else []
        report["sources"].append({"url": url, "status": "ok" if text else "failed", "entries": len(rows)})
        report["raw_entries"] += len(rows)
        for group, name, addr in rows:
            clean = normalize(name)
            if not clean or len(clean) > 40:
                continue
            if not args.keep_multicast and is_multicast(addr):
                continue
            if not args.keep_private and is_private_host(addr):
                continue
            slot = merged.setdefault(clean, {"display": clean, "urls": [], "source_group": group})
            if addr not in slot["urls"]:
                slot["urls"].append(addr)

    log(f"去重前 {report['raw_entries']} 条，合并后 {len(merged)} 个频道")

    # 可选：可用性检测，把可用地址排到前面
    if args.verify:
        todo = [(name, addr) for name, slot in merged.items() for addr in slot["urls"] if not is_multicast(addr)]
        log(f"检测 {len(todo)} 个 http 代理地址（并发 {args.workers}）……")
        ok = set()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for (name, addr), alive in zip(todo, pool.map(lambda p: probe(p[1], args.probe_timeout), todo)):
                if alive:
                    ok.add((name, addr))
        if ok:
            for name, slot in merged.items():
                slot["urls"].sort(key=lambda a: ((name, a) not in ok, url_rank(a)))
            verified = len(ok)
        else:
            verified = 0
        report["verified"] = verified
        log(f"  → 可用 {verified} 个")

    # 组织输出：分组 -> 频道列表
    order = ["河北本地", "央视频道", "卫视频道", "教育频道", "其他频道"]
    grouped: dict[str, list[tuple[str, str]]] = {g: [] for g in order}
    for name, slot in merged.items():
        urls = sorted(slot["urls"], key=url_rank)[: args.max_per_channel]
        for addr in urls:
            grouped[classify(name)].append((name, addr))
    for g in grouped:
        grouped[g].sort(key=lambda x: (channel_rank(x[0]), url_rank(x[1])))

    os.makedirs(args.out_dir, exist_ok=True)
    txt_path = os.path.join(args.out_dir, "hebei_inner.txt")
    m3u_path = os.path.join(args.out_dir, "hebei_inner.m3u")
    json_path = os.path.join(args.out_dir, "hebei_report.json")

    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write(f"# 河北内网源 · 自动采集于 {report['generated_at']}\n")
        fh.write(f"# 源 {len(src_list)} 个 / 频道 {len(merged)} 个\n")
        for g in order:
            if not grouped[g]:
                continue
            fh.write(f"{g},#genre#\n")
            for name, addr in grouped[g]:
                fh.write(f"{name},{addr}\n")

    with open(m3u_path, "w", encoding="utf-8") as fh:
        fh.write("#EXTM3U\n")
        for g in order:
            for name, addr in grouped[g]:
                fh.write(f'#EXTINF:-1 tvg-name="{name}" group-title="{g}",{name}\n{addr}\n')

    report["channels"] = len(merged)
    report["output"] = {"txt": txt_path, "m3u": m3u_path}
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    total = sum(len(v) for v in grouped.values())
    log(f"完成：{len(merged)} 个频道 / {total} 条地址 -> {txt_path}, {m3u_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
