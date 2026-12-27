#!/usr/bin/env python3
"""MyTV Cloud: authorized public IPTV manifests, not a video proxy."""
from __future__ import annotations
import argparse, concurrent.futures, datetime as dt, hashlib, ipaddress, json, os, re, socket, time, unicodedata
from pathlib import Path
from urllib.parse import urlsplit, urljoin, parse_qsl
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent
ATTR = re.compile(r'([\w-]+)="([^"]*)"')
SECRET_KEYS = re.compile(r'(^|[-_])(token|auth|password|secret|apikey|api_key|signature|session|credential|jwt|sig)([-_]|$)', re.I)
GROUPS = ("央视", "地方卫视", "港澳台", "动漫", "海外", "电影电视剧", "其他")
UTC = dt.timezone.utc

def now():
    return dt.datetime.now(UTC).isoformat(timespec="seconds")

def age_hours(timestamp):
    try: return (dt.datetime.now(UTC) - dt.datetime.fromisoformat(timestamp)).total_seconds()/3600
    except (ValueError, TypeError): return float("inf")

def clean(s):
    return re.sub(r'[\x00-\x1f\x7f"]', ' ', str(s or '')).strip()

def safe_url(s, allow_http=False):
    if not isinstance(s, str) or not s or any(c.isspace() or ord(c)<32 for c in s) or '"' in s or '<' in s or '>' in s or '\\' in s:
        return False
    try:
        u = urlsplit(s)
        if u.scheme not in (("https", "http") if allow_http else ("https",)) or not u.hostname or u.username is not None or u.password is not None or u.fragment: return False
        if u.port is not None and u.port not in (80,443): return False
        if u.hostname.lower().endswith((".localhost", ".local", ".internal", ".home", ".lan")) or u.hostname.lower() == "localhost": return False
        try:
            if not ipaddress.ip_address(u.hostname).is_global: return False
        except ValueError:
            if "." not in u.hostname or not re.fullmatch(r"[A-Za-z0-9.-]+", u.hostname): return False
        if any(SECRET_KEYS.search(k) for k,v in parse_qsl(u.query, keep_blank_values=True)): return False
        return True
    except (ValueError, UnicodeError): return False

def public_network(url, allow_http=False):
    if not safe_url(url, allow_http): raise ValueError("URL 不允许")
    u = urlsplit(url)
    addresses = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme=="https" else 80), type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses): raise ValueError("仅允许公网地址")
    return {ipaddress.ip_address(a[4][0]).version for a in addresses}

class GuardedRedirect(HTTPRedirectHandler):
    def __init__(self, allow_http): self.allow_http=allow_http
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_network(newurl, self.allow_http)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(url, allow_http=False, timeout=9, max_bytes=2_000_000, probe=False):
    versions = public_network(url, allow_http)
    # No ambient proxies, cookies, credentials, or non-public redirects.
    op = build_opener(ProxyHandler({}), GuardedRedirect(allow_http))
    request = Request(url, headers={"User-Agent":"MyTVCloud/0.1 (manifest checker)", "Accept":"*/*"})
    with op.open(request, timeout=timeout) as response:
        if not 200 <= response.status < 300: raise ValueError("非成功响应")
        if probe:
            mime = response.headers.get("Content-Type", "").lower()
            if mime.startswith(("video/", "audio/")) and "mpegurl" not in mime and "m3u" not in mime:
                # A streaming endpoint responded; do not transfer media payload.
                return "", mime, versions
            raw = response.read(65536)
        else:
            raw = response.read(max_bytes+1)
            if len(raw)>max_bytes: raise ValueError("清单超过大小限制")
            mime = response.headers.get("Content-Type", "").lower()
        result = (raw.decode("utf-8-sig", errors="replace"), mime)
        return (*result, versions) if probe else result

def category(name, provided=""):
    if provided in GROUPS and provided != "其他": return provided
    value = (provided+" "+name).lower()
    for group, pattern in [
        ("央视", r"央视|cctv|中央电视"),
        ("港澳台", r"香港|澳门|台湾|港澳台|港台|hong kong|macau|taiwan"),
        ("动漫", r"动漫|动画|anime|cartoon"),
        ("地方卫视", r"卫视|地方|省台"),
        ("电影电视剧", r"电影|影视|电视剧|movie|cinema|drama"),
        ("海外", r"海外|国际|美国|日本|韩国|international|news|sports|usa|nhk"),
    ]:
        if re.search(pattern,value,re.I): return group
    return provided if provided in GROUPS else "其他"

