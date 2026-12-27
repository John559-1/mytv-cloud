# MyTV Cloud

面向 iPhone + Fire TV 的云端 IPTV 目录管理工具。**不提供直播视频、不转发视频、不绕过地区或付费限制。**

## 当前状态

- 可运行的 Python 3.12 标准库程序，不需要 pip 第三方依赖；
- 读取公开授权 M3U / TXT / 单频道 URL；保留频道名、EPG ID、台标；
- 全局按准确 URL 去重；同组频道按规范化 EPG ID（没有 ID 时按规范化完整名称）归并，不模糊合并不同版本；保留不同线路并稳定排序；
- 通过清单响应检测、分阶段淘汰连续失败条目；403/401/451/429 单独标为可能受限；
- 上游临时失败时，最多保留72小时最后一次成功读取的来源清单；修改来源时不保留旧版；
- 每批最多350条、8个线程，按上次检查时间轮换；
- 输出 M3U、M3U8、TXT、仅清单响应正常 M3U、状态 JSON，及移动端查看页；
- 已部署 GitHub Pages，GitHub Actions 每6小时自动更新；发布前验证各订阅，发布后核对公网文件哈希与本次运行 ID；
- 公开观看入口与订阅清单分离，官网入口不会伪装成 IPTV 直链。

生产 `config.json` 正式直链：

