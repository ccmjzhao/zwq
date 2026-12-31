#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
河北内网源自动采集脚本
======================

把公开维护的河北 IPTV 内网源（移动/联通/电信 组播地址、udpxy / rtp2httpd 代理）
自动聚合、清洗、去重，输出 nTv / tvbox / DIYP 等播放器可直接订阅的 txt 与 m3u。

输出按运营商拆分：总表 hebei_inner.txt / hebei_inner.m3u，
另加 hebei_inner_mobile.txt、hebei_inner_unicom.txt、hebei_inner_telecom.txt
（只有清单里配了对应运营商源时才会生成，家里装的哪家宽带就用哪份）。

用法：
    python3 hebei/hebei_source.py                        # 采集并输出到当前目录
    python3 hebei/hebei_source.py --verify               # 额外做拉流可用性检测
    python3 hebei/hebei_source.py --out-dir . --verify --workers 32
    python3 hebei/hebei_source.py --sources hebei/sources.txt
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

# 可识别的地址前缀
PLAYABLE_PREFIX = ("http://", "https://", "rtp://", "udp://", "igmp://", "rtsp://")

# 运营商 -> 输出文件名后缀
PROVIDER_SLUG = {"移动": "mobile", "联通": "unicom", "电信": "telecom", "广电": "cable"}

# 河北本地频道关键字（用于分组优先展示）
HEBEI_CITIES = ("河北", "石家庄", "唐山", "秦皇岛", "邯郸", "邢台", "保定", "张家口",
                "承德", "沧州", "廊坊", "衡水", "雄安", "定州", "辛集", "涿州", "三河")

# 频道名归一化替换表（顺序有讲究：先长后短）
NAME_RULES = [
    ("中央", "CCTV"), ("CCTV-", "CCTV"), ("CCTV ", "CCTV"),
    ("超高清", "4K"), ("高清", ""), ("标清", ""), ("蓝光", ""),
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
PROVIDER_RE = re.compile(r"^\[provider[:：]\s*(?P<name>[^\]]+)\]\s*$", re.I)
OTT_RE = re.compile(r"^\[ott[:：]\s*(?P<name>[^\]]+)\]\s*$", re.I)
PRIVATE_RE = re.compile(r"://(?:10\.|127\.|169\.254\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)")

ORDER = ["央视频道", "卫视频道", "河北本地", "教育频道", "其他频道"]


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
    return name.strip("-—_ ")


def parse_text(text: str):
    """解析 txt / m3u 文本，返回 [(group, name, url), ...]。"""
    rows = []
    group = ""
    pending = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("---") or line.startswith("//"):
            continue

        m = GENRE_RE.match(line)
        if m:
            group = m.group("name").strip().lstrip("#").strip()
            continue

        if line.upper().startswith("#EXTINF"):
            pending = EXTINF_RE.match(line)
            continue

        if pending is not None:
            if line.lower().startswith(PLAYABLE_PREFIX):
                nm = (pending.group("tvg") or pending.group("name") or "").strip()
                rows.append((group, nm, line))
                pending = None
                continue
            pending = None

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
    if "卫视" in name:
        return "卫视频道"
    if any(city in name for city in HEBEI_CITIES):
        return "河北本地"
    if name.startswith("CETV") or "教育" in name:
        return "教育频道"
    return "其他频道"


def is_multicast(url: str) -> bool:
    return url.lower().startswith(("rtp://", "udp://", "igmp://", "rtsp://"))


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


try:  # 有 pypinyin 就按拼音排，没有则退回按字符排
    from pypinyin import lazy_pinyin as _lazy_pinyin
except ImportError:  # pragma: no cover
    _lazy_pinyin = None


def pinyin_key(name: str) -> str:
    """频道名的排序键：中文转拼音、去掉符号空格、统一小写。"""
    text = re.sub(r"[·・\s\-—_()（）]+", "", name)
    if _lazy_pinyin is not None:
        return "".join(_lazy_pinyin(text)).lower()
    return text.lower()


def name_key(name: str) -> list:
    """按名称自然排序：字母拼音序，数字按数值比较（CCTV2 排在 CCTV10 前面）。"""
    parts = [p for p in re.split(r"(\d+)", pinyin_key(name)) if p]
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in parts]


