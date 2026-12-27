"""Real Chrome UI / download integration for the existing Worker handler.

Tests run against a loopback-only, fake GitHub fetch adapter. The injected
Authorization header demonstrates authenticated browser HTTP requests, NOT
native browser Basic-auth dialog UX, Cloudflare HTTPS, or real TVBox devices.
No authentic credentials or source material; temporary profile/downloads only.
"""
import base64
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.error import URLError

from watch_ui_smoke import WebDriver, binaries, free_port, check, equal, layout

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "browser-synthetic-device-password-000000000"
TOKEN = "browser-synthetic-github-token-000000000000"
AUTH = "Basic " + base64.b64encode(("mytv:" + PASSWORD).encode()).decode()
A = "https://example.invalid/primary.m3u8"
B = "https://example.invalid/backup.m3u8"
BASE = "https://worker-fixture.example.invalid"
PATHS = ("/", "/catalog.json", "/live.m3u", "/live.m3u8", "/live.txt",
         "/tvbox.json", "/tvbox-legacy.json", "/download/live.m3u",
         "/download/live.txt", "/download/tvbox-legacy.json")


def wait_for(predicate, context, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.10)
    raise AssertionError(context)


def http_get(port, path, auth=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path, headers={"Authorization": auth} if auth else {})
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        conn.close()


def validate_transport(port):
    for path in PATHS:
        for auth in (None, "Bearer synthetic-wrong-password"):
            code, headers, body = http_get(port, path, auth)
            equal(code, 401, "unauthorized fixture response")
            check("Basic" in headers.get("www-authenticate", ""), "missing auth challenge")
            check("no-store" in headers.get("cache-control", ""), "private cache policy missing")
            check(A.encode() not in body and PASSWORD.encode() not in body, "unauthorized response leaked fixture")
    code, headers, body = http_get(port, "/tvbox.json", AUTH)
    equal(code, 200, "authenticated modern TVBox")
    equal([v["url"] for v in json.loads(body)["lives"]], [BASE+"/live.txt", BASE+"/live.m3u"], "modern links")
    check(b"@" not in body and TOKEN.encode() not in body and PASSWORD.encode() not in body, "configuration leaked")
    print("PASS loopback HTTP authentication isolation for all private routes", flush=True)


def run_browser(d, port, dest, mode):
    origin = f"http://127.0.0.1:{port}"
    d.cdp("Network.enable", {})
    d.cdp("Network.setBlockedURLs", {"urls":["*://example.invalid/*","*://*.example.invalid/*"]})
    d.cdp("Network.setExtraHTTPHeaders", {"headers":{"Authorization":AUTH}})
    d.cdp("Browser.setDownloadBehavior", {"behavior":"allow","downloadPath":str(dest)})
    d.viewport(390,844,True)
    d.go(origin+"/")
    equal(d.text("h1"), "MyTV 私人目录", "authorized private page")
    equal(d.count("article"), 4, "raw directory rows")
    equal(d.count("article script, article img, video, audio, iframe"), 0, "escaping or media isolation")
    check("未批准线路" in d.text("body"), "unapproved record kept in directory")
    check("<script>synthetic</script>" in d.text("body"), "synthetic markup not visible as text")
    check(PASSWORD not in d.text("body") and TOKEN not in d.text("body"), "fixture credential rendered")
    check(d.js("return Array.from(document.querySelectorAll('a')).every(a=>a.origin===location.origin && !a.search && !a.username && !a.password)"), "external link or credential URL in private page")
    equal(d.js("return location.href"), origin+"/", "no token in address")
    layout(d, "private mobile")
    print("PASS authenticated Chrome directory, mobile layout, escaping and no media elements", flush=True)

    for name in ("live.m3u","live.txt","tvbox-legacy.json"):
        path = dest/name
        d.click(f'a[href="/download/{name}"]')
        wait_for(lambda: path.is_file() and path.stat().st_size>0, "Chrome download missing: "+name)
        data=path.read_bytes()
        code, _, expected=http_get(port, "/"+name, AUTH)
        equal(code,200,"authenticated expected export")
        equal(data,expected,"browser download matches export bytes: "+name)
        text=data.decode()
        check(A in text and B in text and text.index(A)<text.index(B), "priority order missing")
        check("unapproved" not in text and "/official" not in text and PASSWORD not in text and TOKEN not in text, "download leaked nonapproved rows or credentials")
        if name.endswith(".json"):
            equal(json.loads(text)["lives"][0]["channels"][0]["urls"],[A,B],"legacy routes")
    equal(sorted(p.name for p in dest.iterdir()), ["live.m3u","live.txt","tvbox-legacy.json"], "only expected completed files")
    print("PASS real Chrome clicks download M3U, TXT, legacy TVBox; exact bytes and ordered approvals",flush=True)

    mode.write_text("fail",encoding="ascii")
    d.reload()
    check("Private catalog unavailable" in d.text("body"), "browser did not fail closed")
    check(A not in d.text("body") and "虚构频道" not in d.text("body"), "stale private directory in browser")
    code, _, body = http_get(port, "/download/live.m3u", AUTH)
    equal(code, 503, "download blocked during upstream failure")
    check(A.encode() not in body, "stale route leaked during upstream failure")
    mode.write_text("ok",encoding="ascii")
    d.reload()
    equal(d.text("h1"), "MyTV 私人目录", "browser recovery")
    d.viewport(1280,720)
    layout(d,"private TV")
    print("PASS browser upstream failure closes page/exports and recovers, large viewport",flush=True)


def terminate(proc):
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def main():
    chrome,driver_bin=binaries()
    node=shutil.which("node")
    if not node:
        raise RuntimeError("Preinstalled Node 20+ required, no install attempted")
    with tempfile.TemporaryDirectory(prefix="mytv-worker-browser-synthetic-") as tmp:
        root=Path(tmp);portfile=root/"port";mode=root/"mode";mode.write_text("ok",encoding="ascii")
        dest=root/"downloads";dest.mkdir()
        with (root/"adapter.log").open("wb") as adapterlog,(root/"driver.log").open("wb") as driverlog:
            adapter=subprocess.Popen([node,str(ROOT/"tests/private_worker_browser_fixture.mjs"),str(portfile),str(mode)],stdout=adapterlog,stderr=subprocess.STDOUT)
            try:
                wait_for(lambda: portfile.is_file() and bool(portfile.read_text()),"fixture did not start")
                port=int(portfile.read_text())
                validate_transport(port)
                driver_port=free_port()
                proc=subprocess.Popen([driver_bin,f"--port={driver_port}","--allowed-ips=127.0.0.1"],stdout=driverlog,stderr=subprocess.STDOUT)
                d=WebDriver(f"http://127.0.0.1:{driver_port}")
                try:
                    def ready():
                        try: return d.request("GET","/status").get("ready")
                        except (URLError,ConnectionError): return False
                    wait_for(ready,"ChromeDriver did not start")
                    d.start(chrome,root/"profile")
                    run_browser(d,port,dest,mode)
                finally:
                    try: d.close()
                    finally: terminate(proc)
            finally: terminate(adapter)
    print("Private Worker browser smoke passed (synthetic adapter; no private repo, real media or production TLS).")


if __name__=="__main__":
    main()
