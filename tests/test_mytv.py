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
    def test_restricted_not_dead(self):
        state=mytv.update(cfg([src()]),{},loader(manifest(["测试"])),lambda *args:{"state":"restricted"})
        self.assertTrue(state["channels"][0]["included"])

if __name__=="__main__": unittest.main()
