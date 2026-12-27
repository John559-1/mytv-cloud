import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import mytv

def src(id="official-a",kind="m3u", **extra):
    return dict(id=id,kind=kind,url="https://example.invalid/"+id,rights="public-authorized",rights_note="synthetic fixture only",**extra)

def cfg(sources):
    c=json.loads((mytv.ROOT/"config.json").read_text()); c["sources"]=sources;c["test_streams"]=[];return c

def manifest(names):
    return "#EXTM3U\n"+"\n".join(f'#EXTINF:-1 tvg-id="ch{i}" group-title="海外",{name}\nhttps://example.invalid/ch{i}.m3u8' for i,name in enumerate(names))

def loader(body):
    return lambda *args: (body,"application/vnd.apple.mpegurl")

def good(*args): return {"state":"reachable","latency_ms":115}
def fail(*args): return {"state":"failed"}

class MyTVTest(unittest.TestCase):
    def test_m3u_comma_relative_logo(self):
        body='#EXTM3U\n#EXTINF:-1 tvg-id="c" group-title="央视" tvg-logo="https://example.invalid/lo,go.png",CCTV, 示例\nstream.m3u8'
        rows=mytv.parse_m3u(body,src(),"https://example.invalid/list")
        self.assertEqual(rows[0]["name"],"CCTV, 示例")
        self.assertEqual(rows[0]["url"],"https://example.invalid/stream.m3u8")
        self.assertEqual(rows[0]["group"],"央视")
        self.assertEqual(rows[0]["logo"],"https://example.invalid/lo,go.png")
    def test_txt(self):
        rows=mytv.parse_txt("动漫,#genre#\n示例A,https://example.invalid/a\n不合规,rtsp://example.invalid/b\n不是URL,abc",src(),"https://example.invalid/list")
        self.assertEqual(len(rows),1); self.assertEqual(rows[0]["group"],"动漫")
    def test_hls_not_catalog(self):
        with self.assertRaises(ValueError):
            mytv.parse_m3u("#EXTM3U\n#EXT-X-TARGETDURATION:4\n",src(),"https://example.invalid/")
    def test_unsafe_urls(self):
        for url in ["file:///etc/passwd","http://example.invalid/a","https://127.0.0.1/x","https://[::1]/x","https://10.0.0.1/x","https://u:p@example.invalid/","https://example.invalid/a?token=xyz","https://example.invalid/a#x","https://example.invalid/a\nfoo","https://example.invalid:444/a"]:
            self.assertFalse(mytv.safe_url(url),url)
        self.assertTrue(mytv.safe_url("http://example.invalid/a",True))
    def test_dns_guard(self):
        with patch("mytv.socket.getaddrinfo",return_value=[(2,1,6,"",("192.168.1.10",443))]):
            with self.assertRaises(ValueError): mytv.public_network("https://example.invalid")
    def test_dedupe_preserves_alternate(self):
        source=src(); rows=mytv.parse_m3u("#EXTM3U\n#EXTINF:-1,测试\nhttps://example.invalid/1\n#EXTINF:-1,测试\nhttps://example.invalid/2\n#EXTINF:-1,重复\nhttps://example.invalid/1",source,source["url"])
        self.assertEqual(len(mytv.dedupe(rows)),2)
    def test_failure_threshold_recovery(self):
        conf=cfg([src()]); fetch=loader(manifest(["测试"]))
        a=mytv.update(conf,{},fetch,fail); self.assertTrue(a["channels"][0]["included"])
        b=mytv.update(conf,a,fetch,fail); self.assertFalse(b["channels"][0]["included"])
        c=mytv.update(conf,b,fetch,good); self.assertTrue(c["channels"][0]["included"])
        self.assertEqual(c["channels"][0]["failure_streak"],0)
    def test_failed_source_preserves_last_good(self):
        conf=cfg([src()]); a=mytv.update(conf,{},loader(manifest(["测试"])),good)
        b=mytv.update(conf,a,loader(""),good)
        self.assertEqual(b["sources"]["official-a"]["state"],"stale")
        self.assertEqual(len(b["channels"]),1)
        a["sources"]["official-a"]["last_success"]="2000-01-01T00:00:00+00:00"
        c=mytv.update(conf,a,loader(""),good); self.assertEqual(c["channels"],[])
    def test_changed_source_does_not_retain(self):
        a=mytv.update(cfg([src()]),{},loader(manifest(["测试"])),good)
        b=src();b["url"]="https://example.invalid/new"
        state=mytv.update(cfg([b]),a,loader(""),good);self.assertEqual(state["channels"],[])
    def test_no_authorization(self):
        bad=src();bad["rights"]="unknown"
        with self.assertRaises(ValueError): mytv.update(cfg([bad]),{},loader(""),good)
    def test_opt_in_catalog_only_approved_exact_match(self):
        source=src("approved",kind="direct",name="已核验频道",group="海外",consent_catalog_url="https://example.invalid/catalog",consent_catalog_name="Approved TV")
        conf=cfg([source]); probes=[]; requests=[]
        def fetch_catalog(url,*args):
            requests.append(url)
            return ("#EXTM3U\n#EXTINF:-1,Unreviewed TV\nhttps://example.invalid/unreviewed\n#EXTINF:-1,Approved TV\nhttps://example.invalid/approved\n#EXTINF:-1,Approved TV\nhttps://example.invalid/other", "text/plain")
        def checker(item,timeout):
            probes.append(item["url"]);return good()
        a=mytv.update(conf,{},fetch_catalog,checker)
        self.assertEqual(requests,[source["consent_catalog_url"]]);self.assertEqual(probes,[source["url"]])
        self.assertEqual([c["name"] for c in a["channels"]],["已核验频道"])
        self.assertNotIn("unreviewed",json.dumps(a));self.assertNotIn("/other",json.dumps(a))
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(a,conf,out)
            for path in ("live.m3u","live.txt","tvbox-legacy.json","status.json","index.html"):
                self.assertNotIn("unreviewed",(out/path).read_text())
    def test_opt_in_withdrawal_and_recovery(self):
        source=src("approved",kind="direct",name="Approved TV",consent_catalog_url="https://example.invalid/catalog",consent_catalog_name="Approved TV")
        conf=cfg([source]); catalog="#EXTM3U\n#EXTINF:-1,Approved TV\nhttps://example.invalid/approved"
        a=mytv.update(conf,{},loader(catalog),good);self.assertEqual(len(a["channels"]),1)
        # An empty listing, an identical address with a different name, and unavailable/invalid directories all suppress publication.
        for body in ("#EXTM3U", "#EXTM3U\n#EXTINF:-1,Other TV\nhttps://example.invalid/approved", catalog.removeprefix("#EXTM3U\n")):
            b=mytv.update(conf,a,loader(body),good);self.assertEqual(b["channels"],[]);self.assertEqual(b["sources"]["approved"]["state"],"failed")
        def no_network(*args): raise TimeoutError()
        b=mytv.update(conf,a,no_network,good);self.assertEqual(b["channels"],[])
        c=mytv.update(conf,b,loader(catalog),good);self.assertEqual(len(c["channels"]),1)
    def test_opt_in_owncast_catalog_format(self):
        source=src("approved",kind="direct",name="Approved TV",consent_catalog_url="https://example.invalid/catalog",consent_catalog_name="Approved TV")
        conf=cfg([source]); body='#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:-1, tvg-ID="Approved TV" tvg-tags="streaming,tv",Approved TV\nhttps://example.invalid/approved'
        a=mytv.update(conf,{},loader(body),good);self.assertEqual(len(a["channels"]),1)
        master='#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-STREAM-INF:BANDWIDTH=1000\n#EXTINF:-1,Approved TV\nhttps://example.invalid/approved'
        b=mytv.update(conf,a,loader(master),good);self.assertEqual(b["channels"],[])
    def test_opt_in_config_validates_required_fields(self):
        for extra in ({"consent_catalog_url":"https://example.invalid/catalog"},
                      {"consent_catalog_url":"http://example.invalid/catalog","consent_catalog_name":"Approved"},
                      {"consent_catalog_url":"https://example.invalid/catalog","consent_catalog_name":""}):
            with self.assertRaises(ValueError): mytv.validate_config(cfg([src("approved",kind="direct",name="Approved",**extra)]))
    def test_unchecked_no_fake_success(self):
        state=mytv.update(cfg([src(probe=False)]),{},loader(manifest(["测试"])),good)
        self.assertEqual(state["channels"][0]["state"],"unchecked")
    def test_probe_limit_rotates(self):
        conf=cfg([src()]);conf["max_stream_checks"]=1
        a=mytv.update(conf,{},loader(manifest(["测试A","测试B"])),good)
        self.assertEqual(sum(c["state"]=="reachable" for c in a["channels"]),1)
        b=mytv.update(conf,a,loader(manifest(["测试A","测试B"])),good)
        self.assertEqual(sum(c["state"]=="reachable" for c in b["channels"]),2)
    def test_exports(self):
        conf=cfg([src()]);state=mytv.update(conf,{},loader(manifest(["测试 <script>"])),good)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(state,conf,out)
            for p in ("live.m3u","live.m3u8","live.txt","reachable.m3u","status.json","index.html"): self.assertTrue((out/p).exists())
            self.assertEqual((out/"live.m3u").read_bytes(),(out/"live.m3u8").read_bytes())
            self.assertIn("测试", (out/"reachable.m3u").read_text())
            self.assertNotIn("__MYTV_DATA__",(out/"index.html").read_text())
            self.assertIn(r"\u003cscript\u003e",(out/"index.html").read_text())
    def test_no_sources(self):
        state=mytv.update(cfg([]),{},loader(""),good);self.assertEqual(state["channels"],[])
    def test_hls_mime_not_mistaken_for_media(self):
        class Response:
            status=200
            headers={"Content-Type":"audio/mpegurl"}
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,n): return b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nchild.m3u8\n"
        with patch("mytv.public_network",return_value={4}),patch("mytv.build_opener") as op:
            op.return_value.open.return_value=Response()
            result=mytv.check({"url":"https://example.invalid/manifest.m3u8","allow_http":False,"probe":True},9)
            self.assertEqual(result["state"],"reachable")
    def test_binary_media_not_downloaded(self):
        class Response:
            status=200
            headers={"Content-Type":"video/mp2t"}
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,n): raise AssertionError("binary media must not be downloaded")
        with patch("mytv.public_network",return_value={4}),patch("mytv.build_opener") as op:
            op.return_value.open.return_value=Response()
            result=mytv.check({"url":"https://example.invalid/stream","allow_http":False,"probe":True},9)
            self.assertEqual(result["state"],"response_only")
    def test_compatibility_sample_separate(self):
        conf=cfg([src()]);conf["test_streams"]=[{"id":"sample","name":"样本","url":"https://example.invalid/sample.m3u8","rights":"public-authorized","rights_note":"fixture"}]
        state=mytv.update(conf,{},loader(manifest(["测试直播"])),good)
        self.assertEqual(len(state["channels"]),1)
        self.assertEqual(state["test_streams"][0]["state"],"reachable")
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(state,conf,out)
            self.assertIn("sample.m3u8",(out/"test.m3u").read_text())
            self.assertNotIn("sample.m3u8",(out/"live.m3u").read_text())
    def test_compatibility_failed_omitted(self):
        conf=cfg([]);conf["test_streams"]=[{"id":"sample","name":"样本","url":"https://example.invalid/sample.m3u8","rights":"public-authorized","rights_note":"fixture"}]
        state=mytv.update(conf,{},loader(""),fail)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(state,conf,out)
            self.assertNotIn("sample.m3u8",(out/"test.m3u").read_text())
    def test_ascii_compatibility_lists(self):
        conf=cfg([src()]);conf["test_streams"]=[{"id":"sample","name":"样本","url":"https://example.invalid/sample.m3u8","rights":"public-authorized","rights_note":"fixture"}]
        state=mytv.update(conf,{},loader(manifest(["央视测试"])),good)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(state,conf,out)
            plain=(out/"compat.txt").read_bytes()
            self.assertTrue(plain.isascii())
            self.assertNotIn(b"#genre#",plain)
            self.assertTrue(plain.endswith(b"\r\n"))
            self.assertTrue((out/"compat-group.txt").read_bytes().startswith(b"Live,#genre#\r\n"))
            self.assertTrue((out/"compat.m3u").read_bytes().startswith(b"#EXTM3U\r\n#EXTINF:-1,"))
            self.assertNotIn(b"sample.m3u8",plain)
            self.assertIn(b"sample.m3u8",(out/"compat-test.txt").read_bytes())
            self.assertIn("央视测试",(out/"live.txt").read_text())
    def test_tvbox_json_config(self):
        conf=cfg([src()]);conf["public_base_url"]="https://example.invalid/mytv/"
        state=mytv.update(conf,{},loader(manifest(["测试直播"])),good)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(state,conf,out)
            import json
            modern=json.loads((out/"tvbox.json").read_text())
            legacy=json.loads((out/"tvbox-legacy.json").read_text())
            self.assertEqual(modern["sites"],[])
            self.assertEqual(modern["lives"][0]["url"],"https://example.invalid/mytv/live.txt")
            self.assertEqual(legacy["lives"][0]["channels"][0]["name"],"测试直播")
            self.assertNotIn("spider",modern)
    def test_backup_failover_and_recovery(self):
        conf=cfg([
            src("primary",kind="direct",name="示例频道",group="海外",tvg_id="example.tv",priority=10),
            src("backup",kind="direct",name="示例频道（备用名称）",group="海外",tvg_id="example.tv",priority=20),
            src("duplicate",kind="direct",name="重复地址",group="海外",tvg_id="example.tv",priority=50)])
        conf["sources"][2]["url"]=conf["sources"][0]["url"]
        def probe(failure=False):
            def checker(item,timeout):
                if failure and item["source"]=="primary": return {"state":"failed"}
                return {"state":"reachable","dns_ipv4":True,"latency_ms":100}
            return checker
        a=mytv.update(conf,{},loader(""),probe())
        self.assertEqual([c["source"] for c in a["channels"]],["primary","backup"])
        self.assertEqual({c["name"] for c in a["channels"]},{"示例频道"})
        self.assertEqual(len({c["channel_key"] for c in a["channels"]}),1)
        self.assertEqual([c["line_number"] for c in a["channels"]],[1,2])
        b=mytv.update(conf,a,loader(""),probe(True))
        self.assertEqual([c["source"] for c in b["channels"]],["backup","primary"])
        self.assertTrue(b["channels"][0]["preferred"])
        c=mytv.update(conf,b,loader(""),probe(True))
        self.assertFalse(c["channels"][1]["included"])
        self.assertEqual(c["channels"][0]["line_count"],1)
        d=mytv.update(conf,c,loader(""),probe())
        self.assertEqual([x["source"] for x in d["channels"]],["primary","backup"])
        self.assertTrue(all(x["included"] for x in d["channels"]))
        self.assertEqual(d["channels"][0]["channel_key"],a["channels"][0]["channel_key"])
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(b,conf,out)
            txt=(out/"live.txt").read_text()
            self.assertLess(txt.index("/backup"),txt.index("/primary"))
            legacy=json.loads((out/"tvbox-legacy.json").read_text())
            self.assertEqual(legacy["lives"][0]["channels"][0]["urls"],
                ["https://example.invalid/backup","https://example.invalid/primary"])
            compat=(out/"compat.txt").read_text().splitlines()
            self.assertEqual(compat[0].split(",")[0],compat[1].split(",")[0])
            info=json.loads((out/"status.json").read_text())["route_summary"]
            self.assertEqual(info,{"channels":1,"lines":2,"backup_lines":1,"channels_with_response":1})
    def test_identity_and_preference(self):
        conf=cfg([src("a",kind="direct",name="News",group="海外",tvg_id="news.a",priority=20),
                  src("b",kind="direct",name="News",group="海外",tvg_id="news.b",priority=20),
                  src("c",kind="direct",name="NEWS",group="海外",tvg_id="news.a",priority=10),
                  src("d",kind="direct",name=" another  channel ",group="海外",priority=10),
                  src("e",kind="direct",name="ANOTHER CHANNEL",group="海外",priority=20)])
        state=mytv.update(conf,{},loader(""),lambda item,t:{"state":"reachable","dns_ipv4":item["source"]!="c","latency_ms":100})
        rows={r["source"]:r for r in state["channels"]}
        self.assertNotEqual(rows["a"]["channel_key"],rows["b"]["channel_key"])
        self.assertNotEqual(rows["a"]["name"],rows["b"]["name"])
        self.assertEqual(rows["a"]["channel_key"],rows["c"]["channel_key"])
        self.assertTrue(rows["a"]["preferred"])  # IPv4 before IPv6-only
        self.assertEqual(rows["d"]["channel_key"],rows["e"]["channel_key"])
    def test_every_route_failed(self):
        conf=cfg([src("a",kind="direct",name="News",group="海外"),src("b",kind="direct",name="News",group="海外")])
        a=mytv.update(conf,{},loader(""),fail)
        b=mytv.update(conf,a,loader(""),fail)
        self.assertTrue(all(not x["included"] and not x["preferred"] and x["line_count"]==0 for x in b["channels"]))
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);mytv.write_output(b,conf,out)
            self.assertEqual(json.loads((out/"status.json").read_text())["route_summary"]["channels"],0)
    def test_restricted_not_dead(self):
        state=mytv.update(cfg([src()]),{},loader(manifest(["测试"])),lambda *args:{"state":"restricted"})
        self.assertTrue(state["channels"][0]["included"])

if __name__=="__main__": unittest.main()
