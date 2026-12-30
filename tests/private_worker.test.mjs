import test from "node:test";
import assert from "node:assert/strict";
import {handle,parseCSV} from "../private_worker.mjs";

const base = "https://household.example.invalid";
const pass = "synthetic-device-password-00000000000000000";
const token = "synthetic-repo-token-00000000000000000000000";
const csv = "\uFEFFtype,name,url,status,note\r\nlive,合成频道,https://example.invalid/b.m3u8,new,\"quoted, line\"\r\nlive,合成频道,https://example.invalid/a.m3u8,new,backup\r\nweb,<script>alert(1)</script>,https://example.invalid/web,unknown,<img src=x>\r\nlive,duplicate,https://example.invalid/a.m3u8,new,duplicate\r\n";
const approved = (url,priority) => ({kind:"direct-live",name:"合成频道",group:"测试",url,priority,authorization_note:"synthetic license fixture"});
const approvals = [approved("https://example.invalid/b.m3u8",30),approved("https://example.invalid/a.m3u8",10),
  approved("https://example.invalid/b.m3u8",20),approved("https://example.invalid/absent.m3u8",0)];
const env = {PRIVATE_CONFIG_JSON:JSON.stringify({base_url:base,repository:"synthetic-owner/synthetic-repo",ref:"main",files:["directory.csv"]}),
  DEVICE_PASSWORD:pass,GITHUB_TOKEN:token,APPROVED_LIVE_JSON:JSON.stringify(approvals)};
