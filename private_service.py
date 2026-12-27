"""Independent, read-only household catalog service. Never run in GitHub Pages CI.

Only operator-entered direct live approvals become subscription entries.
GitHub sync reads explicitly configured CSV files, never URLs inside those files.
No media, redirects, public exports, passwords in URLs, or third-party scripts.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import csv
from dataclasses import dataclass
from html import escape
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
from pathlib import Path
import re
import ssl
import stat
import threading
import time
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_CSV = 1024 * 1024
MAX_API = 2 * MAX_CSV
MAX_ROWS = 10000
MAX_FIELD = 16384
FIELDS = frozenset(("type", "name", "url", "status", "note"))
ROUTES = frozenset(("/", "/catalog.json", "/live.m3u", "/live.m3u8", "/live.txt", "/tvbox.json", "/tvbox-legacy.json"))
USERNAME = "mytv"
CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


def bounded_file(path, maximum):
    with Path(path).open("rb") as f:
        value = f.read(maximum + 1)
    if len(value) > maximum:
        raise ValueError("File exceeds configured size limit")
    return value


def read_secret(path):
    # Avoid following links and accidentally reading broadly accessible files.
    import os
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as f:
        mode = os.fstat(f.fileno()).st_mode
        if not stat.S_ISREG(mode) or (os.name == "posix" and mode & 0o077):
            raise ValueError("Secret must be a regular file with owner-only permissions")
        raw = f.read(4097)
    if len(raw) > 4096:
        raise ValueError("Secret too large")
    value = raw.decode("ascii").strip()
    if len(value) < 32 or not re.fullmatch(r"[A-Za-z0-9_.~-]+", value):
        raise ValueError("Use a strong random secret (at least 32 characters)")
    return value


def safe_url(s):
    if not isinstance(s, str) or len(s) > MAX_FIELD or not re.match(r"^https?://", s, re.I):
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in s) or "\\" in s:
        return False
    try:
        p = urlsplit(s)
        return bool(p.hostname and not p.username and not p.password and p.port != 0)
    except ValueError:
        return False


def parse_catalog(data):
    if len(data) > MAX_CSV:
        raise ValueError("CSV exceeds size limit")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if not reader.fieldnames or len(reader.fieldnames) != len(FIELDS) or set(reader.fieldnames) != FIELDS:
        raise ValueError("Invalid CSV header")
    rows, seen = [], set()
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise ValueError("Too many catalog records")
        if None in row or any(not isinstance(v, str) or len(v) > MAX_FIELD for v in row.values()):
            raise ValueError("Invalid CSV record")
        r = {k: v.strip() for k, v in row.items()}
        # URL records remain directory entries. Neither status nor suffix is proof of rights.
        if not r["type"] or not r["name"] or not safe_url(r["url"]) or r["url"] in seen:
            continue
        rows.append(r)
        seen.add(r["url"])
    return rows


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected GitHub API redirect")


def github_request(repo, ref, path, token, opener=None):
    if not isinstance(repo, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or any(p in (".", "..") for p in repo.split("/")):
        raise ValueError("Invalid repository identifier")
    if not isinstance(ref, str) or not ref or len(ref) > 200 or any(ord(c) < 32 for c in ref):
        raise ValueError("Invalid GitHub ref")
    if (not isinstance(path, str) or not path.endswith(".csv") or len(path) > 256
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", p) or p in (".", "..") for p in path.split("/"))):
        raise ValueError("Use an explicit CSV repository path")
    if not re.fullmatch(r"[A-Za-z0-9_.~-]{32,4096}", token):
        raise ValueError("Invalid GitHub read token")
    url = "https://api.github.com/repos/" + repo + "/contents/" + quote(path, safe="/") + "?" + urlencode({"ref": ref})
    request = Request(url, headers={"Accept": "application/vnd.github+json",
                                   "Authorization": "Bearer " + token,
                                   "X-GitHub-Api-Version": "2022-11-28",
                                   "User-Agent": "MyTV-Private-Catalog/1.0"}, method="GET")
    # No ambient proxy, cookies, redirects or token-bearing URLs.
    op = opener or build_opener(ProxyHandler({}), NoRedirect())
    with op.open(request, timeout=10) as response:
        if response.status != 200:
            raise ValueError("GitHub API did not return a file")
        body = response.read(MAX_API + 1)
    if len(body) > MAX_API:
        raise ValueError("GitHub API response too large")
    item = json.loads(body)
    if not isinstance(item, dict) or item.get("type") != "file" or item.get("encoding") != "base64":
        raise ValueError("Expected a GitHub base64 CSV file")
    if item.get("path") != path or type(item.get("size")) is not int or not 0 <= item["size"] <= MAX_CSV:
        raise ValueError("GitHub file metadata mismatch")
    raw = base64.b64decode("".join(item["content"].splitlines()), validate=True)
    if len(raw) != item["size"]:
        raise ValueError("GitHub file size mismatch")
    return raw


def load_catalog(source, opener=None):
    mode = source["mode"]
    files = source["files"]
    if (not isinstance(files, list) or not 1 <= len(files) <= 4
            or not all(isinstance(f, str) for f in files) or len(set(files)) != len(files)):
        raise ValueError("Select one to four distinct CSV files")
    if mode == "github":
        token = read_secret(source["token_file"])
        load = lambda filename: github_request(source["repository"], source.get("ref", "main"), filename, token, opener)
    elif mode == "local":
        load = lambda filename: bounded_file(filename, MAX_CSV)
    else:
        raise ValueError("Unknown catalog source mode")
    combined, seen = [], set()
    for filename in files:
        for row in parse_catalog(load(filename)):
            if row["url"] not in seen:
                combined.append(row)
                seen.add(row["url"])
                if len(combined) > MAX_ROWS:
                    raise ValueError("Combined catalog exceeds row limit")
    return combined


def label(s):
    # Prevent control characters, quoted M3U attribute injection and TXT delimiters.
    if not isinstance(s, str) or not s.strip() or len(s) > 200 or any(ord(c) < 32 or ord(c) == 127 for c in s):
        raise ValueError("Invalid channel name or group")
    return " ".join(s.split()).replace('"', "＂").replace(",", "，").replace("#", "＃")


def approved_channels(rows, approvals):
    """Only exact, manually approved, presently listed direct routes are exported.

    Catalog metadata is not approval. No automatic suffix/kind inference or probing.
    A changed/missing URL is not included until explicitly approved.
    """
    if not isinstance(approvals, list) or len(approvals) > MAX_ROWS:
        raise ValueError("Invalid approval list")
    present = {r["url"] for r in rows}
    checked, seen = [], set()
    for item in approvals:
        if not isinstance(item, dict) or set(item) != {"kind", "name", "group", "url", "priority", "authorization_note"}:
            raise ValueError("Invalid direct-channel approval")
        if item["kind"] != "direct-live" or not safe_url(item["url"]) or not isinstance(item["authorization_note"], str) or not item["authorization_note"].strip():
            raise ValueError("Explicit authorized direct-live approval required")
        name, group = label(item["name"]), label(item["group"])
        if type(item["priority"]) is not int or not 0 <= item["priority"] <= 10000:
            raise ValueError("Invalid route priority")
        checked.append({"name": name, "group": group, "url": item["url"], "priority": item["priority"]})
    # Preserve group/channel order by first occurrence; stable line priority.
    groups = {}
    for item in checked:
        if item["url"] not in present:
            continue
        groups.setdefault((item["group"], item["name"]), []).append(item)
    result = []
    for items in groups.values():
        for row in sorted(items, key=lambda r: (r["priority"], r["url"])):
            if row["url"] not in seen:
                seen.add(row["url"])
                result.append(row)
    return result


def encode_json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def exports(channels, base):
    m3u = ["#EXTM3U"]
    txt = []
    groups = {}
    # Consolidate groups for consistent M3U, TXT and legacy JSON order.
    for c in channels:
        groups.setdefault(c["group"], {}).setdefault(c["name"], []).append(c["url"])
    legacy = []
    for group, entries in groups.items():
        txt.append(group + ",#genre#")
        legacy.append({"group": group, "channels": [{"name": n, "urls": urls} for n, urls in entries.items()]})
        for name, urls in entries.items():
            for url in urls:
                m3u.extend([f'#EXTINF:-1 group-title="{group}",{name}', url])
                txt.append(name + "," + url)
    def lines(items): return ("\n".join(items) + "\n").encode("utf-8")
    standard = {"sites": [], "parses": [], "flags": []}
    return {"/live.m3u": ("application/vnd.apple.mpegurl", lines(m3u)),
            "/live.m3u8": ("application/vnd.apple.mpegurl", lines(m3u)),
            "/live.txt": ("text/plain; charset=utf-8", lines(txt)),
            "/tvbox.json": ("application/json; charset=utf-8", encode_json({**standard, "lives": [
                {"name": "MyTV Private TXT", "type": 0, "url": base + "/live.txt"},
                {"name": "MyTV Private M3U", "type": 0, "url": base + "/live.m3u"}]})),
            "/tvbox-legacy.json": ("application/json; charset=utf-8", encode_json({**standard, "lives": legacy}))}


@dataclass(frozen=True)
class Snapshot:
    rows: tuple
    channels: tuple
    refreshed: float


class Catalog:
    def __init__(self, source, approvals_path, stale_seconds=72*3600, clock=time.time, loader=load_catalog):
        self.source, self.approvals_path, self.stale_seconds = source, approvals_path, stale_seconds
        self.clock, self.loader = clock, loader
        self._lock = threading.Lock()
        self._snapshot = None
        self._failed = False

    def refresh(self):
        try:
            rows = self.loader(self.source)
            approvals = json.loads(bounded_file(self.approvals_path, MAX_CSV))
            channels = approved_channels(rows, approvals)
            snap = Snapshot(tuple(rows), tuple(channels), self.clock())
        except Exception:
            # Never emit private CSV, URL, exception body or token to logs.
            with self._lock:
                self._failed = True
                # Fail closed on any error: a malformed/revoked approval file must
                # not preserve old line approvals. Directory snapshot may remain.
                if self._snapshot:
                    self._snapshot = Snapshot(self._snapshot.rows, (), self._snapshot.refreshed)
            return False
        with self._lock:
            self._snapshot = snap
            self._failed = False
        return True

    def get(self):
        with self._lock:
            snap, failed = self._snapshot, self._failed
            if snap is None or self.clock() - snap.refreshed > self.stale_seconds:
                return None, "unavailable"
            return snap, "stale" if failed else "current"


def page(snap, state, q=""):
    q = q[:200].casefold()
    recs = [r for r in snap.rows if not q or any(q in r[k].casefold() for k in ("name", "type", "status", "note"))]
    # Keep HTML bounded; full authenticated catalog available separately.
    records = []
    for r in recs[:200]:
        v = {k: escape(r[k]) for k in FIELDS}
        records.append(f'<article><h3>{v["name"]}</h3><p>{v["type"]} · 原始状态：{v["status"]}</p><p>{v["note"]}</p><code>{v["url"]}</code></article>')
    links = "".join(f'<a href="{p}">{label}</a>' for p, label in (
        ("/catalog.json", "目录 JSON"), ("/live.m3u", "M3U"), ("/live.txt", "TXT"),
        ("/tvbox.json", "新版 TVBox"), ("/tvbox-legacy.json", "旧版 TVBox")))
    banner = "上次读取失败；所有直播导出暂停，目录为旧快照。" if state == "stale" else "已同步目录。原始状态不代表授权或可播放。"
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>MyTV 私人源</title><style>body{{font:16px/1.6 system-ui,sans-serif;background:#091623;color:#edf6fb;max-width:900px;margin:auto;padding:20px}}'
            f'a{{color:#77edc0;margin-right:16px}}article{{border-top:1px solid #486073;padding-bottom:12px;overflow-wrap:anywhere}}'
            f'input,button{{font:inherit;padding:10px;max-width:90%}}a:focus,button:focus,input:focus{{outline:3px solid #77edc0}}</style>'
            f'<h1>MyTV 私人源</h1><p>{banner}</p><p>目录 {len(snap.rows)} 条 · 已明确批准的直连线路 {len(snap.channels)} 条</p>'
            f'<nav>{links}</nav><form action="/" method="get"><label>搜索目录 <input name="q" maxlength="200" value="{escape(q, quote=True)}"></label><button>搜索</button></form>'
            f'<p>匹配 {len(recs)} 条（最多显示 200 条）。只显示文本，不自动访问源。</p>{"".join(records)}</html>').encode("utf-8")


class PrivateHTTP(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 12
    allow_reuse_address = False
    def __init__(self, address, catalog, password, base):
        self.catalog, self.password, self.base = catalog, password, base
        self.expected_host = urlsplit(base).netloc.lower()
        super().__init__(address, Handler)
        self.slots = threading.BoundedSemaphore(16)
        self.tls_context = None

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            if self.tls_context is not None:
                # Bound the handshake inside a worker, not the accepting thread.
                request.settimeout(10)
                try:
                    request = self.tls_context.wrap_socket(request, server_side=True)
                except OSError:
                    self.shutdown_request(request)
                    return
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass  # No exception dumps, private paths or headers.


class Handler(BaseHTTPRequestHandler):
    server_version = "MyTVPrivate"
    sys_version = ""

    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, *args):
        pass

    def authorized(self):
        headers = self.headers.get_all("Authorization") or []
        if len(headers) != 1 or len(headers[0]) > 8192:
            return False
        scheme, _, credential = headers[0].partition(" ")
        try:
            if scheme.lower() == "basic":
                value = base64.b64decode(credential, validate=True)
                expected = (USERNAME + ":" + self.server.password).encode("ascii")
            elif scheme.lower() == "bearer":
                value = credential.encode("ascii")
                expected = self.server.password.encode("ascii")
            else:
                return False
            return hmac.compare_digest(value, expected)
        except (ValueError, UnicodeError, binascii.Error):
            return False

    def reply(self, status, ctype, body, head=False):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, private, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Connection", "close")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="MyTV Private", charset="UTF-8"')
        self.end_headers()
        self.close_connection = True
        if not head and body:
            self.wfile.write(body)

    def do_GET(self):
        self.serve_private(False)

    def do_HEAD(self):
        self.serve_private(True)

    def serve_private(self, head):
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].lower() != self.server.expected_host:
            return self.reply(400, "text/plain", b"Invalid host", head)
        if not self.authorized():
            return self.reply(401, "text/plain", b"Authentication required", head)
        try:
            parts = urlsplit(self.path)
        except ValueError:
            return self.reply(400, "text/plain", b"Invalid request", head)
        # Reject URL credentials, absolute URLs, unexpected paths, and query-token auth.
        if parts.scheme or parts.netloc or parts.fragment or parts.path not in ROUTES:
            return self.reply(404, "text/plain", b"Not found", head)
        from urllib.parse import parse_qs
        q = {}
        if parts.query:
            try:
                q = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            except ValueError:
                return self.reply(400, "text/plain", b"Invalid query", head)
            if parts.path != "/" or set(q) != {"q"} or len(q.get("q", [""])[0]) > 200:
                return self.reply(400, "text/plain", b"Invalid query", head)
        snap, state = self.server.catalog.get()
        if snap is None:
            return self.reply(503, "text/plain", b"Catalog unavailable", head)
        if parts.path == "/":
            ctype, body = "text/html; charset=utf-8", page(snap, state, q.get("q", [""])[0])
        elif parts.path == "/catalog.json":
            ctype, body = "application/json; charset=utf-8", encode_json({"state": state, "rows": list(snap.rows), "approved_line_count": len(snap.channels)})
        else:
            if state != "current":
                return self.reply(503, "text/plain", b"Live approvals unavailable", head)
            ctype, body = exports(snap.channels, self.server.base)[parts.path]
        return self.reply(200, ctype, body, head)

    def do_POST(self):
        self.reply(405, "text/plain", b"Read only")

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_POST


def validate_network(config):
    bind = config.get("bind", "127.0.0.1")
    addr = ipaddress.IPv4Address(bind)
    port = config.get("port", 8765)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid server port")
    base = config["base_url"].rstrip("/")
    p = urlsplit(base)
    if not safe_url(base) or p.scheme not in ("http", "https") or p.path or p.query or p.fragment:
        raise ValueError("Base must be an HTTP(S) origin without credentials or path")
    tls = config.get("tls")
    if tls is not None and (not isinstance(tls, dict) or set(tls) != {"certfile", "keyfile"} or p.scheme != "https"):
        raise ValueError("TLS requires certificate, private key and HTTPS base URL")
    if not addr.is_loopback and (not tls or p.scheme != "https"):
        raise ValueError("Non-loopback binding requires TLS")
    if p.scheme == "http" and (not addr.is_loopback or p.hostname not in ("127.0.0.1", "localhost") or (p.port or 80) != port):
        raise ValueError("Plain HTTP permitted only on the configured loopback port")
    return bind, port, base, tls


def main():
    parser = argparse.ArgumentParser(description="Independent authenticated MyTV household service")
    parser.add_argument("--config", type=Path, required=True, help="Local config file outside public repo")
    args = parser.parse_args()
    try:
        config = json.loads(bounded_file(args.config, MAX_CSV))
        bind, port, base, tls = validate_network(config)
        interval = config.get("refresh_seconds", 21600)
        if type(interval) is not int or not 60 <= interval <= 86400:
            raise ValueError("Invalid refresh interval")
        service = Catalog(config["source"], config["approvals_file"])
        password = read_secret(config["device_secret_file"])
        if config["source"].get("mode") == "github" and hmac.compare_digest(password, read_secret(config["source"]["token_file"])):
            raise ValueError("Device password must differ from GitHub token")
        server = PrivateHTTP((bind, port), service, password, base)
        if tls:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(tls["certfile"], tls["keyfile"])
            server.tls_context = ctx
    except Exception:
        raise SystemExit("Private service configuration invalid; inspect local paths, permissions and settings (no details logged)")
    stop = threading.Event()
    def refresh_loop():
        while not stop.is_set():
            ok = service.refresh()
            if stop.wait(interval if ok else min(interval, 300)):
                break
    thread = threading.Thread(target=refresh_loop, daemon=True)
    thread.start()
    print("Private service started; use the configured authenticated address.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
