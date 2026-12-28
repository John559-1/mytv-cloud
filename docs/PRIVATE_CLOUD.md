# MyTV 独立私人云端（无需 NAS 或电脑，待实际部署）

这是 **可审查的 Cloudflare Workers 原型**，不是已经上线的私人服务。
仍保留现有 GitHub Pages、旧订阅 URL、本机 CSV 导入、Python NAS 方案，
以及公开源每 6 小时刷新。私人 Worker 与公开站点完全分离，公开 Pages
不加载 Worker 或其中的数据。不要将真实配置、文件路径、源地址或凭据提交到本仓库。

## 适用范围

- Cloudflare Workers Free 支持默认 HTTPS `workers.dev` 子域名，无需购买域名；
  当前官方免费限制为每日 100,000 请求，每次 10 ms CPU、50 个子请求、
  每个变量 5 KB（以实际账户官方显示为准）。不要开启 Paid、购买域名、添加付费产品。
- 这是轻量、无状态、请求时读取 GitHub 的目录服务，而非媒体代理或自动抓台。
  每个认证成功的请求最多读取两个明确指定的 CSV 文件；不修改 GitHub 原始目录。
  原型限制单文件 96 KiB、合计 128 KiB、合计 600 个有效记录、单字段 4096 字符。
  配置和批准列表各最多 5 KB；大目录可能超过免费 CPU/存储限制。真实云端 CPU 和
  私人目录大小尚未验证，不能承诺免费额度始终足够；不自动升级。
  部署前先用少量虚构行验证实际 Free CPU，之后再逐步增加明确授权的目录规模。
  600 行、约 124 KiB 两文件的本地 Node 合成压力测试显示，优化 Base64 解码可降低
  CPU 开销，但完整目录 JSON 等接口仍可能超过 10 ms；Node 数据不是 Cloudflare 计费测量。
- GitHub 有自己的 API 速率限制；每个请求都会重新读取，失败时返回统一 503，
  不保留旧地址或自动转发。云服务可能发生停机、额度耗尽或拒绝服务；
  不适合频繁轮询，也不是永久在线承诺。
- 私人媒体实际从播放器直接访问已授权站点；服务只生成私人目录和清单，
  不探测或下载节目、不提取播放地址、不绕过限制。目录状态不等同于授权或可用性。
  同一频道按明确指定的 priority（小者优先）输出备用 URL；由客户端选择/切换，
  不在 Worker 中自动探测或重放私人直播。
- Cloudflare 会处理你的私人目录和 GitHub token（服务端），因此必须由本人同意
  使用此提供商，并信任其数据处理方式。不应将含其他人的机密、个人数据或无权使用
  的链接上传。没有确认账号、部署、令牌或权限时不执行下面的生产步骤。

## 安全部署检查表（在 iPhone Safari 可尝试，不需要安装脚本）

以下需要本人的 Cloudflare 账号和 GitHub 私人仓库权限；目前没有替用户创建账号、
设置任何 secret、切换权限或运行生产服务。先确认免费方案和授权，
使用全虚构 CSV 测试，之后才更换为本人明确允许使用的私人资料。

1. 登录 Cloudflare Dashboard → Workers & Pages → Create application → Worker，
   选择 **Free**（若要求付费则停止），创建独立 Worker；复制其正式 HTTPS
   `workers.dev` 地址。保留现有 MyTV 网站和仓库可见性，不把它改成同一个部署。
2. 在部署前关闭 Worker 可观测性：Settings → Observability，关闭 Workers Logs、
   invocation logs、traces、任何 Logpush/日志转发，禁止将请求/响应、变量或 CSV
   记录到日志。关闭非必要 preview URLs；代码也会拒绝所有与指定 origin 不一致的
   请求。不要添加缓存规则、公开 CORS 或分析脚本。此代码本身不写日志；提供商
   仍可能保留必要的基础设施/安全元数据，不能保证对提供商匿名。
