const headers = {"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
function result(body,status=200) { return new Response(JSON.stringify(body,null,2)+"\n",{status,headers}); }
function validDemo(entry) {
  if (!entry || typeof entry.name!=="string" || !["live","web"].includes(entry.kind) || typeof entry.url!=="string") return false;
  try { const u=new URL(entry.url); return u.protocol==="https:" && u.hostname==="example.invalid" && !u.username && !u.password; } catch { return false; }
}
export default {
  async fetch(request,env) {
    const u=new URL(request.url);
    if (request.method!=="GET") return result({status:"method_not_allowed"},405);
    if (u.pathname!=="/" && u.pathname!=="/status.json") return result({status:"not_found"},404);
    if (u.search) return result({status:"query_not_supported"},400);
    try {
      const raw=await env.DEMO_KV.get("catalog-demo-v1");
      if (typeof raw!=="string" || raw.length>16000) return result({status:"unavailable",stage:"kv_read"},503);
      const data=JSON.parse(raw);
      if (data.schema!==1 || data.synthetic!==true || !Array.isArray(data.entries) || data.entries.length!==3 || !data.entries.every(validDemo)) return result({status:"unavailable",stage:"demo_validation"},503);
      return result({status:"ready",stage:"kv_read",synthetic:true,entries:data.entries.length,playable:false});
    } catch { return result({status:"unavailable",stage:"kv_read"},503); }
  }
};