const auth = "Basic "+btoa("mytv:"+pass);
const request = (path="/",options={}) => new Request(base+path,{headers:{Authorization:auth},...options});
const bytes = s => new TextEncoder().encode(s);
function fixture(data=csv,path="directory.csv",extra={}) {
  return new Response(JSON.stringify({type:"file",encoding:"base64",path,size:bytes(data).length,
    content:Buffer.from(data).toString("base64"),...extra}),{status:200});
}
function mock(data=csv) {
  const calls=[];
  const fetcher=async (url, options)=>{
    calls.push([url,options]);
    const u=new URL(url);
    assert.equal(u.origin,"https://api.github.com");
    assert.deepEqual([...u.searchParams],[["ref","main"]]);
    assert.equal(options.headers.Authorization,"Bearer "+token);
    assert.equal(options.redirect,"error");
    assert.equal(options.cache,"no-store");
    assert.equal(options.method,"GET");
    assert.match(u.pathname,/^\/repos\/synthetic-owner\/synthetic-repo\/contents\/[^/]+\.csv$/);
    return fixture(data,u.pathname.split("/").at(-1));
  };
  return {calls,fetcher};
}
test("unauthenticated requests never read GitHub; all routes protected",async()=>{
  const {fetcher,calls}=mock();
  for (const path of ["/","/status.json","/catalog.json","/live.m3u","/live.m3u8","/live.txt","/tvbox.json","/tvbox-legacy.json","/download/live.m3u","/download/live.txt","/download/tvbox-legacy.json"]) {
    const r=await handle(request(path,{headers:{}}),env,fetcher);
    assert.equal(r.status,401); assert.match(r.headers.get("WWW-Authenticate"),/^Basic/);
    assert.equal(r.headers.get("Cache-Control"),"private, no-store, max-age=0");
    assert.equal(r.headers.get("Access-Control-Allow-Origin"),null);
  }
  for (const headers of [{Authorization:"Bearer wrong"},{Authorization:"Basic !!!"},{Authorization:"Basic "+btoa("wrong:"+pass)}]) {
    assert.equal((await handle(request("/",{headers}),env,fetcher)).status,401);
  }
  assert.equal(calls.length,0);
});
test("origin, query, unknown routes, methods fail without upstream access",async()=>{
  const {fetcher,calls}=mock();
  for (const [r,want] of [[new Request("https://preview.example.invalid/",{headers:{Authorization:auth}}),404],
    [request("/?token=wrong"),400],[request("/missing"),404],[request("/",{method:"POST"}),405]]) {
    assert.equal((await handle(r,env,fetcher)).status,want);
  }
  assert.equal(calls.length,0);
});
test("strict CSV, BOM, CRLF, escape, URL dedup, malformed data",()=>{
  const rows=parseCSV(bytes(csv));
  assert.equal(rows.length,3); assert.equal(rows[0].note,"quoted, line");
  assert.equal(parseCSV(bytes('type,name,url,status,note\n\nweb,"a""b",https://example.invalid,a,"multi\nline"'))[0].name,'a"b');
  for (const s of ["wrong,header\n","type,name,url,status,note\nweb,a,https://example.invalid,a,\"unclosed",
    "type,name,url,status,note\nweb,a,https://example.invalid,a,\"bad\"x",
    "type,name,url,status,note\nweb,a,https://example.invalid,a,n,extra",
    "type,name,url,status,note\nweb,a,https://example.invalid,a,"+"a".repeat(4097)])
    assert.throws(()=>parseCSV(bytes(s)));
  assert.equal(parseCSV(bytes("type,name,url,status,note\nweb,a,https://u:p@example.invalid,a,b\nweb,b,file:///test,a,b")).length,0);
});
test("authenticated directory, exact approvals, stable route priority, no external media",async()=>{
  const {fetcher,calls}=mock();
  const r=await handle(request("/catalog.json",{headers:{Authorization:"Bearer "+pass}}),env,fetcher);
  assert.equal(r.status,200); const j=await r.json();
  assert.equal(j.rows.length,3); assert.equal(j.live_probe,"not_performed");
  assert.deepEqual(j.channels,[{group:"测试",channels:[{name:"合成频道",urls:["https://example.invalid/a.m3u8","https://example.invalid/b.m3u8"]}]}]);
  assert.equal(calls.length,1);
});
test("M3U TXT newer and legacy TVBox, downloads all match and omit unapproved URLs",async()=>{
  const {fetcher}=mock(); const get=async p=>{
    const r=await handle(request(p),env,fetcher); assert.equal(r.status,200); return r;
  };
  const m3u=await (await get("/live.m3u")).text(), txt=await (await get("/live.txt")).text();
  assert.equal(m3u,await (await get("/live.m3u8")).text());
  assert.equal(m3u,'#EXTM3U\n#EXTINF:-1 group-title="测试",合成频道\nhttps://example.invalid/a.m3u8\n#EXTINF:-1 group-title="测试",合成频道\nhttps://example.invalid/b.m3u8\n');
  assert.equal(txt,"测试,#genre#\n合成频道,https://example.invalid/a.m3u8\n合成频道,https://example.invalid/b.m3u8\n");
  const modern=await (await get("/tvbox.json")).json();
  assert.deepEqual(modern.lives.map(x=>x.url),[base+"/live.txt",base+"/live.m3u"]);
  const legacy=await (await get("/tvbox-legacy.json")).text();
  assert.deepEqual(JSON.parse(legacy).lives[0].channels[0].urls,["https://example.invalid/a.m3u8","https://example.invalid/b.m3u8"]);
  for(const [p,content] of [["/live.m3u",m3u],["/live.txt",txt],["/tvbox-legacy.json",legacy]]) {
    const d=await get("/download"+p); assert.equal(await d.text(),content);
    assert.equal(d.headers.get("Content-Disposition"),'attachment; filename="'+p.slice(1)+'"');
    assert.ok(!content.includes(pass)&&!content.includes(token)&&!content.includes("absent")&&!content.includes("/web"));
  }
});
test("HTML escapes private directory and HEAD has no body",async()=>{
  const {fetcher}=mock();
  const r=await handle(request(),env,fetcher), html=await r.text();
  assert.equal(r.status,200); assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  assert.ok(!html.includes("<script>")&&!html.includes("<img")&&!html.includes('href="https://example.invalid'));
  assert.match(r.headers.get("Content-Security-Policy"),/default-src 'none'/);
  assert.equal(r.headers.get("Referrer-Policy"),"no-referrer");
  const head=await handle(request("/",{method:"HEAD"}),env,fetcher);
  assert.equal(head.status,200); assert.equal(await head.text(),"");
});
test("no approval by catalog status; bad approval fails closed",async()=>{
  const {fetcher}=mock();
  const empty=await handle(request("/live.m3u"),{...env,APPROVED_LIVE_JSON:"[]"},fetcher);
  assert.equal(await empty.text(),"#EXTM3U\n");
  for (const a of ["invalid",JSON.stringify([{...approvals[0],kind:"web"}]),JSON.stringify([{...approvals[0],authorization_note:""}])]) {
    const r=await handle(request("/live.m3u"),{...env,APPROVED_LIVE_JSON:a},fetcher);
    assert.equal(r.status,503); assert.ok(!(await r.text()).includes("example.invalid"));
  }
});
test("read failure, revoked URL and recovery never reuse stale approval",async()=>{
  let mode="good";
  const fetcher=async ()=>{
    if(mode==="fail") return new Response(token+csv,{status:403});
    if(mode==="removed") return fixture("type,name,url,status,note\nweb,a,https://example.invalid/new,ok,n");
    return fixture();
  };
  assert.equal((await handle(request("/live.m3u"),env,fetcher)).status,200);
  mode="fail"; const failed=await handle(request("/live.m3u"),env,fetcher);
  assert.equal(failed.status,503); assert.equal(await failed.text(),"Private catalog unavailable; retry later");
  mode="removed"; assert.equal(await (await handle(request("/live.m3u"),env,fetcher)).text(),"#EXTM3U\n");
  mode="good"; assert.match(await (await handle(request("/live.m3u"),env,fetcher)).text(),/a\.m3u8/);
});
test("invalid config cannot change host, request paths or credentials",async()=>{
  const {fetcher,calls}=mock();
  const c=JSON.parse(env.PRIVATE_CONFIG_JSON);
  for (const cfg of [{...c,repository:"example.invalid/repos/x"},{...c,files:["../file.csv"]},
    {...c,base_url:base+"/"},{...c,files:["directory.csv","directory.csv"]},{...c,base_url:"http://household.example.invalid"}]) {
    assert.equal((await handle(request(),{...env,PRIVATE_CONFIG_JSON:JSON.stringify(cfg)},fetcher)).status,503);
  }
  assert.equal((await handle(request(),{...env,GITHUB_TOKEN:pass},fetcher)).status,503);
  assert.equal(calls.length,0);
});
test("upstream metadata, redirect, response size, invalid UTF8 fail closed",async()=>{
  for (const fetcher of [async()=>new Response("",{status:302,headers:{Location:"https://example.invalid"}}),
    async()=>fixture(csv,"wrong.csv"),async()=>fixture(csv,"directory.csv",{size:1}),
    async()=>fixture(csv,"directory.csv",{content:"bad?"}),
    async()=>fixture(csv,"directory.csv",{content:"/w==",size:1}),
    async()=>new Response("x".repeat(190*1024)),
    async()=>{throw new Error(token);}]) {
    const r=await handle(request(),env,fetcher); assert.equal(r.status,503); assert.equal(await r.text(),"Private catalog unavailable; retry later");
  }
});
test("two catalogs dedup exact URLs; maximum rows guarded",async()=>{
  const {fetcher,calls}=mock();
  const c={...JSON.parse(env.PRIVATE_CONFIG_JSON),files:["directory.csv","another.csv"]};
  const r=await handle(request("/catalog.json"),{...env,PRIVATE_CONFIG_JSON:JSON.stringify(c)},fetcher);
  assert.equal(r.status,200); assert.equal((await r.json()).rows.length,3); assert.equal(calls.length,2);
  const overflow="type,name,url,status,note\n"+Array.from({length:601},(_,i)=>"live,a,https://example.invalid/"+i+",ok,n").join("\n");
  assert.throws(()=>parseCSV(bytes(overflow)));
});