3. GitHub Settings → Developer settings → Personal access tokens → Fine-grained tokens：
   仅授权 **指定的私人源仓库**，Contents: Read-only、Metadata: Read-only（默认），
   设合理到期时间；不给其他仓库、写入或管理权限。若你的组织需要审批，先等待批准。
   细粒度 token 的 Contents 只读权限仍是仓库级而非单文件级：应优先使用仅包含本人愿意
   让此服务读取的独立私人源仓库。不应使用带有其他敏感资料的仓库。
   直接在 Cloudflare Worker 的 Settings → Variables and Secrets 中输入为 **Secret**，
   不在公开网页、URL、代码、测试、截图或聊天中输入 token。
4. 创建四个 **Secret**（不是明文变量）。以下都是不可用的格式示例：
   - `GITHUB_TOKEN`：刚才的只读细粒度 token。
   - `DEVICE_PASSWORD`：密码管理器随机生成独立的至少 32 字符密码，
     字符范围 A-Z/a-z/0-9 和 `_.~-`；禁止与 GitHub token 相同。
   - `PRIVATE_CONFIG_JSON`：真实值仅填在私密 Secret 中，示例：

     ```json
     {"base_url":"https://household.example.invalid","repository":"synthetic-owner/synthetic-repo","ref":"main","files":["directory.csv"]}
     ```

     base_url 必须为真实 Worker 的 HTTPS origin（无末尾斜线或路径），
     files 是相对仓库根目录的 ASCII CSV 文件路径（1–2 个，不接受遍历路径）。
     CSV UTF-8，列为 `type,name,url,status,note`（顺序可变）。请本人确认指定路径为
     普通 CSV（非符号链接或子模块），GitHub Contents API 可能透明解析符号链接，
     该 API 不能代替仓库级权限隔离。
   - `APPROVED_LIVE_JSON`：先设 `[]`。目录只读取、展示文本，并不会自动将
     原始 URL 变成直播。仅当本人确认真实直播直链授权后才加入对应条目；
     URL 必须与当次目录中的记录完全匹配，标记明确优先级及授权依据。
     使用 `private-approvals.example.json` 的空列表起步。单条结构示例：

     ```json
     [{"kind":"direct-live","name":"虚构频道","group":"测试","url":"https://example.invalid/stream.m3u8","priority":10,"authorization_note":"虚构授权示例"}]
     ```

     此示例不是直播源；禁止把网页入口、聚合候选、影视配置接口等当作正式频道。
5. Dashboard 的 Worker 代码编辑器：复制本仓库 `private_worker.mjs` 全部内容，
   使用 ES module Worker，部署到刚才的独立 Worker；不要开启额外产品。
   如使用 Dashboard 不便，保留现有 Pages 本机导入方案，不必购买设备。
6. 先用未登录窗口访问正式 HTTPS 地址，应要求 Basic 登录（用户名 `mytv`，
   密码为 DEVICE_PASSWORD）；错误密码返回 401，不读取 GitHub。
   使用正确密码后应显示当前私人目录。未填批准列表时 M3U 为空。
   登录后打开 `/status.json` 可确认本次同步是否成功、文件数、字节数、目录条数、
   跨文件重复数和已批准的频道/线路数；它不返回真实地址、仓库名、文件名或凭据。
   `ready` 仅表示本次目录读取和批准清单处理成功，不是直播可播放证明。
   仅用虚构数据执行下面的客户端确认；退出时关闭私人浏览窗口（不同浏览器
   Basic Auth 缓存行为不同），共享设备不要保存密码。需要撤销时旋转设备密码；
   GitHub token 在 GitHub 侧撤销后，服务失败即关闭输出，不使用旧快照。
   没有运行过真实 Cloudflare 部署，因此以上界面、登录、可用性和额度均需确认。

## 手机和 TVBox 可以怎么用？

| 入口 | 格式 | 限制 |
|---|---|---|
| `/` | 认证后网页目录 | HTTPS + Basic；地址仅作为文本，不自动加载媒体 |
| `/status.json` | 认证后同步诊断 | 仅计数和固定状态；无目录内容、凭据或缓存 |
| `/catalog.json` | 私人目录 JSON | 完整目录，不能分享 |
| `/live.m3u`、`/live.m3u8`、`/live.txt` | 私人订阅 | 每次请求都需设备鉴权 |
| `/tvbox.json` | 新版 TVBox | 初次 JSON 和内含 TXT/M3U 请求都需鉴权 |
| `/tvbox-legacy.json` | 旧版 TVBox | 内嵌已批准直链，读取 JSON 仍需鉴权 |
| `/download/live.m3u`、`/download/live.txt`、`/download/tvbox-legacy.json` | 认证后本地文件下载 | 仅适合支持从本地文件导入的客户端，不会自动更新 |

