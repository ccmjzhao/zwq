# 河北内网源自动采集（hebei_source.py）

自动把社区维护的**河北 IPTV 内网源**（移动 / 联通 / 电信 组播地址、udpxy / rtp2httpd 代理）
聚合、清洗、去重，按运营商拆表输出，播放器可直接订阅，每天由 GitHub Actions 自动更新。

## 输出

| 文件 | 说明 |
|---|---|
| `hebei_inner.txt` / `.m3u` | 三网汇总总表 |
| `hebei_inner_mobile.txt` / `.m3u` | **河北移动**（组播网段 `239.255.x.x`） |
| `hebei_inner_unicom.txt` / `.m3u` | 河北联通（`239.253.x.x`） |
| `hebei_inner_telecom.txt` / `.m3u` | 河北电信（`239.254.x.x`） |
| `hebei_report.json` | 采集统计：每个源抓到多少条、各运营商多少频道 |
| `hebei_speed.json` | 测速明细：每个 http 地址的实测 Mbps / KB/s（开了 `--speed` 才有） |

家里装哪家宽带就订阅哪份，分表里不会混进别家运营商用不了的地址；`hebei_inner.txt` 是全量合并版。

分组顺序固定：`河北本地 → 央视频道 → 卫视频道 → 教育频道 → 其他频道`。河北卫视置顶，
河北本地频道按「河北 → 石家庄 → 唐山 → 秦皇岛 → 邯郸 → 邢台 → 保定 → 张家口 → 承德 → 沧州 → 廊坊 → 衡水」排序。

## 用法

```bash
pip install requests

python3 hebei/hebei_source.py                    # 采集，输出到当前目录
python3 hebei/hebei_source.py --verify           # 顺带拉流检测，可用地址排前面
python3 hebei/hebei_source.py --sources hebei/sources.txt --out-dir .
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--sources` | `hebei/sources.txt` | 源清单文件 |
| `--out-dir` | `.` | 输出目录 |
| `--verify` | 关 | 拉流可用性检测（组播地址无法远程验证，自动跳过） |
| `--workers` | 32 | 检测并发数 |
| `--timeout` / `--probe-timeout` | 15 / 5 | 下载 / 检测超时 |
| `--max-per-channel` | 4 | 同名频道最多保留几个备用地址 |
| `--extra` | `hebei/extra.txt` | 本地补充源（OTT 单播、自建 udpxy 地址） |
| `--speed-extra` | 关 | 对本地补充源也测速（默认跳过，内网地址公网测不了） |
| `--sort` | `name` | `name`＝按频道名拼音序（默认）；`rank`＝河北卫视/河北各市/CCTV 台号置前 |
| `--keep-private` | 关 | 保留指向他人局域网（192.168.x / 10.x / 172.16.x）的地址 |
| `--speed` | 关 | 开启测速并按阈值过滤 |
| `--min-speed` | 1 | 阈值，配合 `--speed-unit` 使用 |
| `--speed-unit` | `Mbps` | `Mbps`＝码率（1M≈125KB/s）；`MBps`＝下载速度（1M≈8Mbit/s） |
| `--sample-sec` | 3 | 每个地址采样秒数，越长越准越慢 |
| `--drop-untested` | 关 | 连组播地址一起丢（默认保留，组播无法远程测速） |

## 排序规则

默认 `--sort name`：每个分组内部按频道名**拼音序**排列，数字按数值比较（`CCTV2` 在 `CCTV10` 前面），
同名频道按地址优先级排（公网 https/http 代理在前，组播在后）。装 `pypinyin` 才是标准拼音序，
没装则退化为按字符编码排序；想恢复“河北卫视置顶、河北各市、CCTV 台号”的老顺序用 `--sort rank`。

分组顺序固定为：`央视频道` → `卫视频道` → `河北本地` → `教育频道` → `其他频道`，不随名称变化。

## 测速过滤

```bash
# 只保留实测 ≥1Mbps 的源（≈125KB/s），组播地址保留
python3 hebei/hebei_source.py --speed --min-speed 1 --workers 64 --sample-sec 2

# 只保留 ≥1MB/s（≈8Mbit/s）的源
python3 hebei/hebei_source.py --speed --min-speed 1 --speed-unit MBps

# 连组播也一起删，只要实测能跑的
python3 hebei/hebei_source.py --speed --min-speed 1 --drop-untested
```