test("large two-file synthetic response decodes wrapped base64 and UTF-8 exactly",async()=>{
  const paths = ["directory.csv", "another.csv"];
  const c = {...JSON.parse(env.PRIVATE_CONFIG_JSON), files:paths};
  const contents = paths.map((_,file) => "type,name,url,status,note\r\n" +
    Array.from({length:300},(_,i)=>`web,虚构节目${file}-${i},https://example.invalid/f${file}/${i},test,${"x".repeat(150)}😀\r\n`).join(""));
  assert.ok(contents.reduce((n,s)=>n+bytes(s).length,0) <= 128*1024);
  const calls=[];
  const r=await handle(request("/catalog.json"),{...env,PRIVATE_CONFIG_JSON:JSON.stringify(c),APPROVED_LIVE_JSON:"[]"},async(url)=>{
    const filename=new URL(url).pathname.split("/").at(-1);
    const data=contents[paths.indexOf(filename)];
    assert.ok(data); calls.push(filename);
    return fixture(data,filename,{content:Buffer.from(data).toString("base64").replace(/.{1,60}/g,"$&\r\n")});
  });
  assert.equal(r.status,200); assert.deepEqual(calls,paths);
  const j=await r.json();
  assert.equal(j.rows.length,600); assert.deepEqual(j.channels,[]);
  assert.equal(j.rows[0].name,"虚构节目0-0");
  assert.equal(j.rows.at(-1).name,"虚构节目1-299");
  assert.equal(j.rows.at(-1).note,"x".repeat(150)+"😀");
});

test("authenticated readiness reports counts only, including cross-file dedup",async()=>{
  const {fetcher,calls}=mock();
  const c={...JSON.parse(env.PRIVATE_CONFIG_JSON),files:["directory.csv","another.csv"]};
  const r=await handle(request("/status.json"),{...env,PRIVATE_CONFIG_JSON:JSON.stringify(c)},fetcher);
  assert.equal(r.status,200);
  const body=await r.text();
  assert.deepEqual(JSON.parse(body),{status:"ready",files_read:2,bytes_read:2*bytes(csv).length,
    entries_before_cross_file_dedup:6,unique_entries:3,cross_file_duplicates:3,
    approved_channels:1,approved_lines:2,live_probe:"not_performed",cached:false});
  for (const value of [pass,token,"example.invalid","directory.csv","another.csv","合成频道","synthetic-repo"])
    assert.ok(!body.includes(value));
  assert.equal(calls.length,2);
  assert.match(r.headers.get("Content-Type"),/application\/json/);
  assert.match(r.headers.get("Cache-Control"),/no-store/);
  const head=await handle(request("/status.json",{method:"HEAD"}),env,fetcher);
  assert.equal(head.status,200); assert.equal(await head.text(),"");
  const empty=await handle(request("/status.json"),{...env,APPROVED_LIVE_JSON:"[]"},fetcher);
  assert.equal((await empty.json()).approved_lines,0);
});

