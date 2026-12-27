"""Validate the generated subscription files before publishing; verify deployed bytes afterward.

Only checks the project's files, never opens channel streams or media segments.
"""
import argparse, hashlib, json, os, re, time
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
import mytv

MAX_BYTES=8*1024*1024
LIVE_M3U=("live.m3u","live.m3u8","compat.m3u")
LIVE_TXT=("live.txt","compat.txt","compat-group.txt")
TEST_M3U=("test.m3u","compat-test.m3u")
TEST_TXT=("test.txt","compat-test.txt","compat-test-group.txt")

def bounded(path):
    with path.open("rb") as f: data=f.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES: raise ValueError(f"Output exceeds size limit: {path.name}")
    return data

def read_json(path):
    return json.loads(bounded(path).decode("utf-8"))

def strict_m3u(text,ordered=False):
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    if not lines or not lines[0].startswith("#EXTM3U"): raise ValueError("Missing M3U header")
    result=[];pending=False
    for line in lines[1:]:
        if line.startswith("#EXT-X-"): raise ValueError("HLS media manifest instead of channel list")
        if line.startswith("#EXTINF:"):
            if pending or "," not in line: raise ValueError("Invalid EXTINF record")
            pending=True
        elif line.startswith("#"): continue
        elif pending and mytv.safe_url(line,True):
            result.append(line);pending=False
        else: raise ValueError("Unexpected line or invalid channel URL")
    if pending: raise ValueError("Missing channel URL")
    return result if ordered else Counter(result)

def strict_txt(text,ordered=False):
    urls=[]
    for line in text.splitlines():
        if not line.strip(): continue
        if "," not in line: raise ValueError("Missing TXT separator")
        name,url=line.split(",",1)
        if not name.strip(): raise ValueError("Missing TXT display name")
        if url=="#genre#": continue
        if not mytv.safe_url(url,True): raise ValueError("Invalid TXT channel URL")
        urls.append(url)
    return urls if ordered else Counter(urls)

def equal(got,expected,path):
    if got!=expected: raise ValueError(f"{path}: channel membership differs from generated state")

