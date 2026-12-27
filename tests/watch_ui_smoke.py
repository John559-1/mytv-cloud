"""Offline real-browser smoke suite using preinstalled Chrome and ChromeDriver.

Run from the repository root: python tests/watch_ui_smoke.py
Only a temporary synthetic site is served over loopback, with independent
CSP and network restrictions. No downloads or third-party Python dependencies.
A successful run is not evidence of HLS decoding or television playback.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent
ELEMENT = "element-6066-11e4-a52e-4f735466cecf"
CARDS = "#watchGrid .watch-card"
CHOOSE = "#watchGrid button[data-channel-key]"


def fixture():
    return {
        'demo': False, 'updated_at': '2026-01-01T12:00:00+00:00', 'tvbox_configs': True,
        'route_summary': {'channels':2,'channels_with_response':2,'backup_lines':1},
        'sources': [{'id':'fixture','state':'ok','count':4,'last_success':'2026-01-01T12:00:00+00:00'}],
        'channels': [
            {'channel_key':'a','name':'中文测试频道','group':'海外','source':'fixture','url':'https://example.invalid/primary.m3u8','state':'reachable','included':True,'preferred':True,'line_number':1,'line_count':2,'dns_ipv4':True},
            {'channel_key':'a','name':'中文测试频道','group':'海外','source':'fixture','url':'https://example.invalid/backup.m3u8','state':'failed','included':True,'preferred':False,'line_number':2,'line_count':2},
            {'channel_key':'b','name':'动画测试频道','group':'动漫','source':'fixture','url':'https://example.invalid/anime.m3u8','state':'reachable','included':True,'preferred':True,'line_number':1,'line_count':1},
            {'channel_key':'c','name':'已过滤频道','group':'其他','source':'fixture','url':'https://example.invalid/excluded.m3u8','state':'failed','included':False},
        ],
        'official_resources': [{'name':'官方测试入口','category':'港澳台','url':'https://example.invalid/official','note':'仅网页入口'}],
        'test_streams': [],
    }

class FixtureServer(ThreadingHTTPServer):
    daemon_threads = True


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        html = self.server.html
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.send_header("Cache-Control", "no-store")
        # Test-only policy: inline app logic/styles work, media and all
        # outbound content/network requests are blocked by the browser itself.
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src 'none'; connect-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(html)


def binaries():
    driver = (os.environ.get("CHROMEDRIVER_PATH") or shutil.which("chromedriver")
              or (str(Path(os.environ["CHROMEWEBDRIVER"], "chromedriver")) if os.environ.get("CHROMEWEBDRIVER") else None))
    chrome = (os.environ.get("CHROMIUM_PATH") or shutil.which("google-chrome")
              or shutil.which("chromium") or shutil.which("chromium-browser"))
    if not driver or not chrome or not Path(driver).is_file() or not Path(chrome).is_file():
        raise RuntimeError("Preinstalled matching Chrome/ChromeDriver are required; no browser will be downloaded.")
    return chrome, driver


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class WebDriver:
    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.session = None
        self.opener = build_opener(ProxyHandler({}))

    def request(self, method, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = Request(self.endpoint + path, body, {"Content-Type": "application/json"}, method=method)
        try:
            with self.opener.open(req, timeout=20) as response:
                return json.load(response)["value"]
        except HTTPError as exc:
            try:
                message = json.load(exc)["value"]["message"]
            except (KeyError, ValueError):
                message = "unknown error"
            raise RuntimeError(f"WebDriver {method} {path}: HTTP {exc.code}: {message}") from None

    def cmd(self, method, path, data=None):
        return self.request(method, "/session/" + self.session + path, data)

    def start(self, chrome, profile):
        result = self.request("POST", "/session", {"capabilities": {"alwaysMatch": {
            "browserName": "chrome",
            "goog:chromeOptions": {"binary": chrome, "args": [
                "--headless=new", "--window-size=1280,900", "--disable-dev-shm-usage",
                "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
                "--disable-component-update", "--disable-sync", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                "--user-data-dir="+str(profile),
            ]},
            "pageLoadStrategy": "normal",
            "timeouts": {"implicit": 1000, "pageLoad": 12000, "script": 5000},
        }}})
        self.session = result["sessionId"]
        print("Browser:", result["capabilities"].get("browserVersion", "unknown"), flush=True)

    def close(self):
        if self.session:
            self.cmd("DELETE", "")
            self.session = None

    def js(self, script, *args):
        return self.cmd("POST", "/execute/sync", {"script": script, "args": list(args)})

    def cdp(self, command, params):
        return self.cmd("POST", "/goog/cdp/execute", {"cmd": command, "params": params})

    def go(self, url):
        self.cmd("POST", "/url", {"url": url})

    def reload(self):
        self.cmd("POST", "/refresh", {})

    def element(self, selector):
        return self.cmd("POST", "/element", {"using": "css selector", "value": selector})[ELEMENT]

    def elcmd(self, method, selector, suffix, data=None):
        return self.cmd(method, "/element/" + self.element(selector) + suffix, data)

    def click(self, selector):
        self.elcmd("POST", selector, "/click", {})

    def type(self, selector, value):
        self.elcmd("POST", selector, "/value", {"text": value})

    def clear(self, selector):
        # Keyboard clear exercises actual input events (rather than script changing model state).
        box = self.element(selector)
        self.cmd("POST", "/element/" + box + "/value", {"text": "\ue009a\ue000\ue003"})

    def select(self, selector, value):
        self.click(selector + ' option[value="' + value + '"]')

    def count(self, selector):
        return len(self.cmd("POST", "/elements", {"using": "css selector", "value": selector}))

    def text(self, selector):
        return self.elcmd("GET", selector, "/text")

    def attr(self, selector, name):
        return self.js("return document.querySelector(arguments[0]).getAttribute(arguments[1])", selector, name)

    def visible(self, selector):
        return self.elcmd("GET", selector, "/displayed")

    def enabled(self, selector):
        return self.elcmd("GET", selector, "/enabled")

    def focus(self, selector):
        self.js("document.querySelector(arguments[0]).focus()", selector)

    def key(self, code):
        self.cmd("POST", "/actions", {"actions":[{"type":"key", "id":"remote", "actions":[
            {"type":"keyDown", "value":code}, {"type":"keyUp", "value":code}]}]})
        self.cmd("DELETE", "/actions")

    def viewport(self, width, height, mobile=False):
        self.cdp("Emulation.setDeviceMetricsOverride", {"width":width, "height":height,
                 "deviceScaleFactor":1, "mobile":mobile})

    def screenshot(self, path):
        import base64
        path.write_bytes(base64.b64decode(self.cmd("GET", "/screenshot")))


def equal(actual, expected, context):
    if actual != expected:
        raise AssertionError(f"{context}: expected {expected!r}, got {actual!r}")


def check(condition, context):
    if not condition:
        raise AssertionError(context)


def until(test, context):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if test():
            return
        time.sleep(0.08)
    raise AssertionError(context)


def install_media_fixture(driver, supported):
    # Native HLS capability and play failure are intentionally simulated.
    # Even if browser src handling is triggered, CSP + host rules block it.
    script = """
    window.__mytvErrors = [];
    window.addEventListener('error', event => {
      if (event.error) window.__mytvErrors.push(String(event.error));
    });
    window.addEventListener('unhandledrejection', event => {
      window.__mytvErrors.push(String(event.reason));
    });
    HTMLMediaElement.prototype.canPlayType = () => """ + ("'maybe'" if supported else "''") + """;
    HTMLMediaElement.prototype.play = function() {
      window.__mytvPlayCalls = (window.__mytvPlayCalls || 0) + 1;
      return Promise.reject(new Error('synthetic blocked playback'));
    };
    HTMLMediaElement.prototype.load = function(){};
    HTMLMediaElement.prototype.pause = function(){};
    """
    return driver.cdp("Page.addScriptToEvaluateOnNewDocument", {"source":script})["identifier"]


def layout(driver, context):
    check(driver.js("return document.documentElement.scrollWidth <= window.innerWidth"), context+" horizontal overflow")
    check(driver.js("return window.innerWidth > 0 && window.innerHeight > 0"), context+" viewport invalid")


def run_checks(d, url):
    d.cdp("Network.enable", {})
    d.cdp("Network.setBlockedURLs", {"urls":["*://example.invalid/*"]})
    synthetic = install_media_fixture(d, True)
    d.viewport(390, 844, True)
    d.go(url)
    equal(d.count(CARDS), 2, "distinct included channels")
    check("已过滤频道" not in d.text("#watchGrid"), "excluded channel exposed in watching center")
    equal(d.text("#watchCount"), "2 个观看入口", "watch count")
    layout(d, "mobile")
    d.type("#watchSearch", "动画")
    equal(d.count(CARDS), 1, "search filters")
    check("动画测试频道" in d.text(CARDS), "search selected incorrect channel")
    d.clear("#watchSearch")
    equal(d.count(CARDS), 2, "search clear")
    d.select("#watchCategory", "海外")
    equal(d.count(CARDS), 1, "category filter")
    d.select("#watchCategory", "all")
    equal(d.count(CARDS), 2, "category clear")
    print("PASS mobile grouping, search, categories, excluded channel", flush=True)

    d.click(CHOOSE)
    check(d.visible("#playerBox"), "route selector visible")
    equal(d.count("#routeChoice option"), 2, "deduplicated channel routes")
    check("首选线路" in d.text("#routeChoice option"), "primary route label")
    equal(d.attr("#openRoute", "href"), "https://example.invalid/primary.m3u8", "primary route initial")
    equal(d.attr("#videoPlayer", "src"), None, "no connection on route select")
    d.select("#routeChoice", "1")
    equal(d.attr("#openRoute", "href"), "https://example.invalid/backup.m3u8", "backup route")
    equal(d.attr("#videoPlayer", "src"), None, "no connection until user action")
    d.click("#startPlayer")
    equal(d.attr("#videoPlayer", "src"), "https://example.invalid/backup.m3u8", "explicit synthetic attempt")
    equal(d.js("return window.__mytvPlayCalls || 0"), 1, "one explicit synthetic play call")
    until(lambda: any(x in d.text("#playerMessage") for x in ("网页播放失败", "当前线路无法")), "failure message not shown")
    d.select("#routeChoice", "0")
    equal(d.attr("#videoPlayer", "src"), None, "route change resets attempt")
    d.click("#stopPlayer")
    equal(d.attr("#videoPlayer", "src"), None, "close clears source")
    check(not d.visible("#playerBox"), "player hidden on close")
    equal(d.js("return document.activeElement.dataset.channelKey"), "live:a", "close restores channel focus")
    print("PASS explicit route selection, simulated playback failure, backup and close", flush=True)

    d.click(CARDS+" .favorite")
    d.click("[data-watch-tab=favorites]")
    equal(d.count(CARDS), 1, "favorite live channel")
    d.click("[data-watch-tab=official]")
    equal(d.count(CARDS), 1, "separate official webpage")
    equal(d.attr(CARDS+" a", "href"), "https://example.invalid/official", "official entry href")
    equal(d.count(CHOOSE), 0, "official webpage not a live channel")
    d.click(CARDS+" .favorite")
    equal(d.js("return window.__mytvErrors"), [], "no uncaught errors before reload")
    d.reload()
    d.click("[data-watch-tab=favorites]")
    equal(d.count(CARDS), 2, "favorites persist on this device")
    check(not d.js("return !!document.querySelector('#videoPlayer').getAttribute('src')"), "no autoload after reload")
    print("PASS favorite persistence and official webpage separation", flush=True)

    d.click("#tvMode")
    check(d.js("return document.body.classList.contains('tv-mode')"), "TV mode enabled")
    d.viewport(1280, 720)
    d.click("[data-watch-tab=live]")
    d.focus(CHOOSE)
    check(d.js("return document.activeElement===document.querySelector(arguments[0])", CHOOSE), "initial focus")
    d.key("\ue014")  # Real W3C ArrowRight key event.
    check(d.js("return document.activeElement!==document.querySelector(arguments[0]) && document.activeElement!==document.body", CHOOSE), "remote right arrow failed to move")
    d.reload()
    equal(d.attr("#tvMode", "aria-pressed"), "true", "TV mode persisted")
    layout(d, "TV")
    equal(d.js("return window.__mytvErrors"), [], "no uncaught TV errors")
    print("PASS TV mode, remote arrow key, persistence and large viewport", flush=True)

    screenshot_dir=os.environ.get("MYTV_SCREENSHOT_DIR")
    if screenshot_dir:
        dest=Path(screenshot_dir);dest.mkdir(parents=True,exist_ok=True)
        d.screenshot(dest/"watch-tv.png")
    # Remove the first init script, then test an unsupported-HLS page in
    # the same origin. Disable TV mode to test narrow layout normally.
    d.cdp("Page.removeScriptToEvaluateOnNewDocument", {"identifier":synthetic})
    install_media_fixture(d, False)
    d.viewport(390, 844, True)
    d.reload()
    d.click("#tvMode")
    d.click(CHOOSE)
    check(not d.enabled("#startPlayer"), "unsupported HLS should disable browser play")
    check("没有原生 HLS 支持" in d.text("#playerMessage"), "external player fallback missing")
    equal(d.attr("#openRoute","href"), "https://example.invalid/primary.m3u8", "fallback route retained")
    equal(d.attr("#videoPlayer","src"), None, "unsupported browser never connects")
    equal(d.js("return window.__mytvErrors"), [], "no uncaught fallback errors")
    layout(d, "mobile fallback")
    if screenshot_dir:
        d.click("#stopPlayer");d.screenshot(dest/"watch-mobile.png")
    print("PASS unsupported HLS fallback; no real media fetched", flush=True)


def main():
    chrome, driver_bin = binaries()
    with tempfile.TemporaryDirectory(prefix="mytv-ui-synthetic-") as tmp:
        temp = Path(tmp)
        fixture_data = json.dumps(fixture(), ensure_ascii=False)
        template = (ROOT/"site/index.html").read_text(encoding="utf-8")
        if template.count("__MYTV_DATA__") != 1:
            raise RuntimeError("Expected one template data marker")
        html = template.replace("__MYTV_DATA__", fixture_data).encode()
        with FixtureServer(("127.0.0.1", 0), FixtureHandler) as server:
            server.html = html
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = free_port()
            with (temp/"driver.log").open("wb") as log:
                process = subprocess.Popen([driver_bin, f"--port={port}", "--allowed-ips=127.0.0.1"],
                                           stdout=log, stderr=subprocess.STDOUT)
                driver = WebDriver(f"http://127.0.0.1:{port}")
                try:
                    deadline = time.monotonic() + 10
                    while True:
                        if process.poll() is not None:
                            raise RuntimeError("ChromeDriver exited before ready")
                        try:
                            if driver.request("GET", "/status").get("ready"):
                                break
                        except (URLError, ConnectionError):
                            pass
                        if time.monotonic() > deadline:
                            raise RuntimeError("ChromeDriver did not become ready")
                        time.sleep(0.1)
                    driver.start(chrome, temp/"profile")
                    run_checks(driver, f"http://127.0.0.1:{server.server_port}/index.html")
                finally:
                    try:
                        driver.close()
                    finally:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                        server.shutdown()
                        thread.join(timeout=2)
    print("UI smoke passed: real Chrome/ChromeDriver, synthetic fixtures and media behavior only.")


if __name__ == "__main__":
    main()