规则：

- 每个 `http(s)` 地址拉流采样 `--sample-sec` 秒，按 `字节数×8÷耗时` 折算 Mbps，低于阈值直接剔除；
- 连不上、超时、非 200 的地址 Mbps 记 0，同样剔除（本来就播不了）；
- `rtp://` `udp://` `igmp://` `rtsp://` 只能在运营商内网解码，公网测不了，默认**原样保留**，要清掉加 `--drop-untested`；
- 结果明细写进 `hebei_speed.json`，方便回看哪个源跑多快。

## 加源 / 换运营商

编辑 `hebei/sources.txt`，用 `[provider:移动]` 这种行给下面的源打标签：

```
[provider:移动]
https://raw.githubusercontent.com/xxx/hebei-mobile.txt

[provider:联通]
http://192.168.50.1:4022/hebei.txt

# 不打标签的源只进总表
https://example.com/hebei.m3u
```

脚本自动识别 `#genre#` 分组、`#EXTINF` 条目、markdown 列表（`- 频道名,地址`）、全角逗号，
并统一频道名（`中央13新闻`→`CCTV13`、`CCTV-1综合`→`CCTV1`，去掉「高清/标清/HD/频道」等后缀），
同名频道跨运营商合并去重。

## 运营商内网单播源（OTT / udpxy）

公开仓库里的源基本只有“裸组播”，像河北移动 OTT 那种 `http://hbgslbserv.taipan.jda.bcs.ottcn.com:6060/.../1.m3u8` 的单播地址
不会出现在别人清单里（只在运营商网内可访问，公网访问直接 503），所以需要自己登记。两种登记位置：

**1. 手填 `hebei/extra.txt`（一行一个，适合少量/临时地址）**

```
#provider:移动
CCTV1,http://hbgslbserv.taipan.jda.bcs.ottcn.com:6060/030000001001/cctv-1/1.m3u8?channel-id=ystenlive&Contentid=cctv-1&livemode=1
CCTV2,http://hbgslbserv.taipan.jda.bcs.ottcn.com:6060/030000001001/cctv-2/1.m3u8?channel-id=ystenlive&Contentid=cctv-2&livemode=1
```

**2. 在 `sources.txt` 里开 `[ott:运营商]` 模板（适合成批频道，只维护 id）**

```
[ott:移动]
base = http://hbgslbserv.taipan.jda.bcs.ottcn.com:6060/030000001001/{id}/1.m3u8?channel-id=ystenlive&Contentid={id}&livemode=1
CCTV1 = cctv-1
CCTV2 = cctv-2
```

`base` 里的 `{id}` 会被下面每行的值替换，前缀换了只改 `base` 一行。

这两处的地址**默认不做外网测速、原样进表**（公网连不上不代表你家网络里播不了）。
要验证哪些 id 真能播、顺便剔掉无效的，在自己网络上跑：

```bash
python3 hebei/hebei_source.py --speed --speed-extra --out-dir .
```

## 自动更新

`.github/workflows/hebei-source.yml` 每天 UTC 20:17（北京 04:17）运行，默认带测速（阈值 1Mbps）；
在 Actions 页手动触发时可以填 `min_speed`：填 `0` 表示本次不测速、保留全部台账，填其他数字即自定义阈值。
有变化才提交，只改动输出文件。

## 说明与限制

- 组播地址（`rtp://` `udp://` `igmp://`）**只能在对应运营商内网访问**，脚本抓的是地址台账；
  要在家播放需要该运营商宽带 + 光猫桥接 + 内网 iGMP 代理（udpxy / rtp2httpd / msd_lite）转单播。
- 移动的台账基本是裸 `rtp://` 地址，没有公网代理，必须自己有内网转单播服务；
  联通/电信的台账里则常带别人搭好的公网 udpxy 代理，能不能用要实测。
- 公开源地址会失效、会变动，脚本价值在于**每天自动同步最新台账**，不保证每条都能播。
- 本仓库只做地址聚合，不托管任何视频内容；请仅播放你有权访问的频道。
