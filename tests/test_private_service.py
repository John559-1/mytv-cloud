"""Synthetic tests only: no outside network, no actual private repository or media."""
import base64
from collections import Counter
import csv
from http.client import HTTPConnection, HTTPSConnection
import io
import json
import os
import shutil
import ssl
import subprocess
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import urlsplit
from unittest.mock import Mock

import private_service as p

HEADER = ["type", "name", "url", "status", "note"]
A = "https://example.invalid/a.m3u8"
B = "https://example.invalid/b.m3u8"
C = "https://example.invalid/list.m3u"
D = "https://example.invalid/vod.json"
PASSWORD = "device-fixture-not-a-real-secret-01234567890"
TOKEN = "github-fixture-not-a-real-secret-0123456789"

def document(*items):
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(HEADER)
    w.writerows(items)
    return out.getvalue().encode("utf-8-sig")

def rows():
    return document(("直连", "虚构频道", A, "待确认", "录入记录"),
                    ("直连", "虚构备线", B, "待确认", "<script>坏文本</script>"),
                    ("直播清单", "未批准的虚构清单", C, "有效", "原始记录"),
                    ("点播", "虚构点播仓", D, "待确认", "不可执行"))

def approval(url, priority, **overrides):
    return {"kind": "direct-live", "name": "虚构频道", "group": "虚构组", "url": url,
            "priority": priority, "authorization_note": "synthetic fixture, no media", **overrides}

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.approvals = self.root/"approvals.json"
        self.approvals.write_bytes(p.encode_json([approval(B, 20), approval(A, 10), approval(A, 30)]))
        self.path = self.root/"catalog.csv"
        self.path.write_bytes(rows())
        self.source = {"mode":"local", "files":[str(self.path)]}
        self.now = 1000
    def tearDown(self): self.tmp.cleanup()
    def catalog(self):
        return p.Catalog(self.source, self.approvals, stale_seconds=100, clock=lambda:self.now)
    def test_bom_csv_and_exact_dedup(self):
        result = p.parse_catalog(document(("直播", "中,文", A, "未知", '引号"和换行\n记录'),
                 ("其他","duplicate",A,"x",""),("无效","credential","https://u:p@example.invalid/a","x","")))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["name"],"中,文")
        self.assertIn("\n",result[0]["note"])
    def test_malformed_and_non_http(self):
        for data in (b"nope", b"type,name,url,status,note\nlive,a,x\n", b'type,name,url,status,note\n"unclosed'):
            with self.assertRaises((ValueError,csv.Error)): p.parse_catalog(data)
        self.assertEqual(p.parse_catalog(document(("asset","bad","javascript:alert(1)","ok",""))),[])
    def test_catalog_multiple_files(self):
        extra=self.root/"second.csv"
        extra.write_bytes(document(("live","duplicate",A,"x",""),("live","Extra","https://example.invalid/new","x","")))
        source={**self.source,"files":[str(self.path),str(extra)]}
        self.assertEqual(len(p.load_catalog(source)),5)
    def test_export_only_exact_approval_and_priority(self):
        c=self.catalog();self.assertTrue(c.refresh())
        snapshot,status=c.get()
        self.assertEqual(status,"current")
        self.assertEqual([r["url"] for r in snapshot.channels],[A,B])
        output=p.exports(snapshot.channels,"https://example.invalid")
        self.assertEqual(output["/live.m3u"][1],output["/live.m3u8"][1])
        for key in ("/live.m3u","/live.txt","/tvbox-legacy.json"):
            s=output[key][1].decode();self.assertLess(s.index(A),s.index(B));self.assertNotIn(C,s);self.assertNotIn(D,s)
        modern=json.loads(output["/tvbox.json"][1])
        self.assertEqual(modern["sites"],[])
        self.assertEqual([v["url"] for v in modern["lives"]],["https://example.invalid/live.txt","https://example.invalid/live.m3u"])
        legacy=json.loads(output["/tvbox-legacy.json"][1])
        self.assertEqual(legacy["lives"][0]["channels"][0]["urls"],[A,B])
    def test_no_candidate_auto_promotion_and_removed_approval(self):
        c=self.catalog();self.assertTrue(c.refresh())
        self.approvals.write_text("[]")
        self.assertTrue(c.refresh());self.assertFalse(c.get()[0].channels)
        self.approvals.write_bytes(p.encode_json([approval(A,1)]))
        self.path.write_bytes(document(("live","changed","https://example.invalid/new","ok","")))
        self.assertTrue(c.refresh());self.assertFalse(c.get()[0].channels)
    def test_malformed_approval_fails_closed_then_recovers(self):
        c=self.catalog();self.assertTrue(c.refresh())
        self.approvals.write_bytes(p.encode_json([approval(A,1,kind="playlist")]))
        self.assertFalse(c.refresh());snap,state=c.get();self.assertEqual(state,"stale");self.assertEqual(snap.channels,())
        self.approvals.write_bytes(p.encode_json([approval(A,1)]))
        self.assertTrue(c.refresh());self.assertEqual(c.get()[1],"current")
    def test_failure_stale_expiry_and_recovery(self):
        c=self.catalog();self.assertTrue(c.refresh())
        self.path.unlink();self.assertFalse(c.refresh())
        snap,status=c.get();self.assertEqual(status,"stale");self.assertFalse(snap.channels)
        self.now+=101;self.assertEqual(c.get(),(None,"unavailable"))
        self.path.write_bytes(rows());self.assertTrue(c.refresh());self.assertEqual(c.get()[1],"current")
    def test_secret_permissions(self):
        f=self.root/"secret";f.write_text(PASSWORD)
        if os.name=="posix":
            f.chmod(0o644)
            with self.assertRaises(ValueError):p.read_secret(f)
            f.chmod(0o600)
        self.assertEqual(p.read_secret(f),PASSWORD)
        if os.name=="posix" and hasattr(os,"O_NOFOLLOW"):
            link=self.root/"link";link.symlink_to(f)
            with self.assertRaises(OSError):p.read_secret(link)
    def test_github_reader_fixed_endpoint_and_read_only(self):
        data=rows();response=Mock()
        response.status=200
        response.read.return_value=p.encode_json({"type":"file","encoding":"base64","path":"dir/catalog.csv",
           "size":len(data),"content":base64.b64encode(data).decode()})
        opener=Mock();opener.open.return_value.__enter__=Mock(return_value=response)
        opener.open.return_value.__exit__=Mock(return_value=False)
        result=p.github_request("example-owner/example-repo","main","dir/catalog.csv",TOKEN,opener)
        self.assertEqual(result,data)
        req=opener.open.call_args.args[0]
        self.assertEqual(req.get_method(),"GET")
        self.assertEqual(urlsplit(req.full_url).hostname,"api.github.com")
        self.assertNotIn(TOKEN,req.full_url)
        self.assertEqual(req.get_header("Authorization"),"Bearer "+TOKEN)
        for bad in ("../catalog.csv","/catalog.csv","https://example.invalid/catalog.csv"):
            with self.assertRaises(ValueError):p.github_request("example-owner/example-repo","main",bad,TOKEN,opener)
        response.read.return_value=p.encode_json({"type":"file","encoding":"base64","path":"wrong.csv","size":0,"content":""})
        with self.assertRaises(ValueError):p.github_request("example-owner/example-repo","main","dir/catalog.csv",TOKEN,opener)
        with self.assertRaises(ValueError):p.NoRedirect().redirect_request(None,None,None,None,None)