def channel_rank(name: str) -> tuple:
    """旧排序：河北卫视置顶，河北本地按城市顺序，央视按台号，其余按名称。"""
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


def measure(url: str, sample_sec: float = 3.0, timeout: float = 6.0) -> tuple[float, float]:
    """测速：拉流采样 sample_sec 秒，返回 (Mbps, KB/s)。连不上返回 (0, 0)。"""
    start = time.monotonic()
    got = 0
    try:
        with requests.get(url, timeout=timeout, stream=True, headers={"User-Agent": UA}) as resp:
            if resp.status_code not in (200, 206):
                return 0.0, 0.0
            for chunk in resp.iter_content(64 * 1024):
                got += len(chunk)
                if time.monotonic() - start >= sample_sec:
                    break
    except Exception:  # noqa: BLE001
        return 0.0, 0.0
    dur = max(time.monotonic() - start, 1e-3)
    return got * 8 / dur / 1e6, got / dur / 1024


def load_source_list(path: str) -> tuple[list[tuple[str, str]], list[tuple[str, str, str]]]:
    """读取源清单，返回 ([(url, provider)], [(provider, 频道名, url)])。

    支持三种段落：
      [provider:移动]  之后的每行是一个源文件 URL，打上运营商标签
      [ott:移动]       运营商内网 OTT/单播模板段，用 base = ...{id}... 加 "频道名 = id"
      # 注释           忽略
    """
    items: list[tuple[str, str]] = []
    ott: list[tuple[str, str, str]] = []
    provider = ""
    mode = "url"
    base = ""
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = PROVIDER_RE.match(line)
            if m:
                provider = m.group("name").strip()
                mode, base = "url", ""
                continue
            m = OTT_RE.match(line)
            if m:
                provider = m.group("name").strip()
                mode, base = "ott", ""
                continue
            if mode == "ott":
                if "=" not in line:
                    continue
                key, val = (s.strip() for s in line.split("=", 1))
                if key in ("base", "BASE", "模板"):
                    base = val
                    continue
                if not val:
                    continue
                url = val if val.startswith(("http://", "https://", "rtp://", "udp://",
                                             "igmp://", "rtsp://")) else base.replace("{id}", val)
                if url and "{id}" not in url:
                    ott.append((provider, key, url))
                continue
            items.append((line, provider))
    return items, ott


