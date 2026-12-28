// Temporary synthetic test entrypoint, no real private data or outbound fetch.
// The fixture credentials are intentionally public, never use in production.
import {handle} from "../private_worker.mjs";

export const DEMO_PASSWORD = "mytv-synthetic-demo-password-00000000000000";
const DEMO_TOKEN = "mytv-synthetic-mock-token-0000000000000000";
const CSV = {
  "catalog.csv": "type,name,url,status,note\r\nlive,Demo channel,https://example.invalid/demo-a.m3u8,test,synthetic only\r\nlive,Demo channel,https://example.invalid/demo-b.m3u8,test,synthetic only\r\nweb,Demo website,https://example.invalid/web,test,not approved\r\n",
  "candidates.csv": "type,name,url,status,note\r\nweb,Demo website,https://example.invalid/web,test,duplicate\r\n"
};
const APPROVALS = ["a","b"].map((x,i)=>({kind:"direct-live",name:"Demo channel",group:"Synthetic test",url:"https://example.invalid/demo-"+x+".m3u8",priority:10+i,authorization_note:"Synthetic test fixture; not real media"}));

export default { async fetch(request) {
  // This temporary fixture permits the request origin, unlike production which fixes
  // the real worker origin in its secret configuration. No user data can enter this mode.
  const env = {
    PRIVATE_CONFIG_JSON: JSON.stringify({base_url:new URL(request.url).origin,repository:"synthetic-owner/synthetic-repo",ref:"main",files:Object.keys(CSV)}),
    DEVICE_PASSWORD: DEMO_PASSWORD, GITHUB_TOKEN: DEMO_TOKEN, APPROVED_LIVE_JSON: JSON.stringify(APPROVALS)
  };
  return handle(request,env,async(url,opts)=>{
    const u=new URL(url), file=u.pathname.split("/").at(-1);
    if(u.origin!=="https://api.github.com" || opts.method!=="GET" ||
        opts.headers.Authorization!=="Bearer "+DEMO_TOKEN || !Object.hasOwn(CSV,file))
      return new Response("Synthetic miss",{status:404});
    const csv=CSV[file];
    return new Response(JSON.stringify({type:"file",encoding:"base64",path:file,size:csv.length,content:btoa(csv)}),{status:200});
  });
}};