def verify_local(out,state,config,run_id="",attempt=""):
    # Pages uploads the entire directory, not just the listed subscription files.
    # Fail closed on any stray file, directory or symlink (including private data).
    allowed=set(LIVE_M3U+LIVE_TXT+TEST_M3U+TEST_TXT+("reachable.m3u","tvbox.json","tvbox-legacy.json","status.json","index.html","private-import.html","health.json",".nojekyll"))
    if any(path.name not in allowed or path.is_symlink() or not path.is_file() for path in out.iterdir()):
        raise ValueError("Unexpected file in public output; publication blocked")
    authorized={c["id"] for c in config["sources"] if c.get("rights")=="public-authorized"}
    included=[c for c in state["channels"] if c["included"]]
    if any(c["source"] not in authorized or not mytv.safe_url(c["url"],bool(c.get("allow_http"))) for c in included):
        raise ValueError("Unexpected or invalid source in export state")
    expected=Counter(c["url"] for c in included)
    reachable=Counter(c["url"] for c in included if c["state"]=="reachable")
    samples=Counter(s["url"] for s in state.get("test_streams",[]) if s["state"] in ("reachable","response_only"))
    if set(expected)&set(samples): raise ValueError("Test stream overlaps formal subscription")
    names=[]
    for paths,parser,goal in [(LIVE_M3U,strict_m3u,expected),(LIVE_TXT,strict_txt,expected),
                               (("reachable.m3u",),strict_m3u,reachable),
                               (TEST_M3U,strict_m3u,samples),(TEST_TXT,strict_txt,samples)]:
        for name in paths:
            equal(parser(bounded(out/name).decode("utf-8")),goal,name)
            names.append(name)
    # All live formats must preserve preference order. Legacy groups are checked below.
    ordered=[c["url"] for c in included]
    for paths,parser in [(LIVE_M3U,strict_m3u),(LIVE_TXT,strict_txt)]:
        for name in paths:
            if parser(bounded(out/name).decode("utf-8"),ordered=True)!=ordered:
                raise ValueError(f"{name}: preferred line order differs")
    if strict_m3u(bounded(out/"reachable.m3u").decode("utf-8"),ordered=True)!=[c["url"] for c in included if c["state"]=="reachable"]:
        raise ValueError("Reachable playlist order differs")
    if bounded(out/"live.m3u")!=bounded(out/"live.m3u8"): raise ValueError("M3U variants mismatch")
    base=config.get("public_base_url","").rstrip("/")+"/"
    if not mytv.safe_url(base): raise ValueError("Missing public site base")
    modern=read_json(out/"tvbox.json")
    if set(modern)!={"sites","parses","flags","lives"} or any(modern[key]!=[] for key in ("sites","parses","flags")):
        raise ValueError("Unexpected TVBox config extensions")
    if Counter(x.get("url") for x in modern["lives"] if x.get("type")==0)!=Counter(urljoin(base,x) for x in ("live.txt","live.m3u","compat-group.txt")) or len(modern["lives"])!=3:
        raise ValueError("TVBox JSON references incorrect playlists")
    legacy=read_json(out/"tvbox-legacy.json")
    if set(legacy)!={"sites","parses","flags","lives"} or any(legacy[key]!=[] for key in ("sites","parses","flags")):
        raise ValueError("Unexpected legacy TVBox config extensions")
    legacy_urls=Counter(u for g in legacy["lives"] for c in g["channels"] for u in c["urls"])
    equal(legacy_urls,expected,"tvbox-legacy.json")
    expected_groups={}
    for c in included:
        expected_groups.setdefault((c["group"],c["name"]),[]).append(c["url"])
    actual_groups=[((g["group"],c["name"]),c["urls"]) for g in legacy["lives"] for c in g["channels"]]
    if actual_groups!=list(expected_groups.items()):
        raise ValueError("Legacy TVBox groups or line order differ")
    status=read_json(out/"status.json")
    if status.get("updated_at")!=state["updated_at"] or not status.get("tvbox_configs"):
        raise ValueError("Generated dashboard status differs")
    equal(Counter(c["url"] for c in status["channels"] if c["included"]),expected,"status.json")
    page=bounded(out/"index.html").decode("utf-8")
    embedded=re.search(r'<script id="dataset" type="application/json">(.*?)</script>',page,re.S)
    if not embedded or json.loads(embedded.group(1))!=status: raise ValueError("Dashboard data differs")
    if bounded(out/"private-import.html")!=bounded(mytv.ROOT/"site/private-import.html"):
        raise ValueError("Private importer differs from generic source template")
    names+=["tvbox.json","tvbox-legacy.json","status.json","index.html","private-import.html"]
    report={"schema":1,"generated_at":state["updated_at"],"run_id":str(run_id),"run_attempt":str(attempt),
            "status":"validated_before_publish","formal_entries":sum(expected.values()),"reachable_entries":sum(reachable.values()),
            "test_entries":sum(samples.values()),"official_web_entries":len(status.get("official_resources",[])),
            "note":"Structure and agreement of project files only. Not proof of video playback, local network compatibility or rights.",
            "files":{name:{"sha256":hashlib.sha256(bounded(out/name)).hexdigest(),"bytes":len(bounded(out/name))} for name in names}}
    (out/"health.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    return report

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise ValueError("Unexpected redirect from project site")

def fetch_own(base,name,run_tag):
    allowed=set(LIVE_M3U+LIVE_TXT+TEST_M3U+TEST_TXT+("reachable.m3u","tvbox.json","tvbox-legacy.json","status.json","index.html","private-import.html","health.json"))
    if name not in allowed: raise ValueError("Unexpected project file name")
    p=urlsplit(base)
    if p.scheme!="https" or not p.hostname or not p.hostname.endswith(".github.io") or p.query or p.fragment or p.username or p.password or p.port not in (None,443):
        raise ValueError("Expected HTTPS GitHub Pages base URL")
    op=build_opener(ProxyHandler({}),NoRedirect())
    url=urljoin(base.rstrip("/")+"/",name)+"?mytv_check="+run_tag
    with op.open(Request(url,headers={"User-Agent":"MyTVCloud-deployment-check/1.0","Cache-Control":"no-cache","Accept-Encoding":"identity"}),timeout=10) as r:
        data=r.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES: raise ValueError("Project file exceeds size cap")
    return data

def verify_remote(base,run_id,attempt,fetcher=fetch_own):
    tag=str(run_id)+"-"+str(attempt)
    if not re.fullmatch(r"[0-9]+-[0-9]+",tag): raise ValueError("Invalid workflow run tag")
    report=json.loads(fetcher(base,"health.json",tag))
    if report.get("run_id")!=str(run_id) or report.get("run_attempt")!=str(attempt) or report.get("status")!="validated_before_publish":
        raise ValueError("New deployment health report not visible yet")
    required=set(LIVE_M3U+LIVE_TXT+TEST_M3U+TEST_TXT+("reachable.m3u","tvbox.json","tvbox-legacy.json","status.json","index.html","private-import.html"))
    if set(report["files"])!=required: raise ValueError("Health report file list mismatch")
    for name,expected in report["files"].items():
        data=fetcher(base,name,tag)
        if len(data)!=expected["bytes"] or hashlib.sha256(data).hexdigest()!=expected["sha256"]:
            raise ValueError(f"Deployed {name} does not match validated artifact")
    return report

def main():
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["local","remote"]);p.add_argument("--out",type=Path,default=Path("public"));p.add_argument("--state",type=Path,default=Path("data/state.json"));p.add_argument("--config",type=Path,default=Path("config.json"));a=p.parse_args()
    config=read_json(a.config);run_id=os.environ.get("GITHUB_RUN_ID","");attempt=os.environ.get("GITHUB_RUN_ATTEMPT","")
    if a.mode=="local": report=verify_local(a.out,read_json(a.state),config,run_id,attempt)
    else:
        for i in range(5):
            try: report=verify_remote(config["public_base_url"],run_id,attempt);break
            except (ValueError,OSError,KeyError) as exc:
                if i==4: raise
                print("Waiting for current Pages deployment:",type(exc).__name__,flush=True);time.sleep(8)
    print(json.dumps({"mode":a.mode,"validated_files":len(report["files"]),"formal_entries":report["formal_entries"],"official_web_entries":report["official_web_entries"]}))

if __name__=="__main__":main()

