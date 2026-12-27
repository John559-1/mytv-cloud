"""Optional offline browser smoke test (Playwright + Chromium preinstalled).
Synthetic only: no real channel, official website or media requests.
Run from repository root: python tests/watch_ui_smoke.py
"""
import json, os, shutil, threading, tempfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent.parent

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

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_): pass

with tempfile.TemporaryDirectory() as tmp:
    html=(ROOT/'site/index.html').read_text().replace('__MYTV_DATA__',json.dumps(fixture(),ensure_ascii=False))
    Path(tmp,'index.html').write_text(html)
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietHandler,directory=tmp)); threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}/index.html'
    try:
        with sync_playwright() as pw:
            binary=os.environ.get('CHROMIUM_PATH') or (pw.chromium.executable_path if Path(pw.chromium.executable_path).exists() else None) or shutil.which('chromium') or shutil.which('google-chrome')
            browser=pw.chromium.launch(executable_path=binary,args=['--no-sandbox'])
            page=browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
            errors=[]; external=[]
            page.on('pageerror',lambda e: errors.append(str(e)))
            def block_external(route):
                if route.request.url.startswith(url.rsplit('/',1)[0]+'/'): route.continue_()
                else: external.append(route.request.url);route.abort()
            page.route('**/*',block_external)
            # Spoof native capability only to exercise the button and source selection. No media is fetched.
            page.add_init_script("HTMLMediaElement.prototype.canPlayType = () => 'maybe'; HTMLMediaElement.prototype.play = function(){return Promise.reject(new Error('synthetic blocked playback'))}; HTMLMediaElement.prototype.load = function(){}; HTMLMediaElement.prototype.pause = function(){};")
            page.goto(url)
            cards=page.locator('#watchGrid .watch-card');assert cards.count()==2
            assert '已过滤频道' not in page.locator('#watchGrid').inner_text()
            assert page.locator('#watchCount').inner_text()=='2 个观看入口'
            page.locator('#watchSearch').fill('动画');assert cards.count()==1
            page.locator('#watchSearch').fill('');page.locator('#watchCategory').select_option('海外');assert cards.count()==1
            page.locator('#watchCategory').select_option('all')
            cards.first.get_by_role('button',name='选择线路').click()
            assert page.locator('#playerBox').is_visible();assert page.locator('#routeChoice option').count()==2
            assert page.locator('#videoPlayer').get_attribute('src') is None
            page.locator('#routeChoice').select_option('1');assert page.locator('#openRoute').get_attribute('href')=='https://example.invalid/backup.m3u8'
            page.locator('#startPlayer').click();assert page.locator('#videoPlayer').get_attribute('src')=='https://example.invalid/backup.m3u8'
            expect(page.locator('#playerMessage')).to_contain_text('网页播放失败')
            page.locator('#stopPlayer').click();assert page.locator('#videoPlayer').get_attribute('src') is None
            assert not page.locator('#playerBox').is_visible()
            cards.first.locator('.favorite').click();page.locator('[data-watch-tab=favorites]').click();assert cards.count()==1
            page.locator('[data-watch-tab=official]').click();assert cards.count()==1
            assert cards.first.get_by_role('link',name='打开官方入口').get_attribute('href')=='https://example.invalid/official'
            assert cards.first.locator('button[data-channel-key]').count()==0
            cards.first.locator('.favorite').click();page.reload();page.locator('[data-watch-tab=favorites]').click();assert cards.count()==2
            page.locator('#tvMode').click();assert page.locator('body').evaluate("e=>e.classList.contains('tv-mode')")
            page.set_viewport_size({'width':1280,'height':720});page.locator('[data-watch-tab=live]').click();first=cards.first.get_by_role('button',name='选择线路');first.focus();page.keyboard.press('ArrowRight');assert not first.evaluate('e=>e===document.activeElement')
            page.reload();assert page.locator('#tvMode').get_attribute('aria-pressed')=='true'
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            # A browser without native HLS receives the external player fallback, not a silent unsupported playback attempt.
            page2=browser.new_page(viewport={'width':390,'height':844});page2.route('**/*',block_external);page2.add_init_script("HTMLMediaElement.prototype.canPlayType = () => ''; ");page2.goto(url)
            page2.locator('#watchGrid button[data-channel-key]').first.click();assert page2.locator('#startPlayer').is_disabled();assert '没有原生 HLS 支持' in page2.locator('#playerMessage').inner_text();assert page2.locator('#openRoute').get_attribute('href')=='https://example.invalid/primary.m3u8';assert page2.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            if os.environ.get('MYTV_SCREENSHOT_DIR'):
                dest=Path(os.environ['MYTV_SCREENSHOT_DIR']);dest.mkdir(parents=True,exist_ok=True)
                page2.locator('#stopPlayer').click();page2.screenshot(path=str(dest/'watch-mobile.png'));page.screenshot(path=str(dest/'watch-tv.png'))
            assert not errors,errors
            assert not [u for u in external if not u.startswith('https://example.invalid/')],external
            browser.close()
            print('UI smoke passed: grouping, filters, routes, playback fallback, favorites, official separation, TV focus, mobile layout; no real media fetched.')
    finally:
        server.shutdown()
