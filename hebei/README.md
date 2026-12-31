# 河北内网源自动采集（hebei_source.py）

自动把社区维护的**河北 IPTV 内网源**（联通/电信组播地址、udpxy / rtp2httpd 代理）聚合、清洗、去重，
输出播放器可直接订阅的 `hebei_inner.txt` 和 `hebei_inner.m3u`，每天由 GitHub Actions 自动更新。

## 输出

| 文件 | 说明 |
|---|---|
| `hebei_inner.txt` | 分组 txt：`河北本地,#genre#` + `频道名,地址`，nTv / DIYP / tvbox 通用 |
| `hebei_inner.m3u` | m3u 播放列表，带 `group-title`，适合 VLC / Kodi / 各类 web 播放器 |
| `hebei_report.json` | 本次采集统计：每个源抓到多少条、去重后多少频道、验证通过多少 |

分组顺序固定为：`河北本地 → 央视频道 → 卫视频道 → 教育频道 → 其他频道`，
河北卫视置顶，河北本地频道按「河北 → 石家庄 → 唐山 → 秦皇岛 → 邯郸 → 邢台 → 保定 → 张家口 → 承德 → 沧州 → 廊坊 → 衡水」的城市顺序排列。

## 用法

```bash
pip install requests

# 直接采集（默认读 hebei/sources.txt，输出到当前目录）
python3 hebei/hebei_source.py

# 顺带做可用性检测：能拉到 TS 流的地址排到前面（需要能访问这些代理）
python3 hebei/hebei_source.py --verify --workers 32

# 指定输出目录 / 源清单
python3 hebei/hebei_source.py --sources hebei/sources.txt --out-dir .
```

常用参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--sources` | `hebei/sources.txt` | 源清单，一行一个 URL，`#` 为注释 |
| `--out-dir` | `.` | 输出目录 |
| `--verify` | 关 | 拉流可用性检测（组播地址无法远程验证，自动跳过） |
| `--workers` | 32 | 检测并发数 |
| `--timeout` / `--probe-timeout` | 15 / 5 | 下载 / 检测超时秒数 |
| `--max-per-channel` | 3 | 同名频道最多保留几个备用地址 |
| `--keep-private` | 关 | 保留指向他人局域网（192.168.x / 10.x / 172.16.x）的地址 |

## 加自己的源

编辑 `hebei/sources.txt`，追加一行即可，支持三种格式混用：

```
# txt：#genre# 分组或直接 频道名,地址
http://192.168.50.1:4022/hebei.txt
# m3u
https://example.com/hebei.m3u
# 单个 udpxy / rtp2httpd 地址台账也行
```

脚本会自动识别 `#genre#` 分组、`#EXTINF` 条目、markdown 列表（`- 频道名,地址`）、全角逗号，
并统一频道名（`中央13新闻`→`CCTV13`、`CCTV-1综合`→`CCTV1`、去掉「高清/标清/HD/频道」等后缀）。

## 自动更新

`.github/workflows/hebei-source.yml` 每天 UTC 20:17（北京时间 04:17）跑一次，
也支持在 Actions 页面手动触发；有变化才提交，改动只涉及三个输出文件。

## 说明与限制

- 组播地址（`rtp://` `udp://` `igmp://`）**只能在对应运营商的内网里访问**，公网抓到的只是地址台账；
  要在家里看，需要运营商宽带 + 光猫桥接 + 内网 iGMP 代理（udpxy、rtp2httpd、msd_lite 等）转单播。
- 公开源的地址会失效、会变动，脚本的价值是**每天自动同步最新台账**，不保证每条都能播。
- 本仓库只做地址聚合，不托管任何视频内容；请仅播放你有权访问的频道。