class NetworkTests(unittest.TestCase):
    def test_loopback_only_without_tls(self):
        conf={"base_url":"http://127.0.0.1:8765"}
        self.assertEqual(p.validate_network(conf)[:2],("127.0.0.1",8765))
        for values in ({"bind":"0.0.0.0"},{"base_url":"http://192.168.1.5:8765"},{"base_url":"http://127.0.0.1:1234"},
                       {"base_url":"https://user:pass@example.invalid"},{"base_url":"https://example.invalid/path"},
                       {"bind":"192.168.1.5","base_url":"https://example.invalid"}):
            with self.assertRaises(ValueError):p.validate_network({**conf,**values})
        self.assertEqual(p.validate_network({"base_url":"https://example.invalid"})[:2],("127.0.0.1",8765))
        self.assertEqual(p.validate_network({"bind":"192.168.1.5","base_url":"https://example.invalid","tls":{"certfile":"cert","keyfile":"key"}})[0],"192.168.1.5")

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        path=root/"catalog.csv";path.write_bytes(rows())
        self.approvals=root/"approvals.json";self.approvals.write_bytes(p.encode_json([approval(A,10),approval(B,20)]))
        self.catalog=p.Catalog({"mode":"local","files":[str(path)]},self.approvals)
        self.catalog.refresh()
        self.server=p.PrivateHTTP(("127.0.0.1",0),self.catalog,PASSWORD,"http://127.0.0.1:8765")
        self.port=self.server.server_port
        self.server.base=f"http://127.0.0.1:{self.port}";self.server.expected_host=f"127.0.0.1:{self.port}"
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2);self.tmp.cleanup()
    def call(self,path,auth=None,method="GET",host=None):
        con=HTTPConnection("127.0.0.1",self.port,timeout=3)
        headers={}
        if auth is not None:headers["Authorization"]=auth
        if host is not None:headers["Host"]=host
        try:
            con.request(method,path,headers=headers)
            res=con.getresponse();return res.status,dict(res.getheaders()),res.read()
        finally:con.close()
    def bearer(self):return "Bearer "+PASSWORD
    def test_every_private_endpoint_requires_auth(self):
        for path in p.ROUTES:
            code,headers,body=self.call(path)
            self.assertEqual(code,401);self.assertIn("Basic",headers["WWW-Authenticate"])
            self.assertIn("no-store",headers["Cache-Control"])
            self.assertNotIn(A.encode(),body)
            self.assertEqual(self.call(path, "Bearer wrong")[0],401)
    def test_basic_bearer_head_and_security_headers(self):
        basic="Basic "+base64.b64encode((p.USERNAME+":"+PASSWORD).encode()).decode()
        for auth in (basic,self.bearer()):
            code,headers,body=self.call("/catalog.json",auth)
            self.assertEqual(code,200);self.assertEqual(len(json.loads(body)["rows"]),4)
            self.assertIn("no-store",headers["Cache-Control"])
            self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
            self.assertEqual(headers["Referrer-Policy"],"no-referrer")
            self.assertNotIn("Access-Control-Allow-Origin",headers)
            self.assertNotIn(PASSWORD.encode(),body)
        code,headers,body=self.call("/live.m3u",self.bearer(),"HEAD")
        self.assertEqual(code,200);self.assertEqual(body,b"");self.assertGreater(int(headers["Content-Length"]),0)
    def test_origin_path_and_token_query_rejected(self):
        self.assertEqual(self.call("/catalog.json",self.bearer(),host="untrusted.example.invalid")[0],400)
        self.assertEqual(self.call("/live.m3u?token=fixture")[0],401)
        self.assertEqual(self.call("/live.m3u?token=fixture",self.bearer())[0],400)
        self.assertEqual(self.call("/not-a-route",self.bearer())[0],404)
        self.assertEqual(self.call("/catalog.json",self.bearer(),"POST")[0],405)
    @unittest.skipUnless(shutil.which("openssl"),"OpenSSL unavailable (TLS fixture test)")
    def test_actual_tls_with_ephemeral_test_ca(self):
        # No installed trust-store change, no external network, temporary fixture cert.
        root=Path(self.tmp.name);key=root/"fixture.key";cert=root/"fixture.crt"
        subprocess.run([shutil.which("openssl"),"req","-x509","-newkey","rsa:2048","-nodes",
            "-keyout",str(key),"-out",str(cert),"-days","1","-subj","/CN=127.0.0.1",
            "-addext","subjectAltName=IP:127.0.0.1"],check=True,capture_output=True,timeout=15)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cert,key)
        self.server.tls_context=ctx
        self.server.base=f"https://127.0.0.1:{self.port}"
        client=HTTPSConnection("127.0.0.1",self.port,context=ssl.create_default_context(cafile=str(cert)),timeout=3)
        try:
            client.request("GET","/live.m3u",headers={"Authorization":self.bearer()})
            res=client.getresponse();self.assertEqual(res.status,200);self.assertIn(A.encode(),res.read())
        finally:client.close()
    def test_catalog_markup_escaped_and_separate_exports(self):
        code,_,body=self.call("/",self.bearer())
        self.assertEqual(code,200);self.assertIn(b"&lt;script&gt;",body);self.assertNotIn(b"<script>",body)
        self.assertIn(C.encode(),body)
        for path in ("/live.m3u","/live.m3u8","/live.txt","/tvbox-legacy.json"):
            code,_,body=self.call(path,self.bearer());self.assertEqual(code,200)
            self.assertIn(A.encode(),body);self.assertNotIn(C.encode(),body);self.assertNotIn(D.encode(),body)
        self.approvals.write_text("bad")
        self.assertFalse(self.catalog.refresh())
        self.assertEqual(self.call("/catalog.json",self.bearer())[0],200)
        self.assertEqual(self.call("/live.m3u",self.bearer())[0],503)

if __name__=="__main__":
    unittest.main()