def channel(name,url,attrs,source):
    allow=bool(source.get("allow_http"))
    if not safe_url(url,allow) or not clean(name): return None
    logo=attrs.get("tvg-logo","")
    epg=clean(attrs.get("tvg-id",""))
    return {"name":clean(name),"url":url,"group":category(name,source.get("group","") or attrs.get("group-title","")),
        "tvg_id":epg,"logo":logo if safe_url(logo,allow) else "",
        "source":source["id"],"priority":int(source.get("priority",100)), "allow_http":allow,
        "probe":bool(source.get("probe",True))}

def parse_m3u(text,source,base):
    # HLS media/master manifests are streams, not IPTV channel catalogs.
    if re.search(r'^#EXT-X-',text,re.M): raise ValueError("这是 HLS 播放清单，不是 IPTV 频道清单；请使用 direct 类型")
    found=[]; pending=None
    for raw in text.splitlines():
        line=raw.strip().lstrip("\ufeff")
        if line.startswith("#EXTINF:"):
            # split on first comma outside quotes (logo URLs and names may contain commas)
            # robust separator: walk respecting quoted attributes
            quoted=False; split=-1
            for i,c in enumerate(line):
                if c=='"': quoted=not quoted
                elif c==',' and not quoted: split=i; break
            pending=(line[split+1:] if split>=0 else "",dict(ATTR.findall(line[:split] if split>=0 else line)))
        elif line and not line.startswith("#") and pending:
            name,attrs=pending; pending=None
            item=channel(name,urljoin(base,line),attrs,source)
            if item: found.append(item)
    return found

def parse_txt(text,source,base):
    found=[]; group=""
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "," not in line: continue
        name,url=line.strip().split(",",1)
        if url.strip().lower()=="#genre#": group=name; continue
        item=channel(name,url.strip(),{"group-title":group},source)
        if item: found.append(item)
    return found

def validate_config(config):
    seen=set()
    for src in config["sources"]:
        if not re.fullmatch("[a-zA-Z0-9_-]{1,64}",src.get("id","")) or src["id"] in seen: raise ValueError("来源 ID 无效或重复")
        seen.add(src["id"])
        if src.get("rights")!="public-authorized" or not src.get("rights_note"): raise ValueError("每个来源须确认公开授权并记录依据")
        if src.get("kind") not in ("m3u","txt","direct"): raise ValueError("来源格式无效")
        if not safe_url(src.get("url"),bool(src.get("allow_http"))): raise ValueError("来源地址无效或可能含凭据")
        if src["kind"]=="direct" and not src.get("name"): raise ValueError("直链来源须填写频道名")
        if "consent_catalog_url" in src or "consent_catalog_name" in src:
            if src["kind"]!="direct" or not safe_url(src.get("consent_catalog_url","")) or not clean(src.get("consent_catalog_name","")):
                raise ValueError("动态授权目录仅用于指定已核验的直链频道，须填写 HTTPS 目录及准确频道名")

def dedupe(items):
    # Exact URL only; do not discard distinct backup streams for same name.
    ordered=sorted(items,key=lambda x:(x["priority"],x["url"],x["source"]))
    out={}
    for item in ordered:
        out.setdefault(item["url"],item)
    return list(out.values())

ROUTE_RANK={"reachable":0,"response_only":1,"unchecked":2,"unconfirmed":3,"restricted":4,"failed":5}

def normalize_name(name):
    return " ".join(unicodedata.normalize("NFKC",clean(name)).casefold().split())

def channel_identity(row):
    # A supplied EPG ID is strongest; otherwise use exact normalized name in the same group.
    # No fuzzy matching: variants with distinct EPG IDs remain separate.
    tvg=normalize_name(row.get("tvg_id",""))
    return (row["group"],"id:"+tvg if tvg else "name:"+normalize_name(row["name"]))

def route_rank(row):
    return (0 if row["included"] else 1,ROUTE_RANK.get(row["state"],9),
        0 if row.get("dns_ipv4") else 1,row.get("failure_streak",0),
        row["priority"],row.get("latency_ms",999999),row["url"])