test("status failure exposes only fixed stage codes after successful authentication",async()=>{
  const {fetcher,calls}=mock();
  const scenarios=[
    [{...env,APPROVED_LIVE_JSON:"not-json"},fetcher,"approval_config"],
    [env,async()=>new Response(pass+token+csv,{status:403}),"github_read"],
    [env,async()=>fixture("bad,header"),"csv_validation"],
    [{...env,APPROVED_LIVE_JSON:"{}"},fetcher,"approval_validation"]
  ];
  for (const [cfg,fetch,stage] of scenarios) {
    const r=await handle(request("/status.json"),cfg,fetch);
    assert.equal(r.status,503);
    assert.deepEqual(await r.json(),{status:"unavailable",stage,...(stage==="github_read"?{reason:"forbidden"}:{}),cached:false});
    const normal=await handle(request("/live.m3u"),cfg,fetch);
    assert.equal(normal.status,503);
    assert.equal(await normal.text(),"Private catalog unavailable; retry later");
  }
  const unauth=await handle(request("/status.json",{headers:{}}),{...env,APPROVED_LIVE_JSON:"not-json"},fetcher);
  assert.equal(unauth.status,401); assert.equal(await unauth.text(),"Authentication required");
  const badConfig=await handle(request("/status.json"),{...env,PRIVATE_CONFIG_JSON:"bad"},fetcher);
  assert.equal(badConfig.status,503); assert.deepEqual(await badConfig.json(),{status:"setup_required",code:"private_config",cached:false});
  assert.ok(calls.length>0);
});

test("device passwords accept visible punctuation and UTF-8; short and invalid passwords fail closed",async()=>{
  const {fetcher,calls}=mock();
  const valid=["7a@K!9b#P2v$X8zQ", "7a@K！9b#P2v$X8zQ", "安全測試用字串7a!K9P2vQ"];
  for (const pw of valid) {
    assert.ok([...pw].length>=16);
    const cfg={...env,DEVICE_PASSWORD:pw};
    const header="Basic "+Buffer.from("mytv:"+pw,"utf8").toString("base64");
    const r=await handle(request("/status.json",{headers:{Authorization:header}}),cfg,fetcher);
    assert.equal(r.status,200);
    assert.equal((await r.json()).status,"ready");
    assert.equal((await handle(request("/",{headers:{}}),cfg,fetcher)).status,401);
    assert.equal((await handle(request("/",{headers:{Authorization:header.slice(0,-4)+"AAAA"}}),cfg,fetcher)).status,401);
  }
  const before=calls.length;
  for(const pw of ["short!pw10","123456789012345","16 chars with space!","abcDEF1234567890\n","abcDEF1234567890\u200b"]) {
    assert.equal((await handle(request(),{...env,DEVICE_PASSWORD:pw},fetcher)).status,503);
  }
  assert.equal((await handle(request(),{...env,GITHUB_TOKEN:"synthetic!",DEVICE_PASSWORD:valid[0]},fetcher)).status,401);
  assert.equal(calls.length,before);
});

test("setup diagnostic is coarse; GitHub credential format is only reported after login",async()=>{
  const {fetcher,calls}=mock();
  const badPassword={...env,DEVICE_PASSWORD:"short!"};
  const setup=await handle(request("/status.json",{headers:{}}),badPassword,fetcher);
  assert.equal(setup.status,503);
  assert.deepEqual(await setup.json(),{status:"setup_required",code:"device_password",cached:false});
  assert.equal(await (await handle(request("/",{headers:{}}),badPassword,fetcher)).text(),"Private catalog unavailable; retry later");
  const badToken={...env,GITHUB_TOKEN:"invalid!"};
  const unauth=await handle(request("/status.json",{headers:{}}),badToken,fetcher);
  assert.equal(unauth.status,401);
  const authorized=await handle(request("/status.json"),badToken,fetcher);
  assert.equal(authorized.status,503);
  assert.deepEqual(await authorized.json(),{status:"unavailable",stage:"github_token",cached:false});
  assert.equal(calls.length,0);
  const padded=await handle(request("/status.json"),{...env,GITHUB_TOKEN:" "+token+"\n"},fetcher);
  assert.equal(padded.status,200);
  assert.equal(calls.length,1);
});

test("public health endpoint only reports login readiness, never reads GitHub",async()=>{
  const {fetcher,calls}=mock();
  for(const [cfg,status,expected] of [[env,200,"ready_for_login"],[{...env,DEVICE_PASSWORD:"short!"},503,"device_password"],[{...env,PRIVATE_CONFIG_JSON:"bad"},503,"private_config"]]) {
    const r=await handle(request("/healthz",{headers:{}}),cfg,fetcher);
    assert.equal(r.status,status);
    const body=await r.text();
    assert.deepEqual(JSON.parse(body),{service:"mytv-private",revision:"setup-check-v1",status:expected,cached:false});
    for(const secret of [pass,token,"synthetic-owner","directory.csv","example.invalid"]) assert.ok(!body.includes(secret));
  }
  assert.equal((await handle(request("/healthz?x=1"),env,fetcher)).status,400);
  assert.equal((await handle(request("/healthz",{method:"POST"}),env,fetcher)).status,405);
  assert.equal((await handle(new Request("https://other.example.invalid/healthz"),env,fetcher)).status,404);
  assert.equal(calls.length,0);
});

