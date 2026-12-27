// Test-only loopback transport for the actual Worker handle().
// All catalog data and credentials below are intentionally fictional.
// This does not exercise Cloudflare, TLS, DNS, or any private GitHub repo.
import http from "node:http";
import {readFileSync, writeFileSync} from "node:fs";
import assert from "node:assert/strict";
import {handle} from "../private_worker.mjs";

const [portFile, modeFile] = process.argv.slice(2);
if (!portFile || !modeFile) throw new Error("Test paths required");
const base = "https://worker-fixture.example.invalid";
const password = "browser-synthetic-device-password-000000000";
const token = "browser-synthetic-github-token-000000000000";
const a = "https://example.invalid/primary.m3u8", b = "https://example.invalid/backup.m3u8";
const csv = "type,name,url,status,note\nlive,虚构频道," + b + ",fixture,备用\n" +
  "live,虚构频道," + a + ",fixture,首选\n" +
  "web,<script>synthetic</script>,https://example.invalid/official,fixture,<img src=x>\n" +
  "live,未批准线路,https://example.invalid/unapproved.m3u8,fixture,不导出\n";
const approve = (url, priority) => ({kind:"direct-live",name:"虚构频道",group:"虚构组",
  url,priority,authorization_note:"synthetic only"});
const env = {
  PRIVATE_CONFIG_JSON: JSON.stringify({base_url:base,repository:"synthetic-owner/synthetic-repo",ref:"main",files:["fixture.csv"]}),
  DEVICE_PASSWORD: password, GITHUB_TOKEN: token,
  APPROVED_LIVE_JSON: JSON.stringify([approve(b,20),approve(a,10),approve(a,30)]),
};

// Strict fake fetcher; NEVER falls back to the network.
async function fixtureFetch(url, opts) {
  assert.equal(url, "https://api.github.com/repos/synthetic-owner/synthetic-repo/contents/fixture.csv?ref=main");
  assert.equal(opts.method, "GET");
  assert.equal(opts.headers.Authorization, "Bearer "+token);
  assert.equal(opts.redirect, "error");
  assert.equal(opts.cache, "no-store");
  if (readFileSync(modeFile,"utf8") !== "ok") return new Response("synthetic unavailable", {status:503});
  return new Response(JSON.stringify({type:"file",encoding:"base64",path:"fixture.csv",
    size:Buffer.byteLength(csv),content:Buffer.from(csv).toString("base64")}),{status:200});
}

const server = http.createServer(async (req,res) => {
  try {
    if (req.headers.host !== "127.0.0.1:"+server.address().port || !req.url.startsWith("/") ||
        req.url.startsWith("//") || req.url.includes("\\")) {
      res.writeHead(400).end(); return;
    }
    // HTTP on loopback is only a test adapter. The real Worker retains its
    // HTTPS-only origin check, and does not know about this adapter.
    const request = new Request(base+req.url,{method:req.method,headers:req.headers});
    const response = await handle(request, env, fixtureFetch);
    const body = Buffer.from(await response.arrayBuffer());
    res.writeHead(response.status, Object.fromEntries(response.headers.entries()));
    res.end(body);
  } catch {
    res.writeHead(500,{"Content-Type":"text/plain","Cache-Control":"no-store"}).end("Synthetic adapter error");
  }
});
server.requestTimeout=10000;
server.listen(0,"127.0.0.1",()=>writeFileSync(portFile,String(server.address().port)));
