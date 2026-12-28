// Stateless household-only catalog. Deploy separately from public Pages.
// All input and approvals are provided as Worker secrets. No media fetching.
const FIELDS = ["type", "name", "url", "status", "note"];
const MAX_FILE = 96 * 1024, MAX_BYTES = 128 * 1024, MAX_ROWS = 600, MAX_FIELD = 4096;
const MAX_RESPONSE = 180 * 1024;
const DOWNLOADS = {
  "/download/live.m3u": "/live.m3u",
  "/download/live.txt": "/live.txt",
  "/download/tvbox-legacy.json": "/tvbox-legacy.json",
};
const ROUTES = new Set(["/", "/status.json", "/catalog.json", "/live.m3u", "/live.m3u8", "/live.txt",
  "/tvbox.json", "/tvbox-legacy.json", ...Object.keys(DOWNLOADS)]);
const encoder = new TextEncoder();
const headers = {
  "Cache-Control": "private, no-store, max-age=0",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Cross-Origin-Resource-Policy": "same-origin",
  "Cross-Origin-Opener-Policy": "same-origin",
  "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
  "X-Robots-Tag": "noindex, nofollow, noarchive",
};
function fail() { throw new Error("Private configuration or catalog unavailable"); }
function reply(req, status, body, type = "text/plain; charset=utf-8", extra = {}) {
  return new Response(req.method === "HEAD" ? null : body, {
    status, headers: {...headers, "Content-Type": type, ...extra}
  });
}
function secretJSON(value) {
  if (typeof value !== "string" || encoder.encode(value).length > 5120) fail();
  return JSON.parse(value);
}
function githubSecret(s) {
  return typeof s === "string" && /^[A-Za-z0-9_.~-]{32,4096}$/.test(s);
}
// Accept visible Unicode and punctuation in device passwords, with a separate
// minimum length and byte cap. GitHub token validation remains unchanged.
function deviceSecret(s) {
  return typeof s === "string" && s.length <= 4096 && [...s].length >= 16 &&
    encoder.encode(s).length <= 4096 && !/[\p{C}\p{Z}]/u.test(s);
}
function segment(s) { return /^[A-Za-z0-9_.-]+$/.test(s) && s !== "." && s !== ".."; }
function settings(env) {
  const c = secretJSON(env.PRIVATE_CONFIG_JSON);
  if (!c || typeof c !== "object" || Object.keys(c).sort().join(",") !== "base_url,files,ref,repository") fail();
  if (typeof c.repository !== "string" || c.repository.split("/").length !== 2 || !c.repository.split("/").every(segment)) fail();
  if (typeof c.ref !== "string" || !c.ref || c.ref.length > 200 || /[\u0000-\u0020\u007f]/.test(c.ref)) fail();
  if (!Array.isArray(c.files) || c.files.length < 1 || c.files.length > 2 || new Set(c.files).size !== c.files.length ||
      !c.files.every(p => typeof p === "string" && p.length <= 256 && p.endsWith(".csv") && p.split("/").every(segment))) fail();
  const u = new URL(c.base_url);
  if (u.protocol !== "https:" || u.username || u.password || u.origin !== c.base_url || u.port) fail();
  return c;
}
async function authenticate(req, password) {
  const auth = req.headers.get("Authorization") || "";
  if (auth.length > 6000) return false;
  let input = "";
  try {
    if (auth.startsWith("Basic ")) {
      const raw = new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(Uint8Array.from(atob(auth.slice(6)), ch => ch.charCodeAt(0)));
      if (!raw.startsWith("mytv:")) return false;
      input = raw.slice(5);
    } else if (auth.startsWith("Bearer ")) input = auth.slice(7);
    else return false;
  } catch { return false; }
  if (!deviceSecret(input)) return false;
  const [a, b] = await Promise.all([input, password].map(s => crypto.subtle.digest("SHA-256", encoder.encode(s))));
  const x = new Uint8Array(a), y = new Uint8Array(b);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}