test("browser form login issues a bounded secure session; cookie authenticates without Basic",async()=>{
 const {fetcher,calls}=mock();
 const open=await handle(request("/login",{headers:{}}),env,fetcher);
 assert.equal(open.status,200);assert.match(await open.text(),/type="password"/);
 assert.match(open.headers.get("Content-Security-Policy"),/form-action 'self'/);
 assert.equal(open.headers.get("WWW-Authenticate"),null);
 const root=await handle(request("/",{headers:{Accept:"text/html"}}),env,fetcher);
 assert.equal(root.status,303);assert.equal(root.headers.get("Location"),"/login");
 function submit(password,origin=base){
  return request("/login",{method:"POST",headers:{Origin:origin,"Content-Type":"application/x-www-form-urlencoded"},body:new URLSearchParams({password}).toString()});
 }
 const bad=await handle(submit("not-the-right-password"),env,fetcher);
 assert.equal(bad.status,403);assert.equal(bad.headers.get("Set-Cookie"),null);
 assert.equal((await handle(submit(pass,"https://evil.example.invalid"),env,fetcher)).status,403);
 const good=await handle(submit(pass),env,fetcher);
 assert.equal(good.status,303);
 assert.equal(good.headers.get("Location"),"/status.json");
 const full=good.headers.get("Set-Cookie");
 assert.match(full,/^__Host-mytv_session=\d{10}\.[a-f0-9]{32}\.[a-f0-9]{64}; Path=\/; Secure; HttpOnly; SameSite=Strict; Max-Age=43200$/);
 assert.ok(!full.includes(pass)&&!full.includes(token));
 const session=full.split(";")[0];
 assert.equal(calls.length,0);
 const ready=await handle(request("/status.json",{headers:{Cookie:session}}),env,fetcher);
 assert.equal(ready.status,200);assert.equal((await ready.json()).status,"ready");
 const altered=session.slice(0,-1)+(session.endsWith("0")?"1":"0");
 assert.equal((await handle(request("/status.json",{headers:{Cookie:altered}}),env,fetcher)).status,401);
 assert.equal((await handle(request("/status.json",{headers:{Cookie:session}}),{...env,DEVICE_PASSWORD:"different-password-123456"},fetcher)).status,401);
 const out=await handle(request("/logout",{method:"POST",headers:{Origin:base,Cookie:session}}),env,fetcher);
 assert.equal(out.status,303);assert.match(out.headers.get("Set-Cookie"),/Max-Age=0$/);
 assert.equal(calls.length,1);
});
test("form accepts UTF-8 password and rejects oversized or cross-origin payloads",async()=>{
 const {fetcher,calls}=mock(),pw="9A!bC3d！E4fG5hJK";
 const cfg={...env,DEVICE_PASSWORD:pw};
 const submit=(body,headers={})=>request("/login",{method:"POST",headers:{Origin:base,"Content-Type":"application/x-www-form-urlencoded",...headers},body});
 const good=await handle(submit(new URLSearchParams({password:pw}).toString()),cfg,fetcher);
 assert.equal(good.status,303);
 assert.equal((await handle(submit("password="+ "X".repeat(17000)),cfg,fetcher)).status,403);
 assert.equal((await handle(submit("password=abc&password=def"),cfg,fetcher)).status,403);
 assert.equal((await handle(submit("password=x",{Origin:"https://evil.example.invalid"}),cfg,fetcher)).status,403);
 assert.equal(calls.length,0);
});

test("GitHub read diagnostics classify failures without exposing response bodies or credentials",async()=>{
  for(const [status,reason] of [[401,"unauthorized"],[403,"forbidden"],[404,"not_found"],[429,"rate_limited"],[502,"upstream_unavailable"],[302,"unexpected_status"]]){
    const fetcher=async()=>new Response(token+pass+csv,{status});
    const r=await handle(request("/status.json"),env,fetcher);
    assert.equal(r.status,503);
    assert.deepEqual(await r.json(),{status:"unavailable",stage:"github_read",reason,cached:false});
    const normal=await handle(request("/"),env,fetcher);
    assert.equal(await normal.text(),"Private catalog unavailable; retry later");
  }
  for(const [fetcher,reason] of [[async()=>{throw new Error(token+pass);},"network"],[async()=>new Response("non-json:"+token),"invalid_response"]]){
    const r=await handle(request("/status.json"),env,fetcher);
    assert.deepEqual(await r.json(),{status:"unavailable",stage:"github_read",reason,cached:false});
  }
});