def arrange_routes(rows):
    """Assign stable identity and rank available URLs for every channel."""
    channels={}
    for row in rows:
        channels.setdefault(channel_identity(row),[]).append(row)
    grouped=[]
    for identity,members in channels.items():
        # Display labels remain stable across health changes.
        name=min(members,key=lambda r:(r["priority"],r["source"],r["name"],r["url"]))["name"]
        grouped.append((identity,name,sorted(members,key=route_rank)))
    grouped.sort(key=lambda g:(GROUPS.index(g[0][0]) if g[0][0] in GROUPS else 99,normalize_name(g[1]),g[0]))
    # Disambiguate identical labels representing different EPG IDs.
    used=set();reserved={(i[0],normalize_name(name)) for i,name,_ in grouped}
    arranged=[]
    for identity,name,members in grouped:
        candidate=name; suffix=2
        while (identity[0],normalize_name(candidate)) in used:
            candidate=f"{name} ({suffix})"; suffix+=1
            while (identity[0],normalize_name(candidate)) in reserved:
                candidate=f"{name} ({suffix})"; suffix+=1
        used.add((identity[0],normalize_name(candidate)))
        key=hashlib.sha256(json.dumps(identity,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()[:24]
        count=sum(r["included"] for r in members)
        reachable=sum(r["included"] and r["state"]=="reachable" for r in members)
        n=0
        for row in members:
            if row["included"]: n+=1
            arranged.append({**row,"original_name":row["name"],"name":candidate,
                "channel_key":key,"line_number":n if row["included"] else 0,
                "line_count":count,"reachable_line_count":reachable,
                "preferred":row["included"] and n==1})
    return arranged

def check(item, timeout):
    if not item.get("probe"): return {"state":"unchecked"}
    start=time.monotonic()
    try:
        body,mime,versions=fetch(item["url"],item["allow_http"],timeout,probe=True)
        state="reachable" if body.lstrip().startswith("#EXTM3U") and "#EXT-X-" in body else "response_only" if mime.startswith(("video/","audio/")) else "unconfirmed"
        return {"state":state,"latency_ms":round((time.monotonic()-start)*1000),"dns_ipv4":4 in versions}
    except HTTPError as e:
        # Auth/geo restrictions cannot be treated as conclusive failures.
        return {"state":"restricted" if e.code in (401,403,451,429) else "failed","reason":f"HTTP {e.code}"}
    except (OSError,ValueError,TimeoutError) as e:
        return {"state":"failed","reason":type(e).__name__}

def update(config, old, loader=fetch, checker=check):
    validate_config(config)
    timestamp=now(); previous_sources=old.get("sources",{}); previous_checks=old.get("checks",{})
    sources={}; items=[]
    for src in config["sources"]:
        sid=src["id"]; prev=previous_sources.get(sid,{})
        try:
            if src["kind"]=="direct":
                # Operator opt-in directory is evidence for this approved channel only.
                # Never persist or probe any other directory entries. Fail closed if consent disappears.
                if "consent_catalog_url" in src:
                    catalog_url=src["consent_catalog_url"]
                    body,_=loader(catalog_url,False,config["timeout_seconds"])
                    if not body.lstrip("\ufeff \t\r\n").startswith("#EXTM3U"):
                        raise ValueError("授权目录格式无效")
                    # Owncast's published IPTV format uses a lone version directive and a comma before tvg-ID.
                    # Normalize only those catalog quirks for consent matching; real HLS tags remain rejected.
                    body=re.sub(r"(?m)^#EXT-X-VERSION:[0-9]+[ \t]*\r?$", "", body)
                    body=re.sub(r'(?m)^#EXTINF:(-?[0-9]+),[ \t]+(?=tvg-ID=")',r'#EXTINF:\1 ',body)
                    listed=parse_m3u(body,src,catalog_url)
                    if not any(r["url"]==src["url"] and r["name"]==src["consent_catalog_name"] for r in listed):
                        raise ValueError("已核验频道不在当前公开授权目录")
                found=[channel(src["name"],src["url"],{"tvg-id":src.get("tvg_id",""),"tvg-logo":src.get("logo","")},src)]
            else:
                body,_=loader(src["url"],bool(src.get("allow_http")),config["timeout_seconds"])
                found=(parse_m3u if src["kind"]=="m3u" else parse_txt)(body,src,src["url"])
            found=[x for x in found if x]
            if not found: raise ValueError("没有有效频道")
            sources[sid]={"state":"ok","channels":found,"last_success":timestamp}
        except (ValueError,OSError,TimeoutError) as e:
            # Do not let one empty/failed list erase a known good catalog.
            retain=prev.get("channels",[]) if age_hours(prev.get("last_success"))<=config["max_stale_hours"] else []
            # No stale reuse if source address/rights settings changed.
            if prev.get("definition")!=src or "consent_catalog_url" in src: retain=[]
            sources[sid]={"state":"stale" if retain else "failed","channels":retain,"last_success":prev.get("last_success"),"reason":type(e).__name__}
        sources[sid]["definition"]=src
        items.extend(sources[sid]["channels"])
    items=dedupe(items)
    # Fair rotation: least-recently tested first, with a finite per-run budget.
    candidates=sorted((x for x in items if x["probe"]),key=lambda x:previous_checks.get(x["url"],{}).get("checked_at",""))
    selected=candidates[:config["max_stream_checks"]]
    results={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=config["max_workers"]) as pool:
        for item,res in zip(selected,pool.map(lambda x:checker(x,config["timeout_seconds"]),selected)):
            results[item["url"]]=res
    checks={}; exported=[]
    for item in items:
        url=item["url"]; prev=previous_checks.get(url,{})
        if url in results:
            result=results[url]
            streak=prev.get("failure_streak",0)+1 if result["state"]=="failed" else 0
            checks[url]={**result,"failure_streak":streak,"checked_at":timestamp}
        elif not item["probe"]:
            checks[url]={"state":"unchecked","failure_streak":0}
        else:
            checks[url]=prev or {"state":"unchecked","failure_streak":0}
        status=checks[url]
        row={**item,**status}
        if status.get("state")=="failed" and status.get("failure_streak",0)>=config["max_failure_streak"]:
            row["included"]=False
        else: row["included"]=True
        exported.append(row)
    exported=arrange_routes(exported)
    tests=[]
    for sample in config.get("test_streams",[]):
        if sample.get("rights")!="public-authorized" or not sample.get("rights_note") or not safe_url(sample.get("url","")):
            raise ValueError("兼容性样本必须为公开授权的 HTTPS 地址")
        test_item={"name":clean(sample["name"]),"url":sample["url"],"allow_http":False,"probe":True}
        result=checker(test_item,config["timeout_seconds"])
        tests.append({"id":sample["id"],"name":test_item["name"],"url":test_item["url"],**result})
    return {"updated_at":timestamp,"sources":sources,"checks":checks,"channels":exported,"test_streams":tests}

def write_compatibility_lists(out, rows, prefix="compat", group="Live", label_prefix="Channel"):
    """ASCII labels, minimal directives, CRLF; no change to normal feeds."""
    plain=[]; m3u=["#EXTM3U"]; labels={}; used=set()
    for i,row in enumerate(rows,1):
        key=row.get("channel_key",f"line-{i}")
        if key not in labels:
            name=clean(row["name"]).replace(",", " ")
            base=" ".join(name.encode("ascii","ignore").decode("ascii").split()) or f"{label_prefix} {i}"
            name=base; n=2
            while name.casefold() in used:
                name=f"{base} ({n})"; n+=1
            labels[key]=name; used.add(name.casefold())
        name=labels[key]
        url=row["url"]
        plain.append(name+","+url)
        m3u.extend([f"#EXTINF:-1,{name}",url])
    for suffix,lines in ((".txt",plain),("-group.txt",[group+",#genre#"]+plain if plain else []),(".m3u",m3u)):
        (out/(prefix+suffix)).write_bytes(("\r\n".join(lines)+"\r\n").encode("utf-8"))

def write_tvbox_configs(out,config,state):
    """TVBox config interface, using authorized live channels only; no plugins."""
    base=config.get("public_base_url","")
    if not safe_url(base): return
    base=base.rstrip("/")+"/"
    modern={"sites":[],"parses":[],"flags":[],"lives":[
        {"name":"MyTV Cloud","type":0,"url":urljoin(base,"live.txt")},
        {"name":"MyTV Cloud M3U","type":0,"url":urljoin(base,"live.m3u")},
        {"name":"MyTV Cloud Compatible","type":0,"url":urljoin(base,"compat-group.txt")}]}
    groups=[]
    for group in GROUPS:
        by_name={}
        for channel in state["channels"]:
            if channel["group"]==group and channel["included"]:
                by_name.setdefault(channel["name"],[]).append(channel["url"])
        if by_name:
            groups.append({"group":group,"channels":[{"name":name,"urls":list(dict.fromkeys(urls))} for name,urls in by_name.items()]})
    legacy={"sites":[],"parses":[],"flags":[],"lives":groups}
    for path,obj in (("tvbox.json",modern),("tvbox-legacy.json",legacy)):
        (out/path).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def write_output(state, config, out, demo=False):
    out.mkdir(parents=True,exist_ok=True)
    epg=config.get("epg_url","")
    header='#EXTM3U'+(f' x-tvg-url="{epg}"' if safe_url(epg) else '')
    m3u=[header]; txt=[]; confirmed=[header]
    for group in GROUPS:
        rows=[c for c in state["channels"] if c["group"]==group and c["included"]]
        if rows: txt.append(group+",#genre#")
        for c in rows:
            ext=f'#EXTINF:-1 tvg-id="{clean(c["tvg_id"])}" tvg-name="{clean(c["name"])}" tvg-logo="{c["logo"]}" group-title="{group}",{clean(c["name"])}'
            m3u.extend([ext,c["url"]]); txt.append(clean(c["name"]).replace(",","，")+","+c["url"])
            if c["state"]=="reachable": confirmed.extend([ext,c["url"]])
    for name,lines in (("live.m3u",m3u),("live.m3u8",m3u),("live.txt",txt),("reachable.m3u",confirmed)):
        (out/name).write_text("\n".join(lines)+"\n",encoding="utf-8")
    write_compatibility_lists(out,[c for c in state["channels"] if c["included"]])
    # Keep playback samples separate; these are not live TV channels.
    test_m3u=["#EXTM3U"]; test_txt=[]
    samples=state.get("test_streams",[])
    for sample in samples:
        if sample["state"] not in ("reachable","response_only"): continue
        name=clean(sample["name"])
        test_m3u.extend([f'#EXTINF:-1 group-title="兼容性测试",{name}',sample["url"]])
        test_txt.append(name.replace(",","，")+","+sample["url"])
    (out/"test.m3u").write_text("\n".join(test_m3u)+"\n",encoding="utf-8")
    (out/"test.txt").write_text("\n".join(test_txt)+"\n",encoding="utf-8")
    write_compatibility_lists(out,[{**sample,"name":f"HLS Test {i}"} for i,sample in enumerate(samples,1) if sample["state"] in ("reachable","response_only")],prefix="compat-test",group="Test",label_prefix="Test")
    write_tvbox_configs(out,config,state)
    included=[c for c in state["channels"] if c["included"]]
    route_summary={"channels":len({c.get("channel_key",c["url"]) for c in included}),
        "lines":len(included),"backup_lines":sum(not c.get("preferred",True) for c in included),
        "channels_with_response":len({c.get("channel_key",c["url"]) for c in included if c["state"]=="reachable"})}
    summary={"route_summary":route_summary,"tvbox_configs":bool(safe_url(config.get("public_base_url",""))),"updated_at":state["updated_at"],"demo":demo,"schedule_hours":config["schedule_hours"],
      "test_streams":[{k:v for k,v in x.items() if k!="url"} for x in samples],
      "channels":[{k:v for k,v in c.items() if k not in ("allow_http","probe","priority")} for c in state["channels"]],
      "sources":[{"id":i,"state":v["state"],"count":len(v["channels"]),"last_success":v.get("last_success"),"rights_url":v.get("definition",{}).get("rights_url","") if safe_url(v.get("definition",{}).get("rights_url","")) else ""} for i,v in state["sources"].items()],
      "official_resources":[r for r in config.get("official_resources",[]) if safe_url(r.get("url",""))]}
    (out/"status.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    template=(ROOT/"site/index.html").read_text(encoding="utf-8")
    embedded=json.dumps(summary,ensure_ascii=False).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    (out/"index.html").write_text(template.replace("__MYTV_DATA__",embedded),encoding="utf-8")
    (out/"private-import.html").write_bytes((ROOT/"site/private-import.html").read_bytes())
    (out/".nojekyll").touch()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",type=Path,default=ROOT/"config.json")
    parser.add_argument("--state",type=Path,default=ROOT/"data/state.json")
    parser.add_argument("--out",type=Path,default=ROOT/"public")
    args=parser.parse_args()
    config=json.loads(args.config.read_text(encoding="utf-8"))
    old=json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    state=update(config,old)
    args.state.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.state.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8"); os.replace(tmp,args.state)
    write_output(state,config,args.out)
    print(f"来源 {len(state['sources'])} | 频道 {len(state['channels'])} | 输出 {args.out}")

if __name__=="__main__": main()