def load_extra(path: str) -> list[tuple[str, str, str]]:
    """读取本地补充源（内网单播/自建 udpxy），返回 [(provider, 频道名, url)]。

    格式就是普通 IPTV 文本：`频道名,地址`，可用 `#provider:移动` 给后面的条目打运营商标签。
    """
    if not path or not os.path.exists(path):
        return []
    rows: list[tuple[str, str, str]] = []
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    provider = ""
    chunk: list[str] = []
    chunks: list[tuple[str, list[str]]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#provider"):
            if chunk:
                chunks.append((provider, chunk))
                chunk = []
            provider = line.split(":", 1)[-1].split("：", 1)[-1].strip()
            continue
        if line.startswith("#"):
            continue  # 注释行（含被注释掉的示例）直接跳过
        chunk.append(raw)
    if chunk:
        chunks.append((provider, chunk))
    for prov, lines in chunks:
        for _g, name, addr in parse_text("\n".join(lines)):
            clean = normalize(name)
            if clean:
                rows.append((prov, clean, addr))
    return rows


def build_grouped(merged: dict, provider: str | None, max_per_channel: int,
                  sort_mode: str = "name") -> dict[str, list[tuple[str, str]]]:
    """按运营商（None = 全部）组织分组列表。"""
    grouped: dict[str, list[tuple[str, str]]] = {g: [] for g in ORDER}
    for name, slot in merged.items():
        entries = [(p, a) for p, lst in slot["urls"].items() for a in lst]
        entries.sort(key=lambda pa: url_rank(pa[1]))
        if provider is not None:
            entries = [(p, a) for p, a in entries if p == provider]
        for _p, addr in entries[:max_per_channel]:
            grouped[classify(name)].append((name, addr))
    for g in grouped:
        if sort_mode == "rank":
            grouped[g].sort(key=lambda x: (channel_rank(x[0]), url_rank(x[1])))
        else:  # 按名称排序，同名频道内按地址优先级
            grouped[g].sort(key=lambda x: (name_key(x[0]), url_rank(x[1])))
    return grouped


def write_lists(out_dir: str, stem: str, grouped: dict, title: str) -> tuple[str, str] | None:
    """写出一份 txt + m3u，返回路径；没有内容时返回 None。"""
    total = sum(len(v) for v in grouped.values())
    if not total:
        return None
    txt_path = os.path.join(out_dir, f"{stem}.txt")
    m3u_path = os.path.join(out_dir, f"{stem}.m3u")
    channels = {n for g in grouped.values() for n, _ in g}

    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write(f"# {title}\n")
        fh.write(f"# 频道 {len(channels)} 个 / 地址 {total} 条\n")
        for g in ORDER:
            if not grouped[g]:
                continue
            fh.write(f"{g},#genre#\n")
            for name, addr in grouped[g]:
                fh.write(f"{name},{addr}\n")

    with open(m3u_path, "w", encoding="utf-8") as fh:
        fh.write("#EXTM3U\n")
        for g in ORDER:
            for name, addr in grouped[g]:
                fh.write(f'#EXTINF:-1 tvg-name="{name}" group-title="{g}",{name}\n{addr}\n')
    return txt_path, m3u_path


def main() -> int:
    ap = argparse.ArgumentParser(description="河北内网源自动采集（移动/联通/电信）")
    ap.add_argument("--sources", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.txt"),
                    help="源地址清单文件，一行一个 URL，可用 [provider:移动] 打标签")
    ap.add_argument("--out-dir", default=".", help="输出目录，默认当前目录")
    ap.add_argument("--verify", action="store_true", help="做拉流可用性检测（需要能访问代理地址）")
    ap.add_argument("--timeout", type=float, default=15.0, help="下载超时秒数")
    ap.add_argument("--probe-timeout", type=float, default=5.0, help="检测超时秒数")
    ap.add_argument("--workers", type=int, default=32, help="并发检测线程数")
    ap.add_argument("--speed", action="store_true", help="测速并按 --min-speed 过滤，只保留够快的源")
    ap.add_argument("--min-speed", type=float, default=1.0, help="测速阈值，默认 1")
    ap.add_argument("--speed-unit", choices=["Mbps", "MBps"], default="Mbps",
                    help="阈值单位：Mbps=码率 1Mbit/s（1M≈125KB/s），MBps=下载速度 1MB/s（≈8Mbit/s）")
    ap.add_argument("--sample-sec", type=float, default=3.0, help="每个地址测速采样秒数")
    ap.add_argument("--drop-untested", action="store_true",
                    help="把无法测速的组播地址也一并丢弃（默认保留）")
    ap.add_argument("--max-per-channel", type=int, default=4, help="同名频道最多保留几个备用地址")
    ap.add_argument("--sort", choices=["name", "rank"], default="name",
                    help="排序方式：name=按频道名称拼音序（默认），rank=河北卫视/城市/CCTV 台号置前")
    ap.add_argument("--extra", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "extra.txt"),
                    help="本地补充源文件（运营商内网单播/自建 udpxy），格式：频道名,地址")
    ap.add_argument("--speed-extra", action="store_true",
                    help="对本地补充源也测速（默认跳过，内网地址公网测不了）")
    ap.add_argument("--keep-multicast", action="store_true", default=True,
                    help="保留 rtp/udp/igmp 原始组播地址（默认保留）")
    ap.add_argument("--keep-private", action="store_true",
                    help="保留指向他人局域网(192.168/10.x/172.16.x)的地址，默认剔除")
    args = ap.parse_args()

    src_list, ott_list = load_source_list(args.sources)
    if not src_list and not ott_list:
        log(f"源清单为空：{args.sources}")
        return 1
    log(f"共 {len(src_list)} 个源，开始抓取……")

    report = {"generated_at": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S"),
              "sources": [], "raw_entries": 0, "channels": 0, "providers": {}}
    # 频道名 -> {"display": 名称, "urls": {运营商: 地址列表}}
    merged: dict[str, dict] = {}

    for url, provider in src_list:
        tag = f"[{provider}] " if provider else ""
        log(f"- {tag}{url}")
        text = fetch(url, args.timeout)
        rows = parse_text(text) if text else []
        report["sources"].append({"url": url, "provider": provider,
                                  "status": "ok" if text else "failed", "entries": len(rows)})
        report["raw_entries"] += len(rows)
        prov_stat = report["providers"].setdefault(provider or "未标注", {"entries": 0, "channels": set()})
        prov_stat["entries"] += len(rows)
        for group, name, addr in rows:
            clean = normalize(name)
            if not clean or len(clean) > 40:
                continue
            if re.search(r"[【】\[\]<>]", clean) or "github.com" in addr:
                continue  # 源文件里的来源标注行
            if not args.keep_multicast and is_multicast(addr):
                continue
            if not args.keep_private and is_private_host(addr):
                continue
            slot = merged.setdefault(clean, {"display": clean, "urls": {}, "source_group": group})
            bucket = slot["urls"].setdefault(provider, [])
            if addr not in bucket:
                bucket.append(addr)

    # 本地补充源：OTT 模板展开 + extra.txt 手填（内网单播 / 自建 udpxy）
    local_addrs: set[str] = set()
    local_rows = list(ott_list) + load_extra(args.extra)
    if local_rows:
        log(f"本地补充源 {len(local_rows)} 条（OTT 模板 {len(ott_list)} 条）")
    for prov, name, addr in local_rows:
        clean = normalize(name)
        if not clean:
            continue
        slot = merged.setdefault(clean, {"display": clean, "urls": {}, "source_group": "本地补充"})
        bucket = slot["urls"].setdefault(prov, [])
        if addr not in bucket:
            bucket.append(addr)
        local_addrs.add(addr)
    if local_rows:
        report["local_entries"] = len(local_rows)

    for slot in merged.values():
        for prov in slot["urls"]:
            report["providers"].setdefault(prov or "未标注", {"entries": 0, "channels": set()})["channels"].add(slot["display"])
    for stat in report["providers"].values():
        stat["channels"] = len(stat["channels"])

    log(f"去重前 {report['raw_entries']} 条，合并后 {len(merged)} 个频道")

    # 可选：测速，只保留达到阈值的源
    speeds: dict[str, dict] = {}
    if args.speed:
        min_mbps = args.min_speed if args.speed_unit == "Mbps" else args.min_speed * 8
        all_addrs = list(dict.fromkeys(
            a for slot in merged.values() for lst in slot["urls"].values() for a in lst))
        testable = [a for a in all_addrs if not is_multicast(a)
                    and (args.speed_extra or a not in local_addrs)]
        log(f"测速 {len(testable)} 个 http 地址（采样 {args.sample_sec:g}s / 并发 {args.workers} / "
            f"阈值 {min_mbps:g}Mbps ≈ {min_mbps * 125:g}KB/s）……")
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results = pool.map(lambda u: measure(u, args.sample_sec, args.probe_timeout), testable)
            for addr, (mbps, kbs) in zip(testable, results):
                speeds[addr] = {"mbps": round(mbps, 2), "kBs": round(kbs, 1)}

        kept_mc = 0
        local_kept = 0
        for name in list(merged):
            slot = merged[name]
            for prov in list(slot["urls"]):
                kept = []
                for addr in slot["urls"][prov]:
                    if is_multicast(addr):
                        if args.drop_untested:
                            continue
                        kept_mc += 1
                        kept.append(addr)
                        continue
                    if addr in local_addrs and not args.speed_extra:
                        kept.append(addr)  # 内网单播地址公网测不了，原样保留
                        local_kept += 1
                        continue
                    if speeds.get(addr, {}).get("mbps", 0.0) >= min_mbps:
                        kept.append(addr)
                if kept:
                    slot["urls"][prov] = kept
                else:
                    del slot["urls"][prov]
            if not slot["urls"]:
                del merged[name]

        passed = sum(1 for v in speeds.values() if v["mbps"] >= min_mbps)
        report["speed"] = {"threshold_mbps": min_mbps, "unit": args.speed_unit,
                           "tested": len(testable), "passed": passed,
                           "unreachable": sum(1 for v in speeds.values() if v["mbps"] <= 0),
                           "kept_multicast": kept_mc, "kept_local": local_kept}
        log(f"  测速通过 {passed}/{len(testable)}，组播地址保留 {kept_mc} 条，"
            f"本地补充源保留 {local_kept} 条，剩余 {len(merged)} 个频道")

    # 可选：可用性检测，把可用地址排到前面
    if args.verify:
        todo = [(name, addr) for name, slot in merged.items()
                for addr in [a for lst in slot["urls"].values() for a in lst] if not is_multicast(addr)]
        log(f"检测 {len(todo)} 个 http 代理地址（并发 {args.workers}）……")
        ok = set()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for (name, addr), alive in zip(todo, pool.map(lambda p: probe(p[1], args.probe_timeout), todo)):
                if alive:
                    ok.add((name, addr))
        for name, slot in merged.items():
            for prov in slot["urls"]:
                slot["urls"][prov].sort(key=lambda a: ((name, a) not in ok, url_rank(a)))
        report["verified"] = len(ok)
        log(f"  → 可用 {len(ok)} 个")

    # 输出：总表 + 各运营商分表
    os.makedirs(args.out_dir, exist_ok=True)
    outputs = {}
    head = datetime.now(timezone(timedelta(hours=8)))

    all_grouped = build_grouped(merged, None, args.max_per_channel, args.sort)
    res = write_lists(args.out_dir, "hebei_inner", all_grouped,
                      f"河北内网源总表 · 采集于 {head:%Y-%m-%d %H:%M}")
    if res:
        outputs["all"] = {"txt": os.path.basename(res[0]), "m3u": os.path.basename(res[1])}

    for prov in ("移动", "联通", "电信", "广电"):
        if not any(prov in slot["urls"] for slot in merged.values()):
            continue
        grouped = build_grouped(merged, prov, args.max_per_channel, args.sort)
        slug = PROVIDER_SLUG.get(prov, prov)
        res = write_lists(args.out_dir, f"hebei_inner_{slug}", grouped,
                          f"河北{prov}内网源 · 采集于 {head:%Y-%m-%d %H:%M}")
        if res:
            outputs[prov] = {"txt": os.path.basename(res[0]), "m3u": os.path.basename(res[1])}

    report["channels"] = len(merged)
    report["output"] = outputs
    if speeds:
        speed_path = os.path.join(args.out_dir, "hebei_speed.json")
        with open(speed_path, "w", encoding="utf-8") as fh:
            json.dump(speeds, fh, ensure_ascii=False, indent=2)
        log(f"  测速明细：{speed_path}")
    json_path = os.path.join(args.out_dir, "hebei_report.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    for key, files in outputs.items():
        log(f"  {key}: {files['txt']} / {files['m3u']}")
    log(f"完成：{len(merged)} 个频道")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