const kvFixture={schema:1,synthetic:true,entries:[
  {name:"Demo channel A",kind:"live",url:"https://example.invalid/demo-a.m3u8"},
  {name:"Demo channel B",kind:"live",url:"https://example.invalid/demo-b.m3u8"},
  {name:"Demo website",kind:"web",url:"https://example.invalid/demo-web"}
]};
const kvPath="/kv-demo-status.json";
test("KV demo loads only the synthetic fixture, without GitHub credentials or source disclosure",async()=>{
  const keys=[], {fetcher,calls}=mock();
  const e={...env,GITHUB_TOKEN:"invalid",DEMO_KV:{get:async k=>{keys.push(k);return JSON.stringify(kvFixture);}}};
  const r=await handle(request(kvPath,{headers:{}}),e,fetcher);
  assert.equal(r.status,200);
  assert.deepEqual(await r.json(),{status:"ready",stage:"kv_read",synthetic:true,entries:3,live:2,web:1,formats_verified:["html","json","m3u","txt","tvbox"]});
  assert.deepEqual(keys,["catalog-demo-v1"]);
  assert.equal(calls.length,0);
  assert.equal(r.headers.get("Cache-Control"),"private, no-store, max-age=0");
  const head=await handle(request(kvPath,{method:"HEAD",headers:{}}),e,fetcher);
  assert.equal(head.status,200);assert.equal(await head.text(),"");
});
test("KV demo fails closed on missing, malformed, unexpected or erroring data",async()=>{
  const {fetcher,calls}=mock();
  const external={...kvFixture,entries:kvFixture.entries.map((item,i)=>i===0?{...item,url:"https://other.invalid/private"}:item)};
  const cases=[undefined,{get:async()=>null},{get:async()=>"{bad"},{get:async()=>JSON.stringify(external)},
    {get:async()=>JSON.stringify({...kvFixture,private:"untrusted"})},
    {get:async()=>JSON.stringify({...kvFixture,synthetic:false})},
    {get:async()=>JSON.stringify({...kvFixture,entries:[]})},{get:async()=>"x".repeat(4097)},
    {get:async()=>{throw Error("sensitive upstream details");}}];
  for(const DEMO_KV of cases){
    const r=await handle(request(kvPath,{headers:{}}),{...env,DEMO_KV},fetcher);
    assert.equal(r.status,503);
    assert.deepEqual(await r.json(),{status:"unavailable",stage:"kv_demo"});
  }
  assert.equal(calls.length,0);
});
test("KV demo rejects unexpected origin, query and methods before reading KV",async()=>{
  let reads=0; const {fetcher,calls}=mock();
  const e={...env,DEMO_KV:{get:async()=>{reads++;return JSON.stringify(kvFixture);}}};
  for(const [r,want] of [[new Request("https://preview.example.invalid"+kvPath),404],
      [request(kvPath+"?test=1"),400],[request(kvPath,{method:"POST"}),405]]) {
    assert.equal((await handle(r,e,fetcher)).status,want);
  }
  assert.equal(reads,0);assert.equal(calls.length,0);
});
test("KV binding does not bypass authentication or replace private catalog data",async()=>{
  let reads=0;const {fetcher,calls}=mock();
  const e={...env,DEMO_KV:{get:async()=>{reads++;return JSON.stringify(kvFixture);}}};
  for(const path of ["/","/status.json","/catalog.json","/live.m3u","/live.txt","/tvbox.json"]){
    assert.equal((await handle(request(path,{headers:{}}),e,fetcher)).status,401);
  }
  assert.equal((await handle(request("/catalog.json"),e,fetcher)).status,200);
  assert.equal(reads,0);assert.equal(calls.length,1);
});

