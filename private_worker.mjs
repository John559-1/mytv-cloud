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
  return passwordMatches(input,password);
}
async function passwordMatches(input,password) {
  if (!deviceSecret(input)) return false;
  const [a, b] = await Promise.all([input, password].map(s => crypto.subtle.digest("SHA-256", encoder.encode(s))));
  const x = new Uint8Array(a), y = new Uint8Array(b);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

// Browser login preserves Basic/Bearer support for players.
const SESSION_COOKIE = "__Host-mytv_session", SESSION_SECONDS=12*60*60;
const formCSP = headers["Content-Security-Policy"].replace("form-action 'none'","form-action 'self'");
const hex = bytes => Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
async function sessionMac(password,base,payload) {
  const key=await crypto.subtle.importKey("raw",encoder.encode(password),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  return hex(new Uint8Array(await crypto.subtle.sign("HMAC",key,encoder.encode("MyTV browser session v1\n"+base+"\n"+payload))));
}
async function issueSession(password,base) {
  const payload=String(Math.floor(Date.now()/1000)+SESSION_SECONDS)+"."+hex(crypto.getRandomValues(new Uint8Array(16)));
  return payload+"."+await sessionMac(password,base,payload);
}
async function sessionValid(req,password,base) {
  const header=req.headers.get("Cookie")||"";
  if (header.length>8192) return false;
  const matches=header.split(";").map(s=>s.trim()).filter(s=>s.startsWith(SESSION_COOKIE+"="));
  if(matches.length!==1) return false;
  const raw=matches[0].slice(SESSION_COOKIE.length+1);
  const m=/^(\d{10})\.([a-f0-9]{32})\.([a-f0-9]{64})$/.exec(raw);
  if(!m) return false;
  const now=Math.floor(Date.now()/1000), expiry=Number(m[1]);
  if(expiry<=now || expiry>now+SESSION_SECONDS) return false;
  const expected=await sessionMac(password,base,m[1]+"."+m[2]);
  let diff=0;
  for(let i=0;i<expected.length;i++) diff|=expected.charCodeAt(i)^m[3].charCodeAt(i);
  return diff===0;
}
function cookie(value,maxAge) {
  return SESSION_COOKIE+"="+value+"; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age="+maxAge;
}
function loginPage(req,invalid=false,preview=false) {
  const body='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>MyTV Cloud 私人登录</title>'+
  '<style>body{background:#091623;color:#edf6fb;font:16px/1.6 system-ui,sans-serif;margin:0;padding:24px;min-height:100vh;box-sizing:border-box;display:grid;place-items:center}main{box-sizing:border-box;width:100%;max-width:420px;background:#132539;border:1px solid #35526d;border-radius:20px;padding:28px}h1{margin:0 0 8px;font-size:29px}p{color:#b9cfdd;margin:0 0 24px}label{display:block;font-weight:600;margin-bottom:8px}input,button{font:inherit;width:100%;box-sizing:border-box;border-radius:10px;padding:14px}input{color:#eef6fa;background:#091623;border:1px solid #5c778e;margin-bottom:16px}button{border:0;background:#77edc0;color:#102820;font-weight:700}small{display:block;margin-top:18px;color:#b9cfdd}.error{color:#ffadb1;margin:0 0 12px}input:focus,button:focus{outline:3px solid #77edc0;outline-offset:2px}</style>'+
  '<main><h1>MyTV Cloud</h1><p>'+(preview?'虚构 KV 测试登录':'私人源登录')+'</p><form method="post" action="'+(preview?'/kv-preview/login':'/login')+'" autocomplete="on"><label for="password">访问密码</label>'+
  (invalid?'<p class="error" role="alert">密码不正确，请重试。</p>':'')+
  '<input id="password" type="password" name="password" autocomplete="current-password" required maxlength="4096" placeholder="输入你的访问密码"><button type="submit">'+(preview?'进入测试目录':'进入私人库')+'</button></form><small>只需设备访问密码，不要输入 GitHub 令牌。</small></main></html>';
  return reply(req,invalid?403:200,body,"text/html; charset=utf-8",{"Content-Security-Policy":formCSP,"Referrer-Policy":"same-origin"});
}
function sameOriginPost(req,base) {
  const origin=req.headers.get("Origin");
  return origin===base || ((!origin||origin==="null") && req.headers.get("Sec-Fetch-Site")==="same-origin");
}
async function readLoginPassword(req) {
  const limit=16384;
  if (!/^application\/x-www-form-urlencoded(?:\s*;.*)?$/i.test(req.headers.get("Content-Type")||"")) return null;
  const length=req.headers.get("Content-Length");
  if(length && (!/^\d+$/.test(length)||Number(length)>limit)) return null;
  if(!req.body) return null;
  const reader=req.body.getReader();
  let total=0;const chunks=[];
  try{
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      total+=value.byteLength;
      if(total>limit){await reader.cancel();return null;}
      chunks.push(value);
    }
    const bytes=new Uint8Array(total);let n=0;
    for(const chunk of chunks){bytes.set(chunk,n);n+=chunk.byteLength;}
    const p=[...new URLSearchParams(new TextDecoder("utf-8",{fatal:true}).decode(bytes))];
    return p.length===1 && p[0][0]==="password" ? p[0][1] : null;
  } catch {return null;}
}
async function loginRoute(req,env,base,path) {
  const preview=path==="/kv-preview/login";
  const isLogin=path==="/login" || preview;
  if(isLogin && ["GET","HEAD"].includes(req.method))return loginPage(req,false,preview);
  if(req.method!=="POST")return reply(req,405,"Method not allowed",undefined,{Allow:isLogin?"GET, HEAD, POST":"POST"});
  if(!sameOriginPost(req,base))return reply(req,403,"Forbidden");
  if(path==="/logout")return reply(req,303,"",undefined,{Location:"/login","Set-Cookie":cookie("",0)});
  const input=await readLoginPassword(req);
  if(!await passwordMatches(input,env.DEVICE_PASSWORD))return loginPage(req,true,preview);
  const session=await issueSession(env.DEVICE_PASSWORD,base);
  return reply(req,303,"",undefined,{Location:preview?"/kv-preview/":"/status.json","Set-Cookie":cookie(session,SESSION_SECONDS)});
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
class GitHubReadFailure extends Error {
  constructor(reason) { super("GitHub catalog read failed"); this.reason=reason; }
}
function githubHTTPReason(status) {
  if(status===401)return "unauthorized";
  if(status===403)return "forbidden";
  if(status===404)return "not_found";
  if(status===429)return "rate_limited";
  if(status>=500)return "upstream_unavailable";
  return "unexpected_status";
}
async function readFile(fetcher, c, filename, token) {
  const url = new URL("https://api.github.com/repos/" + c.repository + "/contents/" + filename);
  url.searchParams.set("ref", c.ref);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    let r;
    try { r = await fetcher(url.toString(), {
      method: "GET", redirect: "error", cache: "no-store", signal: controller.signal,
      headers: {Accept:"application/vnd.github+json", Authorization:"Bearer " + token,
        "X-GitHub-Api-Version":"2022-11-28", "User-Agent":"MyTV-Private-Catalog/1.0"}
    }); } catch { throw new GitHubReadFailure(controller.signal.aborted?"timeout":"network"); }
    if (r.status!==200) throw new GitHubReadFailure(githubHTTPReason(r.status));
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
  } catch (err) {
    if(err instanceof GitHubReadFailure) throw err;
    throw new GitHubReadFailure(controller.signal.aborted?"timeout":"invalid_response");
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
function page(rows, groups, prefix="", backend="github") {
  const displayed = rows.slice(0,100), count = groups.reduce((n,g)=>n+g.channels.reduce((m,c)=>m+c.urls.length,0),0);
  return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<title>MyTV 私人目录</title><style>body{font:16px/1.6 system-ui,sans-serif;background:#091623;color:#edf6fb;max-width:900px;margin:auto;padding:20px}a{color:#77edc0;margin-right:16px}a:focus{outline:3px solid #77edc0}article{border-top:1px solid #486073;overflow-wrap:anywhere;padding:12px 0}nav{display:flex;flex-wrap:wrap;gap:12px}</style>' +
    '<h1>'+(backend==='kv-demo'?'MyTV KV 虚构测试目录':'MyTV 私人目录')+'</h1>'+(backend==='kv-demo'?'<p>仅虚构数据，不可播放。与真实私人库隔离。</p>':backend==='kv'&&!rows.length?'<p>尚未导入已授权资源。</p>':'')+'<form method="post" action="/logout"><button type="submit">退出网页登录</button></form><p>当前读取成功。原始状态并非授权或播放证明；没有访问任何媒体。目录 ' + rows.length +
    ' 条，明确批准直连线路 ' + count + ' 条。</p><nav><a href="'+prefix+'/status.json">同步状态</a><a href="'+prefix+'/catalog.json">完整目录 JSON</a><a href="'+prefix+'/live.m3u">M3U</a><a href="'+prefix+'/live.txt">TXT</a><a href="'+prefix+'/tvbox.json">新版 TVBox</a><a href="'+prefix+'/tvbox-legacy.json">旧版 TVBox</a></nav>' +
    '<h2>本机下载（仅支持本地导入的播放器）</h2><nav><a href="'+prefix+'/download/live.m3u">下载 M3U</a><a href="'+prefix+'/download/live.txt">下载 TXT</a><a href="'+prefix+'/download/tvbox-legacy.json">下载旧版 TVBox</a></nav><p>下载的文件含私人地址，请勿分享或上传第三方。每次访问重新读取；设备必须支持鉴权。目录最多显示 100 条，可使用浏览器页面查找。</p>' +
    displayed.map(r=>'<article><h3>'+esc(r.name)+'</h3><p>'+esc(r.type)+' · 原始状态：'+esc(r.status)+'</p><p>'+esc(r.note)+'</p><code>'+esc(r.url)+'</code></article>').join("")+'</html>';
}
function output(path, rows, groups, base, prefix="", backend="github") {
  if (path === "/") return ["text/html; charset=utf-8",page(rows,groups,prefix,backend)];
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
// The demo and production KV namespaces/keys are independent. No real data
// is read by the public health probe. Both use the same rendering pipeline.
const DEMO_ENTRIES=[
  {name:"Demo channel A",kind:"live",url:"https://example.invalid/demo-a.m3u8"},
  {name:"Demo channel B",kind:"live",url:"https://example.invalid/demo-b.m3u8"},
  {name:"Demo website",kind:"web",url:"https://example.invalid/demo-web"}
];
async function readKVCatalog(binding,key,synthetic) {
  const raw=await binding.get(key);
  const bytes=typeof raw==="string"?encoder.encode(raw).length:0;
  if (!bytes || bytes>(synthetic?4096:MAX_BYTES)) fail();
  const data=JSON.parse(raw);
  if (!data || Object.keys(data).sort().join(",")!=="entries,schema,synthetic" ||
      data.schema!==1 || data.synthetic!==synthetic || !Array.isArray(data.entries) ||
      data.entries.length>MAX_ROWS) fail();
  let entries=data.entries;
  if (synthetic) {
    if (entries.length!==DEMO_ENTRIES.length || !DEMO_ENTRIES.every((expected,i)=>{
      const row=entries[i];
      return row && Object.keys(row).sort().join(",")==="kind,name,url" &&
        Object.keys(expected).every(k=>row[k]===expected[k]);
    })) fail();
    entries=entries.map(e=>({...e,authorization_note:"仅虚构测试，不可播放",
      ...(e.kind==="live"?{group:"虚构测试",priority:10}:{})}));
  }
  const rows=[], approvals=[], seen=new Set();
  for (const e of entries) {
    const isLive=e?.kind==="live";
    if (!e || (!isLive&&e.kind!=="web") || Object.keys(e).sort().join(",")!==
        (isLive?"authorization_note,group,kind,name,priority,url":"authorization_note,kind,name,url") ||
        !validURL(e.url) || typeof e.authorization_note!=="string" ||
        !e.authorization_note.trim() || e.authorization_note.length>MAX_FIELD) fail();
    if (!synthetic && /(^|\.)invalid$/i.test(new URL(e.url).hostname)) fail();
    const name=label(e.name);
    const approval=isLive?{kind:"direct-live",name,group:label(e.group),url:e.url,
      priority:e.priority,authorization_note:e.authorization_note}:null;
    if (approval && (!Number.isInteger(approval.priority)||approval.priority<0||approval.priority>10000)) fail();
    if (seen.has(e.url)) continue;
    seen.add(e.url);
    rows.push({type:e.kind,name,url:e.url,status:synthetic?"test":"authorized",note:e.authorization_note});
    if (approval) approvals.push(approval);
  }
  return {rows,groups:approved(rows,approvals),bytes,records:entries.length};
}
function kvResponse(request,path,catalog,base,backend,prefix="",active) {
  const {rows,groups,bytes,records}=catalog;
  if(path==="/status.json") {
    const channels=groups.reduce((n,g)=>n+g.channels.length,0);
    const lines=groups.reduce((n,g)=>n+g.channels.reduce((m,c)=>m+c.urls.length,0),0);
    return reply(request,200,json({status:"ready",backend,synthetic:backend==="kv-demo",
      bytes_read:bytes,unique_entries:rows.length,duplicates:records-rows.length,
      approved_channels:channels,approved_lines:lines,live_probe:"not_performed",cached:false,
      ...(typeof active==="boolean"?{active}:{})}),
      "application/json; charset=utf-8");
  }
  const file=DOWNLOADS[path];
  const [type,body]=output(file||path,rows,groups,base+prefix,prefix,backend);
  return reply(request,200,body,type,file?{"Content-Disposition":'attachment; filename="'+
    (backend==="kv-demo"?"demo-":"")+file.slice(1)+'"'}:path==="/"?{"Content-Security-Policy":formCSP}:{});
}
async function kvDemoStatus(request,env,url) {
  if (url.search) return reply(request,400,"Query not supported");
  if (!["GET","HEAD"].includes(request.method)) return reply(request,405,"Method not allowed",undefined,{Allow:"GET, HEAD"});
  let ready=false;
  try {
    const c=settings(env);
    if (url.origin!==c.base_url) return reply(request,404,"Not found");
    const {rows,groups}=await readKVCatalog(env.DEMO_KV,"catalog-demo-v1",true);
    // Exercise the actual directory and subscription formatters, not just
    // the KV binding. Return only the previously documented safe counts.
    const m3u=output("/live.m3u",rows,groups,c.base_url)[1];
    const txt=output("/live.txt",rows,groups,c.base_url)[1];
    const dir=JSON.parse(output("/catalog.json",rows,groups,c.base_url)[1]);
    const preview=output("/",rows,groups,c.base_url+"/kv-preview","/kv-preview","kv-demo")[1];
    const box=JSON.parse(output("/tvbox.json",rows,groups,c.base_url+"/kv-preview")[1]);
    if (!preview.includes("仅虚构数据，不可播放")||!preview.includes('href="/kv-preview/live.m3u"')||
        !box.lives.some(e=>e.url===c.base_url+"/kv-preview/live.m3u")||
        dir.rows.length!==3 || groups.length!==1 || groups[0].channels.length!==2 ||
        !m3u.startsWith("#EXTM3U\n") || !txt.startsWith("虚构测试,#genre#\n") ||
        !DEMO_ENTRIES.slice(0,2).every(e=>m3u.includes(e.url)&&txt.includes(e.url)) ||
        m3u.includes(DEMO_ENTRIES[2].url)||txt.includes(DEMO_ENTRIES[2].url)) fail();
    ready=true;
  } catch { /* deliberately reveal no upstream errors or stored values */ }
  return reply(request,ready?200:503,json(ready?
    {status:"ready",stage:"kv_read",synthetic:true,entries:3,live:2,web:1,formats_verified:["html","json","m3u","txt","tvbox"]}:
    {status:"unavailable",stage:"kv_demo"}),"application/json; charset=utf-8");
}
export async function handle(request, env, fetcher=globalThis.fetch) {
  let diagnostic = false, setupStatus = false, stage = "private_config";
  try {
    const url = new URL(request.url);
    if (url.pathname === "/healthz") return healthz(request,env,url);
    if (url.pathname === "/kv-demo-status.json") return await kvDemoStatus(request,env,url);
    setupStatus = url.pathname === "/status.json" && !url.search && ["GET","HEAD"].includes(request.method);
    const c = settings(env);
    if (url.origin !== c.base_url) return reply(request,404,"Not found");
    // No credential-bearing query, redirects, mutating methods or unauthenticated reads.
    if (url.search) return reply(request,400,"Query not supported");
    stage = "device_password";
    if (!deviceSecret(env.DEVICE_PASSWORD) || env.DEVICE_PASSWORD === env.GITHUB_TOKEN) fail();
    if (url.pathname === "/login" || url.pathname === "/logout" || url.pathname === "/kv-preview/login") return await loginRoute(request,env,c.base_url,url.pathname);
    if (!["GET","HEAD"].includes(request.method)) return reply(request,405,"Method not allowed",undefined,{Allow:"GET, HEAD"});
    const prefix=url.pathname.startsWith("/kv-preview/")?"/kv-preview":"";
    const path=prefix?url.pathname.slice(prefix.length):url.pathname;
    const privateKVStatus=url.pathname==="/kv-private-status.json";
    if (!ROUTES.has(path) && !privateKVStatus) return reply(request,404,"Not found");
    if (!await authenticate(request,env.DEVICE_PASSWORD) && !await sessionValid(request,env.DEVICE_PASSWORD,c.base_url)) {
      if(path==="/" && (request.headers.get("Accept")||"").includes("text/html"))return reply(request,303,"",undefined,{Location:prefix+"/login"});
      return reply(request,401,"Authentication required",undefined,{"WWW-Authenticate":'Basic realm="MyTV Private", charset="UTF-8"'});
    }
    diagnostic = path === "/status.json" || privateKVStatus;
    // Read the dedicated private namespace only after device authentication.
    // This status-only check does not activate or replace the original routes.
    if (privateKVStatus) {
      stage="kv_read";
      const catalog=await readKVCatalog(env.PRIVATE_CATALOG_KV,"catalog-v1",false);
      return kvResponse(request,"/status.json",catalog,c.base_url,"kv","",env.CATALOG_BACKEND==="kv");
    }
    // Explicit opt-in only: until the separate private namespace is populated,
    // retain the old routes; preview can never select production data.
    const backend=prefix?"kv-demo":(env.CATALOG_BACKEND||"github");
    if (backend==="kv-demo" && prefix) {
      stage="kv_demo";
      return kvResponse(request,path,await readKVCatalog(env.DEMO_KV,"catalog-demo-v1",true),c.base_url,backend,prefix);
    }
    if (backend==="kv") {
      stage="kv_read";
      return kvResponse(request,path,await readKVCatalog(env.PRIVATE_CATALOG_KV,"catalog-v1",false),c.base_url,backend);
    }
    if (backend!=="github") {stage="catalog_backend";fail();}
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
    return reply(request,200,body,type,file ? {"Content-Disposition":'attachment; filename="'+file.slice(1)+'"'} : url.pathname==="/" ? {"Content-Security-Policy":formCSP} : {});
  } catch (err) {
    // No filenames, URLs, token values, raw upstream errors or exception text.
    // Only authenticated requests receive upstream/approval diagnostic codes.
    if (diagnostic) return reply(request,503,json({status:"unavailable",stage,...(stage==="github_read"&&err instanceof GitHubReadFailure?{reason:err.reason}:{}),cached:false}),"application/json; charset=utf-8");
    // The public status endpoint may disclose only two coarse setup categories,
    // when login is not possible at all. Never disclose values or lengths.
    if (setupStatus && ["private_config","device_password"].includes(stage))
      return reply(request,503,json({status:"setup_required",code:stage,cached:false}),"application/json; charset=utf-8");
    return reply(request,503,"Private catalog unavailable; retry later");
  }
}
export default {fetch(request,env) {return handle(request,env);}};