认证支持 Basic 用户名 `mytv` 或 Bearer（设备密码）。不得用 `?token=`
或把凭据嵌入订阅 URL；不允许匿名调用，也不为了兼容性关闭 HTTPS 校验。
iPhone Safari 可以尝试下载然后在支持本地文件的 IPTV 客户端导入；TVBox
版本之间有差异，仅支持裸 URL 的客户端可能无法使用私人订阅。下载文件
含已批准私人线路，应仅存自己的设备，避免云端分享/备份到不受信任服务。
旧公开订阅保持独立，现有地址不替换。未做 Fire TV 实机登录或播放验证。

### 私人云端首次同步排查

仅在已经登录的私人页面打开「同步状态」，不要把私人 URL、密码或 token 发给他人。

| 状态 | 应检查 |
|---|---|
| HTTP 401 | 设备密码和用户名 `mytv`；与 GitHub token 无关 |
| HTTP 503（普通文本） | Worker 基本配置、HTTPS origin、两种独立秘密变量；未通过配置/认证时不显示内部细节 |
| `approval_config` | `APPROVED_LIVE_JSON` 必须是合法 JSON，起步为 `[]` |
| `github_read` | GitHub 令牌未到期且有指定仓库只读权限；CSV 路径、分支、文件尺寸及 GitHub 请求状态 |
| `csv_validation` | CSV 编码、列名、引号、行数和合计容量限制 |
| `approval_validation` | 批准条目结构、名称、优先级及授权依据 |
| `ready`，已批准线路为 0 | 目录已读取，尚无匹配且明确批准的直连地址；不代表目录为空或媒体失效 |

诊断请求和普通订阅均实时读取源仓；故障不沿用旧数据。诊断只返回上述固定
阶段码，不会显示 GitHub 响应正文、文件路径或错误堆栈，也不会连接任何媒体 URL。

## 本地合成测试

```sh
node --test tests/private_worker.test.mjs
python -m unittest discover -s tests -v
```

Node 20+，无第三方依赖。模拟 GitHub API 内容、未认证访问、无重定向/无缓存、
错误和撤销后的失效关闭/恢复、重复线路 priority 顺序、网页转义、旧/新 TVBox
和 M3U/TXT 内容以及本地下载。测试不读取真正的私人仓库、访问媒体或部署 Worker；
也不模拟 Cloudflare 的真实 CPU 计费、DNS、TLS 或具体设备的播放器。

另有独立 read-only 浏览器工作流：`python3 tests/private_worker_browser_smoke.py`，
使用预装 Node、Chrome/ChromeDriver 和 Python 标准库。它仅将虚构 GitHub 响应通过
loopback HTTP 测试适配器送入真实 Worker `handle()`，不访问外网、真实仓库、媒体或
Cloudflare。检查所有私有接口未鉴权时不泄漏、已鉴权网页（测试注入 Basic 请求头）、
原始目录与已批准线路分离、手机/大屏布局、浏览器实际点击下载 M3U/TXT/旧 TVBox、
字节一致性及上游故障关闭/恢复。临时下载文件与浏览器 profile 在结束时删除。
不测试浏览器原生密码对话框、真实 HTTPS、iPhone Safari、Fire TV、播放器导入或播放。

### 官方资料（2026-12-27 查阅）

- Workers Free 额度和价格：https://developers.cloudflare.com/workers/platform/pricing/
- Workers 限制：https://developers.cloudflare.com/workers/platform/limits/
- workers.dev 子域名：https://developers.cloudflare.com/workers/configuration/routing/workers-dev/
- Secrets：https://developers.cloudflare.com/workers/configuration/secrets/
- Dashboard 开发：https://developers.cloudflare.com/workers/get-started/dashboard/
- Workers Logs：https://developers.cloudflare.com/workers/observability/logs/workers-logs/
- Fetch API：https://developers.cloudflare.com/workers/runtime-apis/fetch/
- GitHub REST API 鉴权：https://docs.github.com/en/rest/authentication/authenticating-to-the-rest-api
- GitHub REST API 限制：https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