- RetroStrange TV：频道运营方在 https://live.retrostrange.com/ 提供 HLS 地址及明确嵌入许可。
- Sleutelstad TV（荷兰语地方新闻与纪录节目）：[电视台官文](https://sleutelstad.nl/2026/12/24/kijk-sleutelstad-tv-tijdens-de-kerstdagen/) 确认自有直播站点；[Owncast 目录说明](https://owncast.directory/about) 记载运营方主动同意公开列出，[官方 IPTV 使用指南](https://owncast.online/docs/watching-streams/) 明确公布第三方 IPTV/M3U 播放方式。2026-12-27 核对确切节目名与 HLS 地址在运营方主动加入的目录内，原站公开状态 API 报告直播中，HLS 主清单 HTTP 200；仅将原站地址提供给播放器，不存储或转发节目。每次刷新重新核对目录中的确切名称和地址，未列出或目录异常时暂时移除该频道，不沿用旧缓存。

其他未经确认的来源不直接公开；不导入整个 Owncast 目录，也不探测、持久化或发布其他目录条目。 DTV-8 虽提供 M3U8，但官方限制圭亚那及个人观看，已排除。演示频道均为 example.invalid 虚构地址，不能用来观看。测试通过并不意味真实频道可播放。

## 当前使用入口（已部署）

主页：https://john559-1.github.io/mytv-cloud/

| 客户端 | 订阅地址 |
|---|---|
| TVBox 新版配置 | https://john559-1.github.io/mytv-cloud/tvbox.json |
| TVBox 旧版配置 | https://john559-1.github.io/mytv-cloud/tvbox-legacy.json |
| M3U | https://john559-1.github.io/mytv-cloud/live.m3u |
| TXT | https://john559-1.github.io/mytv-cloud/live.txt |
| 简化英文 TXT | https://john559-1.github.io/mytv-cloud/compat.txt |
| 公网完整性报告 | https://john559-1.github.io/mytv-cloud/health.json |

2026-12-27 03:12（纽约时间）已部署并通过 36 项单元测试、16 个公网文件一致性校验（[Actions 运行](https://github.com/John559-1/mytv-cloud/actions/runs/52079571880)）。正式频道 2 个、清单响应正常且域名可解析为公网 IPv4 的频道 2 个、实际备用线路 0 条，另有 24 个官方网页入口和独立兼容性测试样本。新增频道 Sleutelstad TV 为荷兰语，不是中文频道。此结果不是手机或电视真机播放证明。

## 多线路管理

- 相同频道首选清单响应正常线路；同状态再按公网 IPv4 DNS、失败次数、配置优先级、响应时间与 URL 稳定排序。
- 主线路检测失败时健康备用线路排在前面；连续两次确定失败则移出正式订阅；恢复后重新收录。可能受限响应不等于已失效。
- M3U/TXT 的线路顺序与 TVBox 旧版 JSON 的频道内 URL 顺序一致；状态页区分独立频道、主线路、备用线路、测试样本、官方网页入口。
- 每次刷新才重新排序，客户端需刷新订阅；具体客户端是否自动切换由播放器决定，不保证实时无缝切换。现有真实频道暂未获得授权备用线路，故障切换由模拟数据验证。

## 观看中心（手机与电视浏览器）

- 「正式直播」依据实际收录频道分组；同频道不同线路在一个卡片内，默认选择排序后的首选线路。可手动切换及复制线路；不承诺客户端实时自动切换。
- 「官方观看」独立列出运营方网站或官方频道页面；网页入口不会写入 M3U、TXT 或 TVBox 直播清单。2026-12-27 核对民视新闻、澳广视 TDM、新唐人亚太的官方直播入口；不代表美国地区的每一节目均可播放。
- 支持搜索、分类、收藏与电视大屏方向键导航；收藏和大屏偏好仅保存于本机浏览器，未上传至云端。
- 浏览器内播放仅在浏览器有原生 HLS 支持且线路为 HTTPS 时提供，用户主动点击才连接原站。无需第三方播放器脚本，不转发媒体；无原生 HLS 支持或播放失败，请复制线路到 IPTV 播放器，继续使用原订阅地址。网页显示播放状态依据该浏览器实际媒体事件，云端清单检测不等于播放成功。
- 离线真实浏览器 UI 测试：独立 [watch-ui 工作流](.github/workflows/watch-ui.yml) 在 GitHub Ubuntu 24.04 runner 使用预装 Chrome、ChromeDriver；在已有同版本浏览器和驱动的环境也可运行 `python tests/watch_ui_smoke.py`（仅 Python 标准库，无新依赖；可通过 `CHROMIUM_PATH`、`CHROMEDRIVER_PATH` 指定二进制）。仅使用 loopback 虚构页面，测试 CSP 和域名解析规则阻止真实媒体及站外访问；模拟 HLS 能力与播放错误，验证筛选、备用线路、收藏刷新、官方网页隔离、电视方向键和手机/电视布局。不能替代 HLS 解码或 Fire TV 真机测试。不调整每 6 小时正式源刷新。

## 私人源管理（本机 CSV 导入）

主页的「个人来源 → 打开私人源管理」进入一个独立的静态页面。可导入用户有权访问的 CSV 文件，使用 `type,name,url,status,note` 五列，支持 UTF-8 BOM、逗号和引号。可按名称、类型、原始状态筛选与复制单条来源地址；准确 URL 去重。原始状态只作为记录展示，不验证授权、可播放状态，也不会自动打开来源、执行脚本或请求媒体。

页面不自动登录 GitHub，不需要密码/访问令牌，不上传或持久化导入内容；内容安全策略禁止连接外部网络或播放媒体，刷新或离开页面清空本次数据。使用剪贴板复制会把该地址留在设备剪贴板。不要导入密码、令牌或带凭据的 URL。公开 GitHub Actions 不读取私人库，公开 M3U/TXT/TVBox 仍只包含已确认的正式频道。该功能是本机辅助导入，不是自动跨设备同步，不向电视提供私人网络订阅地址。要自动访问私有库及生成仅授权设备可访问的订阅，需要独立鉴权服务。

本机测试：`node --test tests/private_import.test.js`（Node 内置测试，无额外依赖；只使用虚构地址）。私人导入静态页也纳入 GitHub Pages 发布完整性验证。

## 私人自动同步服务（独立部署，尚未连接真实私人库）

`private_service.py` 是独立 Python 标准库服务；**不在 Pages 上运行、不使用公开 Actions 自动读私人仓、不修改公开订阅地址**。它用于用户已有的 NAS 或常开设备，默认仅监听 `127.0.0.1:8765`，尚未在任何真实家庭设备部署。无需购买服务或第三方 Python 依赖，但需要有地方运行 Python。无运行设备时继续使用本机 CSV 导入。不要把这一服务直接暴露到互联网；先确认设备、家庭网络与认证方案。

**私人源同步流程**：

- 支持读取指定本地 CSV 文件，或者通过 GitHub 官方 Contents REST API 只读获取指定仓库的 CSV。每次最多四个 CSV、每个 1 MiB；UTF-8 BOM/标准 CSV。默认每 21600 秒刷新；失败在最多 5 分钟后重试。不会访问 CSV 中的 URL，也不会请求影片、清单或执行 TVBox 接口脚本。
- 每次先在内存构建完整新快照，成功才替换。读取异常时保留最多 72 小时旧目录，同时立即暂停所有私人直播订阅；恢复同步后才重新提供。重启清空内存。原始 CSV 不改写、不上传、不产生新公开文件。
- 普通来源目录和实际直连直播审批完全分离。只有用户在本机审批文件中明确确认有权使用的 `direct-live` 地址、且本次 CSV 仍有完全相同 URL 的记录才进入私人 M3U、TXT、旧版 TVBox JSON；未批准的直播清单、点播接口、网页、测试样本不会被自动当作频道。线路按同频道的 priority 升序排序、精确 URL 去重；不探测流，不宣称真机播放或自动无缝切换。
- GitHub 凭据与设备访问密码分离，只存在服务端严格权限的文件中。所有私人读接口均需要 HTTP Basic（用户名 `mytv`）或 Bearer 设备密码。禁止 URL 令牌参数；不含 CORS、媒体代理、外部脚本、请求访问日志、公开缓存。HTTP 仅限 loopback；LAN 监听强制 TLS。即使有账户也必须遵守内容使用许可，不导入有凭据的源 URL。
- 公共构建对 `public/` 的所有文件做明确允许列表检查；未知文件、子目录及符号链接阻止发布，防止私人资料因误放而进入 Pages。

### 在已有 NAS/常开主机上启用（先仅本机验证）

1. 将通用代码复制到设备。创建**仓库外**的私人目录，权限仅自己可读写；从 `private-service.example.json` 和 `private-approvals.example.json` 复制本地配置并替换路径。默认审批表为空，不会发布任何私人直连。
2. 在设备私人目录中创建独立随机设备密码文件，可使用 `umask 077; python -c 'import secrets; print(secrets.token_urlsafe(32))' > device-secret`。不要将秘密文件、真实 CSV、审批文件或本机配置提交到任何仓库。配置只存秘密文件路径。
3. 初次用本地 CSV 模式。需要真正自动同步 GitHub 时，在 GitHub 自己创建仅限特定私人仓库且 Contents: Read 的 fine-grained 访问令牌；设置合理到期时间，不需要 Actions、写入仓库或任何管理权限，保存在另一个权限为 0600 的文件。不要在公开网页、聊天或设备订阅 URL 中填写令牌。用以下配置替换示例中的 source（通用占位符，不是实际仓库）：

```json
{
  "mode": "github",
  "repository": "YOUR-OWNER/YOUR-PRIVATE-REPO",
  "ref": "main",
  "files": ["catalog.csv", "candidates.csv"],
  "token_file": "/path/to/mytv-private/github-read-token"
}
```

官方 API 使用说明：https://docs.github.com/en/rest/repos/contents#get-repository-content

4. 默认本机审批文件为 `[]`。如果确认某个单独直播直连允许用于自己的播放器，才在私人审批文件中添加类似下面的记录；示例虚构地址不可播放，勿把 M3U 列表地址、点播仓或网站伪装成单频道。备用线路使用相同 name/group、不同 URL 及更大的 priority。若撤销授权，删除记录或停止服务；下一次同步生效。

```json
[
  {
    "kind": "direct-live",
    "name": "虚构示例",
    "group": "测试",
    "url": "https://example.invalid/stream.m3u8",
    "priority": 10,
    "authorization_note": "虚构示例：替换为真实的使用许可依据"
  }
]
```

5. 本机运行 `python private_service.py --config /path/to/mytv-private/config.json`。在该主机浏览器访问 `http://127.0.0.1:8765/` 并以设备密码登录；`/catalog.json`、`/live.m3u`、`/live.m3u8`、`/live.txt`、`/tvbox.json`、`/tvbox-legacy.json` 均需鉴权。不要把新的私人端口转发到公网。现有公开订阅不受影响。
6. 跨设备要配置可信 HTTPS 与家庭网络（例如已有 NAS 的本地 HTTPS 反向代理，保留配置的 Host、禁用访问日志/缓存，以及只允许家庭设备访问）。反代与服务应同机 loopback；如果直接在 LAN 网卡绑定，需要额外 `"tls":{"certfile":"/private/server.crt","keyfile":"/private/server.key"}` 与匹配的 HTTPS base_url。不能关闭证书校验；证书需要被手机/电视信任。电视播放器必须支持 Basic/Bearer 鉴权，而且新版 TVBox 的每个子清单请求也必须带身份验证；URL-only 客户端可能不支持，不能声称真机可用或为了兼容性取消认证。旧版 TVBox 内嵌直链可以避免对子清单的再次请求，但初次配置依然需要认证。需按真实设备验证。

运行 `python -m unittest discover -s tests -v` 可验证虚构 CSV、模拟 GitHub Contents 响应、鉴权、权限、实际本地 HTTP、缓存失败/恢复、路由去重、四种订阅及公开产物隔离。此测试不会连接真实私人库或媒体，也不代表真实电视可播放。

## 无 NAS 的独立私人云端原型

如果没有电脑或 NAS，可评估独立 Cloudflare Workers Free HTTPS 服务：见 [私人云端方案、权限及客户端限制](docs/PRIVATE_CLOUD.md)。代码 `private_worker.mjs` 不部署到现有公开 Pages；只使用虚构源完成本地合成测试，尚未配置真实账号、私人仓库或部署。本机 CSV 导入和 NAS 方案仍保留；现有公开订阅地址不变。

## GitHub Pages 重新部署说明（iPhone 可用 Safari）

1. 登录 GitHub，创建名为 `mytv-cloud` 的 **公共** 仓库，默认分支设为 `main`。免费 Pages + 标准公开仓库 Actions 适用。所有文件、生成清单、历史提交都会公开；请勿存放个人、付费或带凭据链接。若需要私有订阅，应使用另一套有身份验证的部署模式。
2. 将本目录内容（包括隐藏目录 `.github/workflows/update.yml`）上传到仓库根目录。可以借助已经连接且有授权的 GitHub 工具上传；Safari 手工编辑时须注意隐藏文件不要漏掉。不要仅上传 ZIP 文件。仓库无需额外依赖。
3. GitHub 仓库 **Settings → Pages → Build and deployment → Source: GitHub Actions**。
4. 在 **Actions → MyTV Cloud - refresh and publish → Run workflow** 手动触发一次。如提示 Actions 禁用、环境保护或权限要求，请在仓库中检查。工作流需要 contents:write 来提交状态、pages:write 与 id-token:write 来部署；如仓库分支保护阻止自动提交，需调整策略或让管理员采用专用部署分支。不要放宽其他无关权限。
5. 查看 Actions 中 deploy 的结果及 Settings → Pages 的正式地址。成功后可通过 Safari 打开，并选择“分享 → 添加到主屏幕”。 
6. 按软件支持格式复制 `live.m3u` / `live.txt` / `live.m3u8` 或 `tvbox.json` / `tvbox-legacy.json`。客户端兼容性以实际安装版本为准。

计划任务每6小时触发一次（UTC 时间 00:23、06:23、12:23、18:23），不是持续运行的服务器。可能因 GitHub 排队而延迟；公共仓库60天无活动时可能停用计划任务。不存在永久在线承诺。参考：
- https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- https://docs.github.com/en/actions/concepts/billing-and-usage

## 添加合法来源

编辑仓库的 `config.json`，向 `sources` 数组加入对象。ID 唯一且使用英文字母、数字、下划线或短横线。rights_note 写明官方发布/授权依据及允许范围。不确定授权不要添加。
```json
{
  "id": "my-official-source",
  "kind": "m3u",
  "url": "https://example.invalid/catalog.m3u",
  "rights": "public-authorized",
  "rights_note": "填写实际依据",
  "priority": 10,
  "probe": true,
  "allow_http": false
}
```
- 模板地址无效，需要替换为可公开订阅、允许聚合的正式地址。
- kind 为 m3u、txt、direct；direct 必须另填 name，可填写 group、tvg_id、logo。
- 对依赖运营方主动加入公开目录证明接入许可的直链，填写 `consent_catalog_url`（HTTPS 官方目录）与 `consent_catalog_name`（目录中准确频道名）；只检查此授权频道的名称和 URL 是否同时匹配，不导入其他目录条目。目录不匹配或不可用时停止发布该来源，后续验证恢复后重新收录。
- 默认仅 HTTPS，若使用明确授权的 HTTP 来源可设 allow_http 为 true（传输不加密）。
- priority 数字越低，重复 URL 时越优先保留。
- probe 为 false 代表不做网络检测（保留待检测标记）。检测不下载完整视频，也不验证 HLS 分段/DRM；不保证画质和家中实际播放。
- 只支持公开互联网来源；禁止凭据和内网地址，并对解析与重定向做检查。配置仅由可信仓库维护者编辑；不应把本工具改为接受匿名用户任意 URL 的服务。DNS 检查不等同于全面防 SSRF，部署于自有服务器时还需网络层出口限制。
- 官方网站 URL 只能放 official_resources，不等同于 M3U 或 HLS 直链。国内频道和动漫受地区、字幕及版权约束。
- epg_url 可设置合法的 HTTPS XMLTV/EPG 公开订阅地址；系统保留清单中的 tvg-id 和台标。暂不抓取/合并 EPG 数据。
- GitHub runner 出口不保证是用户家用 IPv4 网络；当前记录初始域名是否解析到公网 IPv4，同名同状态线路优先排列支持 IPv4 的候选；不强制使用 IPv4，家庭侧实测仍待完成，不应依据云端响应将源宣传为美国可播。

添加公开来源后推送默认分支，自动任务会更新；也可手动 Run workflow。每次自动任务保留状态在 data/state.json。如果来源全部空或失效超过72小时，目录可能为空；此情况会显式显示，不伪造有效频道。

## 本地运行及测试（可选，用户无需电脑）

```sh
python3 -m unittest discover -s tests -v
python3 mytv.py
python3 -m http.server 8000 --directory public
```
浏览 http://localhost:8000/。本地打开 public/index.html 也可查看页面，但不生成电视可访问的云端地址。
```sh
python3 make_demo.py
```
生成独立演示 HTML（项目父目录），不进入正式输出。

## 文件
- mytv.py：核心检测、清单生成、状态回退与渲染
- config.json、sources.example.json：正式配置与示例
- site/index.html：移动端响应式模板
- .github/workflows/update.yml：自动检查和发布
- tests/test_mytv.py、tests/test_verify_exports.py：模拟数据、故障恢复与发布完整性测试（本次共36项）
- verify_exports.py：发布前及发布后订阅一致性与公网文件核验
- data/state.json、public/：生产清单和状态，可由任务重新生成
- make_demo.py：演示数据页面生成脚本

## 独立播放兼容性测试

test.m3u / test.txt 只放开发者公开示例，供 Fire TV 和 iPhone 验证 IPTV 导入与 HLS 解码。来源 HLS.js 官方基本使用示例：https://github.com/video-dev/hls.js/blob/master/demo/basic-usage.html 。此样本不属于直播节目、不计入频道总数；云端清单响应失败时不会输出到测试文件。官方观看网页（央视、港澳台新闻、动漫等）请直接打开官方入口，不会变成 IPTV 直链。

## 后续待办
1. 本阶段新增正式直播频道目标已完成；如后续继续扩充，优先从频道运营方公开且允许接入的来源寻找美国适用的中文、港澳台、动漫与 IPv4；无直接接入许可或验证失败的候选不公开。
2. 寻找同频道真实授权备用线路；继续区分真实频道、备用线路、样本、网页入口。
3. 海信 Fire TV 真机验证及家用网络兼容性确认；手机导入已由用户确认，电视仍待验证。
4. 后续可研究 IPv4/IPv6 强制探测、节目单合并、带授权的手机配置编辑等。

当前版本使用 GitHub 静态页面展示，配置编辑通过 GitHub 的身份权限；不会把仓库令牌放入浏览器。暂不提供原生 iOS App 或媒体中继。

