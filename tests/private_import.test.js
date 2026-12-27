"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,"../site/private-import.html"),"utf8");
const parser=html.match(/<script id="csv-parser">([\s\S]*?)<\/script>/)[1];
const context=vm.createContext({URL});
vm.runInContext(parser,context);
const parse=s=>JSON.parse(JSON.stringify(context.parseCsv(s)));
const header="type,name,url,status,note\n";
test("BOM, CRLF, Unicode, quoted comma and newline",()=>{
  const r=parse("\uFEFFtype,name,url,status,note\r\n直播,测试,https://example.invalid/live,待确认,\"第一行,字段\n第二行\"\r\n");
  assert.equal(r.rows[0].note,"第一行,字段\n第二行");assert.equal(r.rows[0].type,"直播");assert.equal(r.skipped,0);
});
test("reordered header and doubled quotes",()=>{
  const r=parse('name,type,note,status,url\n"Test ""One""",TV,notes,unknown,https://example.invalid/config\n');
  assert.equal(r.rows[0].name,'Test "One"');assert.equal(r.rows[0].url,"https://example.invalid/config");
});
test("exact URLs de-duplicate without marking source as approved",()=>{
  const r=parse(header+"live,Line A,https://example.invalid/a,待验证,notes\nlive,Line B,https://example.invalid/a,备用,notes\nlive,Mirror,https://example.invalid/b,待验证,notes\n");
  assert.equal(r.duplicates,1);assert.equal(r.rows.length,2);assert.equal(r.rows[0].status,"待验证");
});
test("reject invalid or credential URLs, keep safe HTTP(S) entries as text",()=>{
  const r=parse(header+"live,A,javascript:alert(1),x,x\nlive,B,https://user:pass@example.invalid/x,x,x\nlive,C,https:/example.invalid/x,x,x\nlive,D,http://example.invalid/x,x,x\nlive,E,https://example.invalid/bad url,x,x\nmalformed,row\n");
  assert.equal(r.rows.length,1);assert.equal(r.skipped,5);assert.equal(r.rows[0].url,"http://example.invalid/x");
});
test("CSV accepts external markup as inert text, not HTML",()=>{
  const r=parse(header+"live,<img src=x>,https://example.invalid/a,unknown,<script>alert(1)</script>\n");
  assert.equal(r.rows[0].name,"<img src=x>");assert.equal(r.rows[0].note,"<script>alert(1)</script>");
  assert.match(html,/e\.textContent=text/);assert.doesNotMatch(html,/\.innerHTML\s*=/);
});
test("reject malformed or unexpected headers and quotes",()=>{
  for(const doc of ["","a,b\n1,2", "type,name,url,status,status\n",header+'live,"unclosed',header+'live,"bad"tail,x,x,x'])assert.throws(()=>parse(doc));
});
test("limit input, fields and rows",()=>{
  assert.throws(()=>parse("x".repeat(2*1024*1024+1)),/文件过大/);
  assert.throws(()=>parse(header+"live,"+"a".repeat(16385)+",https://example.invalid/a,x,x"),/字段过长/);
  assert.throws(()=>parse(header+"live,A,https://example.invalid/a,x,x\n".repeat(10001)),/行数过多/);
});
test("private tool network and storage isolation",()=>{
  assert.match(html,/default-src 'none'/);assert.match(html,/connect-src 'none'/);assert.match(html,/media-src 'none'/);
  assert.match(html,/form-action 'none'/);assert.doesNotMatch(html,/<script[^>]+src=|\bfetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|indexedDB|sendBeacon/);
  assert.match(html,/window\.addEventListener\("pagehide",clearAll\)/);
  for(const script of html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g))assert.doesNotThrow(()=>new vm.Script(script[1]));
});
