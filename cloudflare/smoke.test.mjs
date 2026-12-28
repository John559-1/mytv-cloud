import test from "node:test";
import assert from "node:assert/strict";
import worker,{DEMO_PASSWORD} from "./smoke.mjs";
const origin="https://synthetic.example.invalid";
const req=(path, headers={})=>new Request(origin+path,{headers});
const auth={Authorization:"Bearer "+DEMO_PASSWORD};
test("synthetic cloud worker authenticates each route and hides data",async()=>{
  for(const path of ["/","/status.json","/catalog.json","/live.m3u","/live.txt","/tvbox.json","/tvbox-legacy.json","/download/live.m3u"]){
    const r=await worker.fetch(req(path)); assert.equal(r.status,401);assert.equal(await r.text(),"Authentication required");
  }
  const wrong=await worker.fetch(req("/status.json",{Authorization:"Bearer wrong"}));assert.equal(wrong.status,401);
});
test("synthetic cloud worker returns diagnostic counts and approved exports",async()=>{
  const r=await worker.fetch(req("/status.json",auth));assert.equal(r.status,200);
  const j=await r.json();assert.equal(j.files_read,2);assert.equal(j.unique_entries,3);assert.equal(j.cross_file_duplicates,1);
  assert.equal(j.approved_channels,1);assert.equal(j.approved_lines,2);assert.equal(j.live_probe,"not_performed");assert.equal(j.cached,false);
  const m3u=await worker.fetch(req("/live.m3u",auth));assert.equal(m3u.status,200);const body=await m3u.text();
  assert.match(body,/demo-a\.m3u8/);assert.match(body,/demo-b\.m3u8/);assert.ok(!body.includes("example.invalid/web"));
});
