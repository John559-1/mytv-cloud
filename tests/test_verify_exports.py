import tempfile, unittest
from pathlib import Path
import mytv, verify_exports as v
from test_mytv import src,cfg,manifest,loader,good

class ExportVerification(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.out=Path(self.tmp.name)
        self.config=cfg([src()]);self.config["test_streams"]=[{"id":"sample","name":"Sample","url":"https://example.invalid/sample.m3u8","rights":"public-authorized","rights_note":"fixture"}]
        self.state=mytv.update(self.config,{},loader(manifest(["Example"])),good)
        mytv.write_output(self.state,self.config,self.out)
    def tearDown(self):self.tmp.cleanup()
    def verify(self):return v.verify_local(self.out,self.state,self.config,"123","1")
    def test_valid_exports(self):
        result=self.verify();self.assertEqual(result["formal_entries"],1);self.assertEqual(result["test_entries"],1);self.assertEqual(len(result["files"]),16)
    def test_corrupt_txt(self):
        (self.out/"live.txt").write_text("not a valid list")
        with self.assertRaises(ValueError):self.verify()
    def test_mismatched_membership(self):
        (self.out/"live.m3u").write_text("#EXTM3U\n")
        with self.assertRaises(ValueError):self.verify()
    def test_bad_tvbox(self):
        (self.out/"tvbox.json").write_text('{"sites":[],"parses":[],"flags":[],"lives":[]}')
        with self.assertRaises(ValueError):self.verify()
    def test_sample_leak(self):
        with (self.out/"live.txt").open("a") as f:f.write("Test,https://example.invalid/sample.m3u8\n")
        with self.assertRaises(ValueError):self.verify()
    def test_remote_integrity(self):
        self.verify()
        def fetch(base,name,tag):return (self.out/name).read_bytes()
        self.assertEqual(v.verify_remote("https://example.github.io/","123","1",fetch)["formal_entries"],1)
        (self.out/"compat.txt").write_text("corrupt")
        with self.assertRaises(ValueError):v.verify_remote("https://example.github.io/","123","1",fetch)
    def test_stale_deployment(self):
        self.verify()
        with self.assertRaises(ValueError):v.verify_remote("https://example.github.io/","123","2",lambda b,n,t:(self.out/n).read_bytes())