test("authenticated KV preview renders the same routes with isolated navigation and downloads",async()=>{
  let reads=0;const {calls,fetcher}=mock();
  const e={...env,GITHUB_TOKEN:"invalid",APPROVED_LIVE_JSON:undefined,DEMO_KV:{get:async k=>{
    reads++;assert.equal(k,"catalog-demo-v1");return JSON.stringify(kvFixture);
  }},PRIVATE_CATALOG_KV:{get:async()=>{throw Error("must not access private KV");}},CATALOG_BACKEND:"kv"};
  const prefix="/kv-preview";
  for(const p of ["/","/catalog.json","/status.json","/live.m3u","/live.txt","/tvbox.json","/download/live.m3u"]){
    assert.equal((await handle(request(prefix+p,{headers:{}}),e,fetcher)).status,401);
  }
  assert.equal(reads,0);
  const page=await handle(request(prefix+"/"),e,fetcher);
  assert.equal(page.status,200);const html=await page.text();
  assert.match(html,/仅虚构数据，不可播放/);assert.match(html,/href="\/kv-preview\/live.m3u"/);
  const directory=await (await handle(request(prefix+"/catalog.json"),e,fetcher)).json();
  assert.equal(directory.rows.length,3);assert.equal(directory.channels[0].channels.length,2);
  const stat=await (await handle(request(prefix+"/status.json"),e,fetcher)).json();
  assert.equal(stat.backend,"kv-demo");assert.equal(stat.synthetic,true);assert.equal(stat.approved_lines,2);
  const m3u=await (await handle(request(prefix+"/live.m3u"),e,fetcher)).text();
  const txt=await (await handle(request(prefix+"/live.txt"),e,fetcher)).text();
  assert.match(m3u,/^#EXTM3U\n/);assert.match(txt,/虚构测试,#genre#/);
  for(const row of kvFixture.entries.slice(0,2)){assert.ok(m3u.includes(row.url));assert.ok(txt.includes(row.url));}
  assert.ok(!m3u.includes(kvFixture.entries[2].url));assert.ok(!txt.includes(kvFixture.entries[2].url));
  const box=await (await handle(request(prefix+"/tvbox.json"),e,fetcher)).json();
  assert.deepEqual(box.lives.map(v=>v.url),[base+prefix+"/live.txt",base+prefix+"/live.m3u"]);
  const download=await handle(request(prefix+"/download/live.m3u"),e,fetcher);
  assert.equal(download.headers.get("Content-Disposition"),'attachment; filename="demo-live.m3u"');
  assert.equal(await download.text(),m3u);assert.equal(calls.length,0);
});
test("KV preview browser login uses existing secure password and session, then returns to preview",async()=>{
  const {calls,fetcher}=mock();
  const e={...env,GITHUB_TOKEN:"invalid",DEMO_KV:{get:async()=>JSON.stringify(kvFixture)}};
  const unauth=await handle(request("/kv-preview/",{headers:{Accept:"text/html"}}),e,fetcher);
  assert.equal(unauth.status,303);assert.equal(unauth.headers.get("Location"),"/kv-preview/login");
  const form=await handle(request("/kv-preview/login",{headers:{}}),e,fetcher);
  assert.equal(form.status,200);assert.match(await form.text(),/action="\/kv-preview\/login"/);
  const makePost=(password,origin=base)=>request("/kv-preview/login",{method:"POST",
    headers:{Origin:origin,"Content-Type":"application/x-www-form-urlencoded"},
    body:new URLSearchParams({password})});
  assert.equal((await handle(makePost("bad"),e,fetcher)).status,403);
  assert.equal((await handle(makePost(pass,"https://other.invalid"),e,fetcher)).status,403);
  const login=await handle(makePost(pass),e,fetcher);
  assert.equal(login.status,303);assert.equal(login.headers.get("Location"),"/kv-preview/");
  const cookie=login.headers.get("Set-Cookie");assert.match(cookie,/Secure; HttpOnly; SameSite=Strict/);
  const page=await handle(request("/kv-preview/",{headers:{Cookie:cookie.split(";")[0]}}),e,fetcher);
  assert.equal(page.status,200);assert.match(await page.text(),/MyTV KV 虚构测试目录/);
  assert.equal(calls.length,0);
});
const kvRealFixture={schema:1,synthetic:false,entries:[
  {kind:"live",name:"Synthetic test",group:"Test",url:"https://example.org/test-fixture.m3u8",priority:5,
    authorization_note:"synthetic unit test only; no media access"},
  {kind:"web",name:"Test site",url:"https://example.org/test-fixture",authorization_note:"synthetic unit test only"}
]};
test("opt-in private KV backend keeps original routes and needs no GitHub token",async()=>{
  let keys=[];const {calls,fetcher}=mock();
  const e={...env,GITHUB_TOKEN:undefined,APPROVED_LIVE_JSON:undefined,CATALOG_BACKEND:"kv",
    PRIVATE_CATALOG_KV:{get:async k=>{keys.push(k);return JSON.stringify(kvRealFixture);}}};
  for(const p of ["/","/status.json","/catalog.json","/live.m3u","/live.txt","/tvbox.json"])
    assert.equal((await handle(request(p,{headers:{}}),e,fetcher)).status,401);
  assert.deepEqual(keys,[]);
  const stat=await (await handle(request("/status.json"),e,fetcher)).json();
  assert.equal(stat.backend,"kv");assert.equal(stat.synthetic,false);assert.equal(stat.unique_entries,2);assert.equal(stat.approved_lines,1);
  const page=await (await handle(request("/"),e,fetcher)).text();assert.match(page,/href="\/live.m3u"/);
  const m3u=await (await handle(request("/live.m3u"),e,fetcher)).text();
  assert.equal(m3u,"#EXTM3U\n#EXTINF:-1 group-title=\"Test\",Synthetic test\nhttps://example.org/test-fixture.m3u8\n");
  const txt=await (await handle(request("/live.txt"),e,fetcher)).text();
  assert.equal(txt,"Test,#genre#\nSynthetic test,https://example.org/test-fixture.m3u8\n");
  assert.ok(keys.every(k=>k==="catalog-v1"));assert.equal(calls.length,0);
});
test("private KV rejects malformed, unapproved, or synthetic values; no fallback or leakage",async()=>{
  const {calls,fetcher}=mock(),entry=kvRealFixture.entries[0];
  const samples=[null,"bad",JSON.stringify(kvFixture),
    JSON.stringify({...kvRealFixture,entries:[{...entry,authorization_note:""}]}),
    JSON.stringify({...kvRealFixture,entries:[{...entry,url:"https://example.invalid/fake"}]}),
    JSON.stringify({...kvRealFixture,entries:[{...entry,priority:-1}]}),
    JSON.stringify({...kvRealFixture,entries:[{...entry,extra:"should fail"}]}),
    JSON.stringify({...kvRealFixture,entries:[{...entry,url:"javascript:alert(1)"}]})];
  for(const value of samples){
    const e={...env,CATALOG_BACKEND:"kv",PRIVATE_CATALOG_KV:{get:async()=>value}};
    const r=await handle(request("/status.json"),e,fetcher);
    assert.equal(r.status,503);assert.deepEqual(await r.json(),{status:"unavailable",stage:"kv_read",cached:false});
  }
  assert.equal(calls.length,0);
});
test("valid empty private KV is explicitly empty; default backend does not read private KV",async()=>{
  const {calls,fetcher}=mock();
  let reads=0;const binding={get:async()=>{reads++;return JSON.stringify({schema:1,synthetic:false,entries:[]});}};
  const e={...env,PRIVATE_CATALOG_KV:binding,CATALOG_BACKEND:"kv"};
  const html=await (await handle(request("/"),e,fetcher)).text();assert.match(html,/尚未导入已授权资源/);
  assert.equal(await (await handle(request("/live.m3u"),e,fetcher)).text(),"#EXTM3U\n");
  const before=reads;const r=await handle(request("/catalog.json"),{...env,PRIVATE_CATALOG_KV:binding},fetcher);
  assert.equal(r.status,200);assert.equal(reads,before);assert.equal(calls.length,1);
});

test("private KV status checks the formal store before cutover, without revealing source addresses",async()=>{
  const {calls,fetcher}=mock();const keys=[];
  const e={...env,GITHUB_TOKEN:"invalid",PRIVATE_CATALOG_KV:{get:async k=>{keys.push(k);return JSON.stringify(kvRealFixture);}},
    DEMO_KV:{get:async()=>{throw Error("wrong namespace");}}};
  const unauth=await handle(request("/kv-private-status.json",{headers:{}}),e,fetcher);
  assert.equal(unauth.status,401);assert.equal(keys.length,0);
  const aliases=[["/kv-preview/kv-private-status.json",404],["/kv-private-status.json?q=1",400]];
  for(const [path,status] of aliases)assert.equal((await handle(request(path),e,fetcher)).status,status);
  assert.equal((await handle(request("/kv-private-status.json",{method:"POST"}),e,fetcher)).status,405);
  assert.equal(keys.length,0);
  const response=await handle(request("/kv-private-status.json"),e,fetcher);
  assert.equal(response.status,200);const body=await response.text();
  const j=JSON.parse(body);assert.equal(j.backend,"kv");assert.equal(j.active,false);
  assert.equal(j.unique_entries,2);assert.equal(j.approved_lines,1);assert.equal(j.synthetic,false);
  for(const row of kvRealFixture.entries)assert.ok(!body.includes(row.url)&&!body.includes(row.authorization_note));
  assert.equal(response.headers.get("Cache-Control"),"private, no-store, max-age=0");
  assert.deepEqual(keys,["catalog-v1"]);assert.equal(calls.length,0);
  const active=await (await handle(request("/kv-private-status.json"),{...e,CATALOG_BACKEND:"kv"},fetcher)).json();
  assert.equal(active.active,true);
});
test("formal KV status recognizes an empty initialized store and rejects invalid data without fallbacks",async()=>{
  const {calls,fetcher}=mock();let demoReads=0;
  const e={...env,GITHUB_TOKEN:"invalid",DEMO_KV:{get:async()=>{demoReads++;return JSON.stringify(kvFixture);}}};
  const empty=await handle(request("/kv-private-status.json"),{...e,PRIVATE_CATALOG_KV:{get:async()=>JSON.stringify({schema:1,synthetic:false,entries:[]})}},fetcher);
  assert.equal(empty.status,200);const stat=await empty.json();assert.equal(stat.unique_entries,0);assert.equal(stat.approved_lines,0);assert.equal(stat.active,false);
  for(const value of [null,"bad",JSON.stringify(kvFixture)]){
    const r=await handle(request("/kv-private-status.json"),{...e,PRIVATE_CATALOG_KV:{get:async()=>value}},fetcher);
    assert.equal(r.status,503);assert.deepEqual(await r.json(),{status:"unavailable",stage:"kv_read",cached:false});
  }
  const unavailable=await handle(request("/kv-private-status.json"),e,fetcher);
  assert.equal(unavailable.status,503);assert.equal(calls.length,0);assert.equal(demoReads,0);
});