function validURL(s) {
  if (typeof s !== "string" || s.length > MAX_FIELD || !/^https?:\/\//i.test(s) || /[\s\u0000-\u001f\u007f\\]/u.test(s)) return false;
  try {
    const u = new URL(s);
    return Boolean(u.hostname && !u.username && !u.password && u.port !== "0");
  } catch { return false; }
}

// Strict bounded RFC 4180-like parser. UTF-8 BOM and CRLF accepted, no guessing format.
export function parseCSV(raw) {
  if (!(raw instanceof Uint8Array) || raw.byteLength > MAX_FILE) fail();
  const value = new TextDecoder("utf-8", {fatal: true}).decode(raw);
  const parsed = [];
  let row = [], field = "", state = 0; // 0 plain, 1 quoted, 2 after closing quote
  function endField() {
    if (field.length > MAX_FIELD || row.length >= FIELDS.length) fail();
    row.push(field); field = ""; state = 0;
  }
  function endRow() {
    endField();
    if (row.length === 1 && row[0] === "") { row = []; return; }
    if (row.length !== FIELDS.length || parsed.length >= MAX_ROWS + 1) fail();
    parsed.push(row); row = [];
  }
  for (let i = 0; i < value.length; i++) {
    const ch = value[i];
    if (state === 1) {
      if (ch === '"') {
        if (value[i + 1] === '"') { field += '"'; i++; }
        else state = 2;
      } else field += ch;
    } else if (ch === ",") endField();
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && value[i + 1] === "\n") i++;
      endRow();
    } else if (state === 2) fail();
    else if (ch === '"') {
      if (field.length) fail();
      state = 1;
    } else field += ch;
    if (field.length > MAX_FIELD) fail();
  }
  if (state === 1) fail();
  if (row.length || field.length || state === 2) endRow();
  const keys = parsed.shift();
  if (!keys || new Set(keys).size !== FIELDS.length || !FIELDS.every(k => keys.includes(k))) fail();
  const result = [], seen = new Set();
  for (const r of parsed) {
    const item = Object.fromEntries(keys.map((k,i) => [k,r[i].trim()]));
    if (!item.type || !item.name || !validURL(item.url) || seen.has(item.url)) continue;
    seen.add(item.url); result.push(item);
  }
  return result;
}
async function boundedJSON(response) {
  if (response.status !== 200 || !response.body) fail();
  if (Number(response.headers.get("Content-Length")) > MAX_RESPONSE) fail();
  const reader = response.body.getReader();
  let size = 0, parts = [];
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_RESPONSE) fail();
      parts.push(value);
    }
  } finally { await reader.cancel().catch(() => {}); }
  const all = new Uint8Array(size);
  let pos = 0;
  for (const p of parts) { all.set(p,pos); pos += p.byteLength; }
  return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(all));
}
async function readFile(fetcher, c, filename, token) {
  const url = new URL("https://api.github.com/repos/" + c.repository + "/contents/" + filename);
  url.searchParams.set("ref", c.ref);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const r = await fetcher(url.toString(), {
      method: "GET", redirect: "error", cache: "no-store", signal: controller.signal,
      headers: {Accept:"application/vnd.github+json", Authorization:"Bearer " + token,
        "X-GitHub-Api-Version":"2022-11-28", "User-Agent":"MyTV-Private-Catalog/1.0"}
    });
    const j = await boundedJSON(r);
    if (!j || j.type !== "file" || j.encoding !== "base64" || j.path !== filename ||
        !Number.isSafeInteger(j.size) || j.size < 0 || j.size > MAX_FILE || typeof j.content !== "string") fail();
    const b64 = j.content.replace(/[\r\n]/g, "");
    if (!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(b64)) fail();
    // atob returns a binary string. Avoid Uint8Array.from(string, mapper):
    // the per-byte iterator/callback is costly under Workers Free CPU limits.
    const binary = atob(b64);
    if (binary.length !== j.size) fail();
    const raw = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) raw[i] = binary.charCodeAt(i);
    return raw;
  } finally { clearTimeout(timeout); }
}
function label(s) {
  if (typeof s !== "string" || !s.trim() || s.length > 200 || /[\u0000-\u001f\u007f]/.test(s)) fail();
  return s.trim().replace(/\s+/g," ").replaceAll('"',"＂").replaceAll(",","，").replaceAll("#","＃");
}
function approved(rows, approvals) {
  if (!Array.isArray(approvals) || approvals.length > MAX_ROWS) fail();
  const present = new Set(rows.map(r => r.url)), seen = new Set(), channels = new Map();
  for (const item of approvals) {
    if (!item || typeof item !== "object" || Object.keys(item).sort().join(",") !== "authorization_note,group,kind,name,priority,url" ||
        item.kind !== "direct-live" || !validURL(item.url) || typeof item.authorization_note !== "string" ||
        !item.authorization_note.trim() || !Number.isInteger(item.priority) || item.priority < 0 || item.priority > 10000) fail();
    const name = label(item.name), group = label(item.group);
    if (!present.has(item.url)) continue;
    if (!channels.has(group)) channels.set(group,new Map());
    const names = channels.get(group);
    if (!names.has(name)) names.set(name,[]);
    names.get(name).push({url:item.url,priority:item.priority});
  }
  const result = [];
  for (const [group,names] of channels) {
    const out = [];
    for (const [name,lines] of names) {
      const urls = [];
      lines.sort((a,b) => a.priority-b.priority || (a.url < b.url ? -1 : a.url > b.url ? 1 : 0));
      for (const line of lines) {
        if (!seen.has(line.url)) { urls.push(line.url); seen.add(line.url); }
      }
      if (urls.length) out.push({name,urls});
    }
    if (out.length) result.push({group,channels:out});
  }
  return result;
}
const json = v => JSON.stringify(v, null, 2) + "\n";
const esc = s => s.replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function page(rows, groups) {
  const displayed = rows.slice(0,100), count = groups.reduce((n,g)=>n+g.channels.reduce((m,c)=>m+c.urls.length,0),0);
  return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<title>MyTV 私人目录</title><style>body{font:16px/1.6 system-ui,sans-serif;background:#091623;color:#edf6fb;max-width:900px;margin:auto;padding:20px}a{color:#77edc0;margin-right:16px}a:focus{outline:3px solid #77edc0}article{border-top:1px solid #486073;overflow-wrap:anywhere;padding:12px 0}nav{display:flex;flex-wrap:wrap;gap:12px}</style>' +
    '<h1>MyTV 私人目录</h1><p>当前读取成功。原始状态并非授权或播放证明；没有访问任何媒体。目录 ' + rows.length +
    ' 条，明确批准直连线路 ' + count + ' 条。</p><nav><a href="/status.json">同步状态</a><a href="/catalog.json">完整目录 JSON</a><a href="/live.m3u">M3U</a><a href="/live.txt">TXT</a><a href="/tvbox.json">新版 TVBox</a><a href="/tvbox-legacy.json">旧版 TVBox</a></nav>' +
    '<h2>本机下载（仅支持本地导入的播放器）</h2><nav><a href="/download/live.m3u">下载 M3U</a><a href="/download/live.txt">下载 TXT</a><a href="/download/tvbox-legacy.json">下载旧版 TVBox</a></nav><p>下载的文件含私人地址，请勿分享或上传第三方。每次访问重新读取；设备必须支持鉴权。目录最多显示 100 条，可使用浏览器页面查找。</p>' +
    displayed.map(r=>'<article><h3>'+esc(r.name)+'</h3><p>'+esc(r.type)+' · 原始状态：'+esc(r.status)+'</p><p>'+esc(r.note)+'</p><code>'+esc(r.url)+'</code></article>').join("")+'</html>';
}
function output(path, rows, groups, base) {
  if (path === "/") return ["text/html; charset=utf-8",page(rows,groups)];
  if (path === "/catalog.json") return ["application/json; charset=utf-8",json({rows,channels:groups,live_probe:"not_performed"})];
  const m3u=["#EXTM3U"], txt=[];
  for (const g of groups) {
    txt.push(g.group+",#genre#");
    for (const c of g.channels) for (const url of c.urls) {
      m3u.push('#EXTINF:-1 group-title="'+g.group+'",'+c.name,url);
      txt.push(c.name+","+url);
    }
  }
  if (path === "/live.m3u" || path === "/live.m3u8") return ["application/vnd.apple.mpegurl",m3u.join("\n")+"\n"];
  if (path === "/live.txt") return ["text/plain; charset=utf-8",txt.join("\n")+"\n"];
  const lives = path === "/tvbox.json" ? [
    {name:"MyTV Private TXT",type:0,url:base+"/live.txt"},
    {name:"MyTV Private M3U",type:0,url:base+"/live.m3u"}] : groups;
  return ["application/json; charset=utf-8",json({sites:[],parses:[],flags:[],lives})];
}
// Public operational readiness only. No catalog fetching, values, sizes, or identifiers.
function healthz(request,env,url) {
  if (url.search) return reply(request,400,"Query not supported");
  if (!["GET","HEAD"].includes(request.method)) return reply(request,405,"Method not allowed",undefined,{Allow:"GET, HEAD"});
  let code="ready_for_login";
  try {
    const c=settings(env);
    if(url.origin!==c.base_url) return reply(request,404,"Not found");
  } catch { code="private_config"; }
  if (code==="ready_for_login" && (!deviceSecret(env.DEVICE_PASSWORD) || env.DEVICE_PASSWORD===env.GITHUB_TOKEN)) code="device_password";
  return reply(request,code==="ready_for_login"?200:503,json({service:"mytv-private",revision:"setup-check-v1",status:code,cached:false}),"application/json; charset=utf-8");
}
export async function handle(request, env, fetcher=globalThis.fetch) {
  let diagnostic = false, setupStatus = false, stage = "private_config";
  try {
    const url = new URL(request.url);
    if (url.pathname === "/healthz") return healthz(request,env,url);
    setupStatus = url.pathname === "/status.json" && !url.search && ["GET","HEAD"].includes(request.method);
    const c = settings(env);
    if (url.origin !== c.base_url) return reply(request,404,"Not found");
    // No credential-bearing query, redirects, mutating methods or unauthenticated reads.
    if (url.search) return reply(request,400,"Query not supported");
    if (!["GET","HEAD"].includes(request.method)) return reply(request,405,"Method not allowed",undefined,{Allow:"GET, HEAD"});
    if (!ROUTES.has(url.pathname)) return reply(request,404,"Not found");
    stage = "device_password";
    if (!deviceSecret(env.DEVICE_PASSWORD) || env.DEVICE_PASSWORD === env.GITHUB_TOKEN) fail();
    if (!await authenticate(request,env.DEVICE_PASSWORD)) return reply(request,401,"Authentication required",undefined,{"WWW-Authenticate":'Basic realm="MyTV Private", charset="UTF-8"'});
    diagnostic = url.pathname === "/status.json";
    stage = "github_token";
    const token = typeof env.GITHUB_TOKEN === "string" ? env.GITHUB_TOKEN.trim() : "";
    if (!githubSecret(token) || token === env.DEVICE_PASSWORD) fail();
    stage = "approval_config";
    const approvals = secretJSON(env.APPROVED_LIVE_JSON);
    const rows=[], seen=new Set();
    let total = 0, records = 0;
    for (const filename of c.files) {
      stage = "github_read";
      const raw = await readFile(fetcher,c,filename,token);
      stage = "csv_validation";
      total += raw.length;
      if (total > MAX_BYTES) fail();
      const entries = parseCSV(raw);
      records += entries.length;
      if (records > MAX_ROWS) fail();
      for (const r of entries) if (!seen.has(r.url)) { seen.add(r.url); rows.push(r); }
    }
    stage = "approval_validation";
    const groups=approved(rows,approvals);
    if (diagnostic) {
      const channels=groups.reduce((n,g)=>n+g.channels.length,0);
      const lines=groups.reduce((n,g)=>n+g.channels.reduce((m,c)=>m+c.urls.length,0),0);
      return reply(request,200,json({
        status:"ready", files_read:c.files.length, bytes_read:total,
        entries_before_cross_file_dedup:records, unique_entries:rows.length,
        cross_file_duplicates:records-rows.length, approved_channels:channels,
        approved_lines:lines, live_probe:"not_performed", cached:false
      }),"application/json; charset=utf-8");
    }
    const file = DOWNLOADS[url.pathname];
    const [type,body] = output(file || url.pathname,rows,groups,c.base_url);
    // Never include secrets, exception data or upstream details in error responses.
    return reply(request,200,body,type,file ? {"Content-Disposition":'attachment; filename="'+file.slice(1)+'"'} : {});
  } catch {
    // No filenames, URLs, token values, raw upstream errors or exception text.
    // Only authenticated requests receive upstream/approval diagnostic codes.
    if (diagnostic) return reply(request,503,json({status:"unavailable",stage,cached:false}),"application/json; charset=utf-8");
    // The public status endpoint may disclose only two coarse setup categories,
    // when login is not possible at all. Never disclose values or lengths.
    if (setupStatus && ["private_config","device_password"].includes(stage))
      return reply(request,503,json({status:"setup_required",code:stage,cached:false}),"application/json; charset=utf-8");
    return reply(request,503,"Private catalog unavailable; retry later");
  }
}
export default {fetch(request,env) {return handle(request,env);}};
