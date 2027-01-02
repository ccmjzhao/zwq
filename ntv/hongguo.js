// 红果短剧 · nTv TVBox 站源（type 3 JS 爬虫）
// 数据来自红果官网 https://hongguoduanju.com 的服务端渲染数据（_ROUTER_DATA）
// 只使用官网允许抓取的公开页面：/ 首页、/rank/<榜单>、/detail?series_id=
// 播放走官网公开视频 /video/public/<vid>/360p.mp4（免登录可看前几集，其余需登录 Cookie）
//
// 运行环境：nTv 的 TVBox 插件（plugins/tvbox），也可在 Node 里用 bridge 桩自测

const BASE = "https://hongguoduanju.com";
const UA =
  "Mozilla/5.0 (Linux; Android 9; Box) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const BOARDS = [
  { id: "hot-drama", name: "短剧热播榜" },
  { id: "hot-real-drama", name: "真人剧榜" },
  { id: "hot-comic-drama", name: "漫剧榜" },
  { id: "hot-ai-drama", name: "AI剧榜" },
];
const PLAY_FROM = "红果短剧";

let conf = { cookie: "" };

function log(msg) {
  const b = globalThis.NtvCjsBridge;
  if (b && b.log) b.log(String(msg));
}

// 宿主桥：nTv 的 NtvCjsBridge.request 是同步的，返回 {code, headers, url, content}
function fetchText(url) {
  const b = globalThis.NtvCjsBridge;
  const headers = { "User-Agent": UA, Referer: BASE + "/", Accept: "*/*" };
  if (conf.cookie) headers.Cookie = conf.cookie;
  if (b && b.request) {
    const res = JSON.parse(b.request(url, JSON.stringify({ method: "GET", headers })));
    if (res && res.code && res.code >= 400) throw new Error("HTTP " + res.code + " " + url);
    return res.content == null ? "" : res.content;
  }
  if (typeof globalThis.req === "function") {
    const res = globalThis.req(url, { headers });
    return res && res.content != null ? res.content : String(res == null ? "" : res);
  }
  throw new Error("缺少宿主网络桥（NtvCjsBridge.request）");
}

