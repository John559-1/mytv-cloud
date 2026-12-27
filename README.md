# MyTV Cloud v0.1.0

面向 iPhone + Fire TV 的云端 IPTV 目录管理工具。**不提供直播视频、不转发视频、不绕过地区或付费限制。**

## 当前状态

- 可运行的 Python 3.12 标准库程序，不需要 pip 第三方依赖；
- 读取公开授权 M3U / TXT / 单频道 URL；保留频道名、EPG ID、台标；
- 按准确 URL 去重：保留同频道的不同有效线路；
- 通过清单响应检测、分阶段淘汰连续失败条目；403/401/451/429 单独标为可能受限；
- 上游临时失败时，最多保留72小时最后一次成功读取的来源清单；修改来源时不保留旧版；
- 每批最多350条、8个线程，按上次检查时间轮换；
- 输出 M3U、M3U8、TXT、仅清单响应正常 M3U、状态 JSON，及移动端查看页；
- 已包含 GitHub Actions 每6小时计划任务与静态部署配置；尚未部署、未连接 GitHub；
- 公开观看入口与订阅清单分离，官网入口不会伪装成 IPTV 直链。

生产 `config.json` 初始仅收录 RetroStrange TV：频道运营方在 https://live.retrostrange.com/ 提供 HLS 地址及明确嵌入许可。其他第三方列表的授权和播放适用性尚未确认，不直接公开。DTV-8 虽提供 M3U8，但官方限制圭亚那及个人观看，已排除。演示频道均为 example.invalid 虚构地址，不能用来观看。测试通过并不意味真实频道可播放。

## GitHub Pages 部署（iPhone 可用 Safari）

1. 登录 GitHub，创建名为 `mytv-cloud` 的 **公共** 仓库，默认分支设为 `main`。免费 Pages + 标准公开仓库 Actions 适用。所有文件、生成清单、历史提交都会公开；请勿存放个人、付费或带凭据链接。若需要私有订阅，应使用另一套有身份验证的部署模式。
2. 将本目录内容（包括隐藏目录 `.github/workflows/update.yml`）上传到仓库根目录。可以借助已经连接且有授权的 GitHub 工具上传；Safari 手工编辑时须注意隐藏文件不要漏掉。不要仅上传 ZIP 文件。仓库无需额外依赖。
3. GitHub 仓库 **Settings → Pages → Build and deployment → Source: GitHub Actions**。
4. 在 **Actions → MyTV Cloud - refresh and publish → Run workflow** 手动触发一次。如提示 Actions 禁用、环境保护或权限要求，请在仓库中检查。工作流需要 contents:write 来提交状态、pages:write 与 id-token:write 来部署；如仓库分支保护阻止自动提交，需调整策略或让管理员采用专用部署分支。不要放宽其他无关权限。
5. 查看 Actions 中 deploy 的结果及 Settings → Pages 的正式地址。成功后可通过 Safari 打开，并选择“分享 → 添加到主屏幕”。 
6. 按软件支持格式复制 `live.m3u` / `live.txt` / `live.m3u8` 到白壳。若白壳要求 TVBox JSON 配置，则这不是同一格式；须先确认客户端后再做适配。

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
- tests/test_mytv.py：独立的19项模拟数据单元测试
- data/state.json、public/：当前空生产清单和状态，可由任务重新生成
- make_demo.py：演示数据页面生成脚本

## 独立播放兼容性测试

test.m3u / test.txt 只放开发者公开示例，供 Fire TV 和 iPhone 验证 IPTV 导入与 HLS 解码。来源 HLS.js 官方基本使用示例：https://github.com/video-dev/hls.js/blob/master/demo/basic-usage.html 。此样本不属于直播节目、不计入频道总数；云端清单响应失败时不会输出到测试文件。官方观看网页（央视、港澳台新闻、动漫等）请直接打开官方入口，不会变成 IPTV 直链。

## 后续待办
1. GitHub 授权、创建公开仓库、部署及真实 URL 验证；
2. 审核你原来的直播源并逐个确认使用授权、美国网络及实际播放兼容性；
3. 确认海信 Fire TV 上的白壳 App 名称、版本及订阅格式；
4. TVBox JSON 单仓/多仓经安全审查后的适配；
5. 进一步的 IPv4/IPv6 强制探测、家庭侧实测、节目单合并、带授权的手机配置编辑等。

当前版本使用 GitHub 静态页面展示，配置编辑通过 GitHub 的身份权限；不会把仓库令牌放入浏览器。暂不提供原生 iOS App 或媒体中继。