// 取出页面里的 window._ROUTER_DATA = {...} JSON
function routerData(html) {
  const key = "_ROUTER_DATA = ";
  const at = html.indexOf(key);
  if (at < 0) throw new Error("页面结构变化：未找到 _ROUTER_DATA");
  const start = at + key.length;
  let depth = 0;
  let inString = false;
  let escape = false;
  for (let i = start; i < html.length; i++) {
    const ch = html[i];
    if (inString) {
      if (escape) escape = false;
      else if (ch === "\\") escape = true;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') inString = true;
    else if (ch === "{") depth++;
    else if (ch === "}") {
      depth--;
      if (depth === 0) return JSON.parse(html.slice(start, i + 1));
    }
  }
  throw new Error("页面结构变化：_ROUTER_DATA 不完整");
}

function pageOf(data) {
  const loader = data && data.loaderData ? data.loaderData : {};
  for (const name of Object.keys(loader)) {
    if (name.endsWith("/page") || name.endsWith("_page")) return loader[name] || {};
  }
  for (const name of Object.keys(loader)) {
    if (loader[name] && typeof loader[name] === "object") return loader[name];
  }
  return {};
}

function remarksOf(item) {
  return [item.scoreText, item.heatText].filter(Boolean).join(" · ");
}

function vodOf(item) {
  const id = String(item.seriesId || item.id || "");
  return {
    vod_id: id,
    vod_name: item.title || item.series_name || "",
    vod_pic: item.cover || item.series_cover || "",
    vod_remarks: remarksOf(item) || (item.episodeCount ? "全" + item.episodeCount + "集" : ""),
    vod_year: "",
    vod_area: "内地",
    vod_lang: "国语",
    vod_actor: "",
    vod_director: "",
    vod_content: item.description || item.series_intro || "",
    vod_tag: (item.tags || []).join("/"),
    vod_play_from: PLAY_FROM,
    vod_play_url: "",
  };
}

function rankUrl(board, page) {
  return BASE + "/rank/" + board + (Number(page) > 1 ? "?page=" + Number(page) : "");
}

function loadRank(board, page) {
  if (!/^[a-z0-9-]+$/.test(board)) throw new Error("非法榜单 " + board);
  const content = pageOf(routerData(fetchText(rankUrl(board, page)))).content || {};
  const list = (content.rankList || []).filter((it) => it && (it.seriesId || it.id));
  const total = content.pagination && content.pagination.totalPages ? content.pagination.totalPages : 1;
  return { list: list.map(vodOf), pages: total };
}

export function init(extend) {
  conf = { cookie: "" };
  if (extend) {
    try {
      const parsed = typeof extend === "string" ? JSON.parse(extend) : extend;
      if (parsed && typeof parsed === "object") {
        if (parsed.cookie) conf.cookie = String(parsed.cookie).trim();
      }
    } catch (e) {
      // extend 也可以是裸 Cookie 字符串
      if (typeof extend === "string" && extend.indexOf("=") > 0) conf.cookie = extend.trim();
    }
  }
  log("红果短剧已加载" + (conf.cookie ? "（带登录 Cookie）" : "（未登录，仅前几集）"));
}

export function homeContent(filter) {
  const classes = BOARDS.map((b) => ({ type_id: b.id, type_name: b.name }));
  let list = [];
  try {
    list = loadRank("hot-drama", 1).list;
  } catch (e) {
    log("首页榜单加载失败：" + e);
  }
  return { class: classes, filters: {}, list };
}

export function homeVideoContent() {
  try {
    return { list: loadRank("hot-drama", 1).list };
  } catch (e) {
    return { list: [] };
  }
}

export function categoryContent(tid, pg, filter, extend) {
  const board = tid || "hot-drama";
  const page = Math.max(1, Number(pg) || 1);
  try {
    const { list, pages } = loadRank(board, page);
    return { list, page, pagecount: pages, limit: 20, total: pages * 20 };
  } catch (e) {
    // 翻过榜尾（每榜 5 页）官网会 404，这里退化成空页而不是让宿主报错
    log("分类加载失败：" + board + " 第" + page + "页 " + e);
    return { list: [], page, pagecount: page, limit: 20, total: 0 };
  }
}

export function detailContent(ids) {
  const id = String(Array.isArray(ids) ? ids[0] : ids || "").trim();
  if (id === "help") {
    const text = "红果官网的站内搜索接口受字节 sdk-glue 签名保护，浏览器之外直连一律返回 444，"
      + "所以这个插件只能用官网公开的目录（三个剧种分类各 800 条 + 全部分类 + 榜单，共约 2400 部）做剧名匹配。"
      + "\n\n想找目录里没有的剧，把手机 App 里该剧的分享链接、或官网 detail 地址里的 series_id 粘到搜索框，"
      + "形如 7587348570550832152 或 https://hongguoduanju.com/detail?series_id=7587348570550832152 ，即可直达。";
    return { list: [{
      vod_id: "help", vod_name: "关于搜索范围", vod_pic: "", vod_remarks: "说明", vod_year: "",
      vod_area: "", vod_lang: "", vod_actor: "", vod_director: "", vod_content: text, vod_tag: "",
      vod_play_from: PLAY_FROM, vod_play_url: "",
    }] };
  }
  if (!/^\d+$/.test(id)) return { list: [] };
  const page = pageOf(routerData(fetchText(BASE + "/detail?series_id=" + id)));
  const sd = page.seriesDetail || {};
  const vids = Array.isArray(sd.vid_list) ? sd.vid_list : [];
  const episodes = vids.map((vid, index) =>
    "第" + (index + 1) + "集$" + BASE + "/video/public/" + vid + "/360p.mp4"
  );
  const total = Number(sd.episode_cnt) || vids.length;
  const open = Number(sd.accessible_episode_cnt) || vids.length;
  const remark = vids.length
    ? "全" + total + "集" + (open && open < total ? "（免登录可看 " + open + " 集）" : "")
    : "全" + total + "集（暂无公开试看）";
  const vod = {
    vod_id: id,
    vod_name: sd.series_name || "",
    vod_pic: sd.series_cover || "",
    vod_remarks: remark,
    vod_year: "",
    vod_area: "内地",
    vod_lang: "国语",
    vod_actor: "",
    vod_director: "",
    vod_content: sd.series_intro || "",
    vod_tag: (sd.tags || []).join("/"),
    vod_play_from: PLAY_FROM,
    vod_play_url: episodes.join("#"),
  };
  return { list: [vod] };
}

// 站点脚本本身就从 raw 拉，raw 在盒子网络上是被验证可达的通道，所以索引优先直连 raw；
// gh-proxy/jsDelivr 只作备用（部分宽带会拦这些加速站的域名，反而卡住几十秒）
const INDEX_URLS = [
  "https://raw.githubusercontent.com/ccmjzhao/zwq/refs/heads/main/ntv/hongguo-index.json",
  "https://raw.githubusercontent.com/ccmjzhao/zwq/main/ntv/hongguo-index.json",
  "https://gh-proxy.com/https://raw.githubusercontent.com/ccmjzhao/zwq/refs/heads/main/ntv/hongguo-index.json",
  "https://gh-proxy.org/https://raw.githubusercontent.com/ccmjzhao/zwq/refs/heads/main/ntv/hongguo-index.json",
];
let indexCache = null; // null=没加载过，false=加载失败，数组=索引

function compact(text) {
  return String(text || "").replace(/[\s\u3000·:：,，.。!！?？'"“”‘’()（）\[\]【】-]/g, "");
}

function picOf(key) {
  if (!key) return "";
  if (key.indexOf("http") === 0) return key;
  return indexMeta.cover_base + key + indexMeta.cover_tail;
}

let indexMeta = { cover_base: "https://p3-novel.byteimg.com/novel-pic/", cover_tail: "~tplv-shrink:640:0.image" };

// 兼容两种索引：v1 = [id, 名称, 封面哈希, 备注]，v2 = [id, 名称, 备注]（v2 更小，首搜更快）
function parseIndex(data) {
  const rows = data && Array.isArray(data.items) ? data.items : [];
  if (!rows.length) return null;
  const v2 = Number(data.v) >= 2;
  if (data.cover_base) indexMeta = { cover_base: data.cover_base, cover_tail: data.cover_tail || "" };
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i] || [];
    if (!row.length) continue;
    out.push({
      id: String(row[0]),
      name: String(row[1] || ""),
      pic: v2 ? "" : picOf(row[2]),
      mark: String(v2 ? row[2] || "" : row[3] || ""),
    });
  }
  return out.length ? out : null;
}

function indexList() {
  if (indexCache !== null) return indexCache || null;
  for (let i = 0; i < INDEX_URLS.length; i++) {
    const url = INDEX_URLS[i];
    const t0 = Date.now();
    try {
      const rows = parseIndex(JSON.parse(fetchText(url)));
      if (!rows) continue;
      indexCache = rows;
      log("索引已加载：" + rows.length + " 条，耗时 " + (Date.now() - t0) + "ms（" + url.slice(0, 42) + "）");
      return indexCache;
    } catch (e) {
      log("索引地址失败（" + (Date.now() - t0) + "ms）：" + url.slice(0, 42) + " " + e);
    }
  }
  indexCache = false;
  return null;
}

function vodFromIndex(item) {
  return {
    vod_id: item.id,
    vod_name: item.name,
    vod_pic: item.pic,
    vod_remarks: item.mark,
    vod_year: "",
    vod_area: "内地",
    vod_lang: "国语",
    vod_actor: "",
    vod_director: "",
    vod_content: "",
    vod_tag: "",
    vod_play_from: PLAY_FROM,
    vod_play_url: "",
  };
}

// 允许直接粘剧集 ID 或官网链接：站内搜索接口有签名，拿不到时这是唯一能定位任意一部剧的办法
function directId(word) {
  const text = String(word || "");
  if (/^\d{15,25}$/.test(text.trim())) return text.trim();
  let match = text.match(/series_id=(\d{8,25})/);
  if (match) return match[1];
  match = text.match(/\/player\/(\d{8,25})/);
  if (match) return match[1];
  match = text.match(/\/detail\/(\d{8,25})/);
  if (match) return match[1];
  return "";
}

function helpVod() {
  return {
    vod_id: "help",
    vod_name: "没搜到？粘剧集ID或链接直达",
    vod_pic: "",
    vod_remarks: "点进来看说明",
    vod_year: "",
    vod_area: "",
    vod_lang: "",
    vod_actor: "",
    vod_director: "",
    vod_content: "",
    vod_tag: "",
    vod_play_from: PLAY_FROM,
    vod_play_url: "",
  };
}

function boardFallback(word) {
  const seen = new Set();
  const hits = [];
  for (const board of BOARDS) {
    for (let p = 1; p <= 3; p++) {
      let rows = [];
      try {
        rows = loadRank(board.id, p).list;
      } catch (e) {
        log("搜索兜底失败：" + board.id + " 第" + p + "页 " + e);
        break;
      }
      for (const vod of rows) {
        if (seen.has(vod.vod_id)) continue;
        seen.add(vod.vod_id);
        if (compact(vod.vod_name).indexOf(compact(word)) >= 0) hits.push(vod);
      }
    }
  }
  return hits;
}

export function searchContent(key, quick, pg) {
  const word = String(key || "").trim();
  const page = Math.max(1, Number(pg) || 1);
  const empty = { list: [], page: page, pagecount: 1, limit: 20, total: 0 };
  if (!word) return empty;

  const direct = directId(word);
  if (direct) {
    const vod = vodFromIndex({ id: direct, name: word, pic: "", mark: "" });
    vod.vod_name = /^\d+$/.test(word) ? "剧集 " + direct : word;
    return { list: [vod], page: 1, pagecount: 1, limit: 20, total: 1 };
  }

  const needle = compact(word);
  let hits = [];
  const rows = indexList();
  if (rows) {
    for (let i = 0; i < rows.length; i++) {
      if (compact(rows[i].name).indexOf(needle) >= 0) hits.push(vodFromIndex(rows[i]));
    }
  } else {
    hits = boardFallback(word);
  }

  const start = (page - 1) * 20;
  const list = hits.slice(start, start + 20);
  if (!list.length && page === 1) list.push(helpVod());
  return { list, page, pagecount: Math.max(1, Math.ceil(hits.length / 20)), limit: 20, total: hits.length };
}

export function playerContent(flag, id) {
  const url = String(id || "").trim();
  if (!url) return { parse: 0, url: "" };
  // nTv 的播放结果 header 必须是 JSON 对象字符串（不是 "a=b@c=d" 那种），否则解析抛异常→「播放地址加载失败」
  const header = '{"Referer":"' + BASE + '/","User-Agent":"' + UA + '"}';
  return { parse: 0, url, header };
}

export default {
  init,
  homeContent,
  homeVideoContent,
  categoryContent,
  detailContent,
  searchContent,
  playerContent,
};
