# 公众号 RSS 配置说明（WeWe-RSS / RSSHub）

> 适用对象：想给看板里的「人形机器人洞察研究」这类公众号配自动更新源的人。
> 结论先给：**优先自建 WeWe-RSS，用固定文章链接兜底；RSSHub 只作补充，不要把公共实例当生产依赖。**
> 本文的 WeWe-RSS 部署信息来自其官方 README（2026-12 抓取），RSSHub 路由信息来自官方文档镜像（2026-12-12 更新）。**本文没有替你部署任何服务，也没有用真实微信账号扫码**——凡是需要微信账号的步骤，都必须你在自己的机器/服务器上完成。

---

## 0. 先看结论

| 方案 | 能否自动发现新文章 | 稳定性 | 账号风险 | 适合谁 |
|---|---|---|---|---|
| **WeWe-RSS（自建）** | 能，按公众号订阅 | 较好，但依赖微信读书接口 | **有**：微信读书账号可能被限流/封控（“今日小黑屋”），需重新登录 | 愿意用一个小号扫码、有公网服务器的人 |
| **RSSHub 自建** | 取决于路由 | 一般；微信路由多为第三方中转，易失效 | 低（不登录你的微信），但第三方中转可能限流/记录请求 | 已有 RSSHub、只想临时接一个号的人 |
| **RSSHub 公共实例** | 取决于路由 | **差**：严格反爬路由经常不可用；缓存 120 分钟 | 低 | 临时验证、一次两次抓取 |
| **固定文章链接 `links`** | 不能，只能收你手动贴的几篇 | 高（单篇直连） | 无 | 所有号的兜底；也是「人形机器人洞察研究」当前的默认方式 |

推荐组合：

1. **主通道**：自建 WeWe-RSS，给每个号填 `rss_url`（或 `feed_id` + 全局 `WEWE_RSS_BASE_URL`）。
2. **兜底**：保留 `wechat_sources.json` 里的 `links`，WeWe 挂掉时仍能收固定文章。
3. **应急**：RSSHub 自建/公共实例只用来临时验证，不写进长期依赖。

> 「人形机器人洞察研究」目前 `biz=MzkwNjQzNzk1OQ==`，页面没有暴露微信认证标识，白名单里按「文章级核验」收录，只有 `links` 固定链接，所以现在是“你贴一篇、它收一篇”，不会自动发现新文章。配好 WeWe-RSS 后才能自动更新。

---

## 1. 看板侧字段怎么填

公众号白名单文件：`wechat_sources.json`。每个账号对象支持以下与 RSS 有关的字段：

| 字段 | 填什么 | 说明 |
|---|---|---|
| `rss_url` | 完整 feed URL，例如 `https://wewe.example.com/feeds/MP_WXS_123.atom` | **最直接，推荐**。填了就不再需要全局变量 |
| `feed_id` | 只填 ID，例如 `MP_WXS_123` | 需要仓库里配置 `WEWE_RSS_BASE_URL`，代码会拼成 `{base}/feeds/{feed_id}.atom` |
| `status` | `active` | 不是 `active` 不会自动抓 |
| `certified` | `已认证` / `文章级核验` | 文章级核验必须至少配置 `links`、`rss_url`、`feed_id` 或 `albums` 之一，纯名称不泛抓 |
| `links` | 固定文章 URL 数组 | 兜底通道，建议保留 |
| `albums` | `[{"album_id": "...", "count": 15}]` | 微信公开合集通道，有合集时可用 |

示例（二选一）：

```json
{
  "id": "wechat-humanoid-insight",
  "name": "人形机器人洞察研究",
  "type": "行业",
  "certified": "文章级核验",
  "biz": "MzkwNjQzNzk1OQ==",
  "status": "active",
  "rss_url": "https://wewe.example.com/feeds/MP_WXS_123.atom",
  "feed_id": "",
  "links": ["https://mp.weixin.qq.com/s/NZN2f0F-eDt7kyfs7AqkEQ"]
}
```

或：

```json
{
  "rss_url": "",
  "feed_id": "MP_WXS_123"
}
```

> **注意格式**：看板的 `parse_feed()` 解析的是 XML，请用 `.atom` 或 `.rss`，**不要用 `.json`**。WeWe-RSS 的 JSON Feed 只适合浏览器/调试，看板的自定义 RSS 通道不会解析它。

### 1.0.1 当前已接入的 22 个单号 feed

实例：`http://47.94.111.129:8001`（we-mp-rss / weread_mp 模式，版本 1.5.3），地址格式 `http://47.94.111.129:8001/feed/<MP_WXS_ID>.rss`。

已接入：高工机器人、高工人形机器人、机器之心、量子位、新智元、智东西、甲子光年、优必选科技、Unitree宇树、擎朗智能、埃斯顿、机器人大讲堂、机器人在线、机器人前瞻、中国机器人网、工业机器人洞察、具身智能之心、深蓝具身智能、视觉语言导航、雷克智能、人形机器人洞察研究、汽车琰究。

完整 ID 与 `rss_url` 以 [wechat_sources.json](../wechat_sources.json) 为准。说明：
- 单号 feed 当前各只返回 1 篇最新文章，`feed/all.rss` 返回 22 篇（无 ETag/Cache-Control，`?limit=`、`?page=` 不改变条数）。
- 抓取端会先过相关性闸门：手机定价/数码评测、纯汽车消费新闻、航天航空、招聘/迁移/抽奖等非新闻内容会被挡掉；纯 AI 模型稿若摘要无机器人主体也会被挡。
- 「汽车琰究」为券商号，按既有规则保留 `type: 券商`，只允许该号，且同样要过相关性闸门。

### 1.1 全局 `WEWE_RSS_BASE_URL`

如果不想给每个号写完整 URL，可以只写 `feed_id`，然后在 GitHub 仓库配置：

- **Settings → Secrets and variables → Actions → Variables** 新建 `WEWE_RSS_BASE_URL`，值为你的 WeWe-RSS 公网地址，例如 `https://wewe.example.com`；
- 或者放成 Secret（同名），workflow 里两者都兼容。

四个工作流已经接好这个变量（`daily.yml`、`fetch.yml`、`morning.yml`、`weekly.yml`）：

```yaml
env:
  WEWE_RSS_BASE_URL: ${{ vars.WEWE_RSS_BASE_URL || secrets.WEWE_RSS_BASE_URL }}
```

本地运行时直接导出即可：

```bash
export WEWE_RSS_BASE_URL="https://wewe.example.com"
python3 fetch_news.py --no-translate --max 60
```

### 1.2 还有一种：页面「➕ 添加信源」

页面右上角「➕ 添加信源」走的是**通用 RSS 通道**，不是公众号白名单：

- `detectType()` 发现 URL 含 `rss` / `feed` / `.xml` / `atom` → 标记为 `rss`；
- 校验通过后写入浏览器 `localStorage`，点「☁️ 同步到仓库」写入根目录 `custom_sources.json`；
- `fetch_news.py` 的 `load_custom_sources()` 把它变成 `custom-rss-*` 通道，和内置源一起抓；
- 条目来源会显示为「自定义 · 你的名字」，板块按弹窗里选的 `board` 走。

所以：**公众号白名单用 `wechat_sources.json`；临时接一个外部 RSS 用页面「添加信源」即可。** 两条链路都能吃 Atom/RSS。

---

## 2. WeWe-RSS 部署（官方 README 口径）

仓库：<https://github.com/cooderl/wewe-rss>

### 2.1 它是什么

- 基于**微信读书**的公众号订阅工具，能拿公众号历史文章、后台定时更新、输出 `.atom` / `.rss` / `.json`；
- 支持 `/feeds/all.atom` 聚合源、`/feeds/:feed` 单号源、标题过滤（`title_include` / `title_exclude`）、`?limit=`、`?update=true` 手动更新；
- 不是微信官方产品，接口随时可能变。

### 2.2 Docker Compose 部署（推荐）

官方 compose 文件：<https://github.com/cooderl/wewe-rss/blob/main/docker-compose.yml>

```bash
# 1) 下载官方 compose
wget https://raw.githubusercontent.com/cooderl/wewe-rss/main/docker-compose.yml

# 2) 按需改密码 / 端口 / 环境变量后启动
docker compose up -d

# 3) 打开管理界面
# http://<服务器IP>:4000
```

官方 compose 包含两个服务：

- `db`：MySQL 8.3，数据卷 `db_data`；
- `app`：`cooderl/wewe-rss:latest`，映射 `4000:4000`。

最小可用的 Docker 命令（官方 README 的 MySQL 版，二选一）：

```bash
docker network create wewe-rss

docker run -d \
  --name db \
  -e MYSQL_ROOT_PASSWORD=123456 \
  -e TZ='Asia/Shanghai' \
  -e MYSQL_DATABASE='wewe-rss' \
  -v db_data:/var/lib/mysql \
  --network wewe-rss \
  mysql:8.3.0 --mysql-native-password=ON

docker run -d \
  --name wewe-rss \
  -p 4000:4000 \
  -e DATABASE_URL='mysql://root:123456@db:3306/wewe-rss?schema=public&connect_timeout=30&pool_timeout=30&socket_timeout=30' \
  -e AUTH_CODE=123567 \
  --network wewe-rss \
  cooderl/wewe-rss:latest
```

SQLite 版（官方标注“不推荐”，适合单机试用）：

```bash
docker run -d \
  --name wewe-rss \
  -p 4000:4000 \
  -e DATABASE_TYPE=sqlite \
  -e AUTH_CODE=123567 \
  -v $(pwd)/data:/app/data \
  cooderl/wewe-rss-sqlite:latest
```

### 2.3 环境变量（官方表格）

| 变量 | 说明 | 默认值 |
|---|---|---|
| `DATABASE_URL` | **必填**，数据库地址 | - |
| `DATABASE_TYPE` | 用 SQLite 时填 `sqlite` | - |
| `AUTH_CODE` | 管理接口授权码；空或不设则不启用（**`/feeds` 路径不需要**） | - |
| `SERVER_ORIGIN_URL` | 服务端对外地址，用于生成完整 RSS 路径 | - |
| `MAX_REQUEST_PER_MINUTE` | 每分钟最大请求数 | `60` |
| `FEED_MODE` | 设为 `fulltext` 输出全文（更慢、更占内存） | - |
| `CRON_EXPRESSION` | 定时更新 cron | `35 5,17 * * *` |
| `UPDATE_DELAY_TIME` | 连续更新延迟，降低被关小黑屋概率 | `60s` |
| `ENABLE_CLEAN_HTML` | 是否清理正文 HTML | `false` |
| `PLATFORM_URL` | 基础服务 URL | `https://weread.111965.xyz` |

要点：

- **`SERVER_ORIGIN_URL` 建议设置**为公网 HTTPS 地址，否则生成的 feed 链接可能不是你想要的域名；
- 看板只读 `/feeds/...`，**不需要 `AUTH_CODE`**；但管理界面/接口需要，别把管理端口裸奔在公网；
- 反过来，`/feeds` 默认是公开可读的。若不想被陌生人订阅，用反向代理做访问控制（但 GitHub Actions 也必须能访问，别把 Actions 也挡了）。

### 2.4 扫码登录与订阅（必须你本人操作）

1. 打开 `http://<服务器IP>:4000`；
2. 进入**账号管理 → 添加账号**，用微信扫码登录**微信读书**；
3. **不要勾选“24 小时后自动退出”**（官方 README 明确提醒）；
4. 进入**公众号源 → 添加**，按界面提示提交公众号分享链接；
5. 添加成功后，源列表会给出 feed 地址，形如：
   - 单号：`{SERVER_ORIGIN_URL}/feeds/MP_WXS_123.atom`
   - 全部：`{SERVER_ORIGIN_URL}/feeds/all.atom`
   - 也支持 `.rss`；`.json` 看板不解析
6. 官方提醒：**添加频率过高容易被封控，等 24 小时解封**。账号状态会显示「今日小黑屋 / 禁用 / 失效」，失效需要重新扫码。

> 这一步没有任何办法替你做：需要微信账号、扫码、以及一台能持续运行的机器。

### 2.5 公网与鉴权

- GitHub Actions 在国外机房，**必须能从公网访问你的 WeWe-RSS**；只开内网/本机 `localhost` 不行。
- 建议：域名 + HTTPS 反向代理（官方提供 Nginx 示例 `assets/nginx.example.conf`），只暴露 443；4000 端口不要直接对公网开放。
- `AUTH_CODE` 保护的是管理接口；`/feeds` 不需要它，所以 feed URL 本身就是“凭据”，不要发到公开群/仓库里。
- 如果你的服务器有防火墙/WAF，确认允许 GitHub Actions 的出口 IP（或直接对公网开放 `/feeds` 路径），否则工作流会超时。

### 2.6 部署后自检

```bash
# 聚合源：应返回 Atom XML
curl -sS "https://wewe.example.com/feeds/all.atom" | head -40

# 单号源：MP_WXS_123 换成你的 feed id
curl -sS "https://wewe.example.com/feeds/MP_WXS_123.atom" | head -40
```

看到 `<entry><title>…</title><link href="https://mp.weixin.qq.com/s/…"/>` 就说明 feed 正常。

---

## 3. RSSHub 的微信公众号路由（现状）

官方文档路由页：<https://docs.rsshub.app/routes/wechat>（本机网络无法直连，使用镜像 <https://rsshub-docs-mirror.github.io/routes/wechat> 核对，页面标注 2026-12-12 更新）。

**RSSHub 目前仍保留 `/wechat/*` 路由**，但都是“间接抓取”，官方在页面顶部写明：

> 公众号直接抓取困难，故目前提供几种间接抓取方案，请自行选择

| 路由 | 作用 | 关键参数 | 反爬标记 |
|---|---|---|---|
| `/wechat/wechat2rss/:id` | 公众号（Wechat2RSS 来源） | `id` 是 <https://wechat2rss.xlab.app/posts/list/> 里的**订阅 id**，不是公众号原始 id | 无 |
| `/wechat/mp/msgalbum/:biz/:aid` | 公众号文章话题 Tag | `biz` 来自文章链接 `__biz`；`aid` 来自 `album_id` | 严格反爬 |
| `/wechat/mp/homepage/:biz/:hid/:cid?` | 公众号栏目（非推送 & 历史消息） | 仅适用于分享链接带 `homepage` 的号；`hid` 来自 `mp/homepage?...&hid=` | 严格反爬 |
| `/wechat/sogou/:id` | 公众号（搜狗来源） | `id` 是 weixin.sogou.com 搜索结果的公众号 id | 严格反爬 |
| `/wechat/ce/:id` | 公众号（CareerEngine 来源） | `id` 来自 search.careerengine.us | 严格反爬 |
| `/wechat/ershicimi/:id` | 公众号（二十次幂来源） | 公众号页 URL 里的 id | 严格反爬 |
| `/wechat/data258/:id?` | 公众号（微阅读来源） | 公众号 id 或分类 id | 严格反爬 |
| `/wechat/uread/:userid` | 公众号（优读来源） | 公众号微信号；官方注明“并不是所有都支持，随缘” | 无 |
| `/wechat/tgchannel/:id/:mpName?/:searchQueryType?` | Telegram 频道转公众号 | 需先用 efb 绑定频道 | 无 |
| `/wechat/announce` | 公众平台系统公告 | 无 | 无 |

对「人形机器人洞察研究」：

- 公开文章链接里能拿到 `biz=MzkwNjQzNzk1OQ==`，但 `mp/homepage` 还需要 `hid`（该号分享链接没有 `homepage` 参数），`mp/msgalbum` 还需要 `album_id`（没有公开合集），所以这两个路由**当前构造不出来**；
- `sogou` / `wechat2rss` / `ce` / `ershicimi` 都需要你先去对应站点查到 id，且其中多数被标为严格反爬；
- 结论：**这个号最现实的自动方案是 WeWe-RSS**，RSSHub 路由只能算备选。

### 3.1 公共实例能不能用

- 官方 FAQ：`rsshub.app` 是 demo 实例，跑 master 最新构建，**缓存 120 分钟，免费使用**；但带 🚨 Strict Anti-crawling 标记的路由，目标站点会按 IP 限流，**公共实例会时好时坏**，官方明确建议自建。
- 微信相关路由里，`mp/msgalbum`、`mp/homepage`、`sogou`、`ce`、`ershicimi`、`data258` 都带严格反爬标记；`data258` 还有“每天约 15 次阅读额度”的限制，官方要求自建 + 正确配置 Redis 缓存。
- 本机环境（2026-12-12）**无法直连 `rsshub.app` 和 `docs.rsshub.app`（连接被关闭）**，所以本文没有对公共实例做端到端实测；这不代表它一定挂了，但**不建议把它当生产依赖**。

### 3.2 自建 RSSHub（简述）

官方部署文档：<https://docs.rsshub.app/deploy/>（镜像 <https://rsshub-docs-mirror.github.io/deploy/>）

```bash
wget https://raw.githubusercontent.com/DIYgod/RSSHub/master/docker-compose.yml
# 按需修改 docker-compose.yml（端口默认 1200、Redis、缓存等）
docker compose up -d
# 打开 http://<服务器IP>:1200
```

自建后把路由拼成完整 URL，例如：

```
https://rss.example.com/wechat/wechat2rss/<订阅id>
https://rss.example.com/wechat/mp/msgalbum/MzkwNjQzNzk1OQ==/<album_id>
```

把该 URL 填进 `wechat_sources.json` 的 `rss_url` 即可。

### 3.3 常见失效原因

1. **目标站反爬**：搜狗/CareerEngine/二十次幂/微阅读按 IP 限流，公共实例出口 IP 被拉黑很常见；
2. **第三方中转站停服/改版**：Wechat2RSS、优读、CareerEngine 都是个人/小团队服务，随时可能挂；
3. **路由参数不对**：`biz` 要带 `==` 并 URL 编码；`hid`/`album_id`/`sogou id` 不是公众号原始 id；
4. **公众号没有对应模板**：`mp/homepage` 只适用于有首页模板的号；`mp/msgalbum` 只适用于有话题 Tag 的号；
5. **文章链接过期/被删**：微信文章本身 404 或需要验证；
6. **RSSHub 版本旧**：路由改版后旧镜像会失效，需更新镜像。

---

## 4. 稳定性、合规与账号风险

### 4.1 稳定性

- **WeWe-RSS**：v2.x 换过接口，官方称“更稳定”；但本质仍依赖微信读书非公开接口，接口变更/风控会直接影响；需要自己维护服务器、数据库和扫码状态。
- **RSSHub**：路由多、社区维护；微信路由是“间接抓取”，第三方源挂了就挂；公共实例还有缓存和 IP 限流。
- **固定链接**：最稳，但只能收你手动贴的文章。

### 4.2 账号风险（重要）

- WeWe-RSS 需要**用微信扫码登录微信读书**。它走的是非官方接口，**可能导致微信读书账号被限流、封控（官方称“今日小黑屋”）、要求重新登录，极端情况下账号受限**。
- 官方 README 明确写：**添加频率过高容易被封控，等 24 小时解封**；账号状态会出现「今日小黑屋 / 禁用 / 失效」。
- **不要用你的主微信/主微信读书账号**；用一个专门的小号，且不要勾选“24 小时后自动退出”（否则会频繁失效）。
- 项目 README 的「风险声明」写明：部分请求会通过 `weread.111965.xyz` 转发，项目称不保存数据；但请求经过第三方转发这件事本身，你需要自己评估。
- RSSHub 不需要登录你的微信，账号风险低；但第三方中转（搜狗/CareerEngine/Wechat2RSS/二十次幂/优读）会看到你的请求，且可能记录/限流。
- 合规：只做内部研究参考，**保留原文链接、不要全文再发布**；遵守微信/微信读书服务条款和著作权要求。看板展示的是标题、短摘要和原文链接，不复制全文。

### 4.3 一句话建议

> 想稳定自动更新：**自建 WeWe-RSS + 小号扫码 + 保留 `links` 兜底**。
> 不想碰微信账号：**保持固定链接人工补收**，或用 RSSHub 的 `wechat2rss`/`sogou` 路由临时顶一下，但要接受随时失效。

---

## 5. 填完怎么验证

### 5.1 先验 feed 本身

```bash
curl -sS "https://wewe.example.com/feeds/MP_WXS_123.atom" | head -40
```

应看到 `<feed>`、`<entry>`、`<title>`、`<link href="https://mp.weixin.qq.com/s/...">`、`<published>`。

### 5.2 再验看板抓取

```bash
export WEWE_RSS_BASE_URL="https://wewe.example.com"   # 用 feed_id 时才需要
python3 fetch_news.py --no-translate --max 60
```

然后查 `data.json` 的 `source_report`：

```bash
python3 - <<'PY'
import json
d = json.load(open("data.json", encoding="utf-8"))
for x in d.get("source_report", []):
    if "人形机器人洞察研究" in x.get("name", ""):
        print(x)
PY
```

期望：`status: "ok"`、`raw > 0`、`count > 0`（`raw` 是 feed 条目数，`count` 是通过 30 天窗口 + 机器人相关性过滤后的条数）。

### 5.3 最后看页面

- 本地 `python3 -m http.server 8000` 打开 `index.html`；
- 或等 Actions 跑完/点「⚡ 手动更新」，页面出现「公众号·人形机器人洞察研究」的条目，标题、时间、原文链接可点。

### 5.4 失败排查表

| 现象 | 可能原因 | 怎么查 |
|---|---|---|
| `curl` 404 | feed id 错 / 公众号被删 / base 路径多了一层 | 在 WeWe 后台复制完整 feed URL，不要手拼 |
| `curl` 401/403 | 反向代理/WAF 拦截；`AUTH_CODE` 配错（管理接口） | 先直连 `:4000` 试；确认 `/feeds` 不需要 auth；检查 Nginx |
| feed 能打开但 `raw=0` | 公众号没更新 / 微信读书账号失效 | 看 WeWe 账号状态，重新扫码 |
| `raw>0` 但 `count=0` | 近 30 天无机器人相关文章，或被相关性过滤 | 看 feed 里最近文章标题；看板只收机器人相关内容 |
| Actions 失败、本机成功 | 服务器没有公网 / 防火墙挡了 GitHub / HTTPS 证书问题 | 在 Actions 日志看 `fetch` 报错；用公网 URL 在本机再试 |
| base-only 模式匹配不到 | 微信读书里的公众号名与 `wechat_sources.json` 的 `name` 不完全一致 | 用单号 `rss_url`，或把 `name` 改成一致 |
| 填了 `.json` 没内容 | 看板只解析 XML | 改用 `.atom` 或 `.rss` |
| `source_report` 显示搜狗反爬 | 云端 IP 触发验证码 | 配好 WeWe 后会优先走 RSS，不再依赖搜狗 |

---

## 6. 看板代码里对应的位置

| 位置 | 作用 |
|---|---|
| `wechat_sources.json` | 公众号白名单与 `rss_url` / `feed_id` / `links` / `albums` |
| `fetch_news.py` → `fetch_wechat()` | 依次尝试 RSS → 微信合集 → 搜狗 → 固定链接 |
| `fetch_news.py` → `_load_wewe_all_feeds()` | 配置 `WEWE_RSS_BASE_URL` 时拉 `/feeds/all.json`，按公众号名匹配 |
| `fetch_news.py` → `load_custom_sources()` | 读取页面「添加信源」写入的 `custom_sources.json` |
| `fetch_news.py` → `parse_feed()` | 解析 RSS/Atom（**不支持 JSON Feed**） |
| `.github/workflows/*.yml` | 已注入 `WEWE_RSS_BASE_URL`（Variables 或 Secrets） |
| `index.html` → `validateSource()` / `syncSources()` | 页面添加 RSS、导出/同步 `custom_sources.json` |

### 6.1 页面 RSS 链路的实测结果（2026-12-12）

用真实公开 RSS 走 `custom_sources.json` 同一链路（`load_custom_sources()` → `fetch_sources()` → `parse_feed()`）：

- **RSS**：`https://spectrum.ieee.org/feeds/topic/robotics.rss` → 抓到 **30 条**，标题/时间/链接完整，例如：
  - `Tue, 08 Dec 2026 13:00:01 +0000` | `Russia Wants to Protect Its Data Centers From Drone Attacks` | `https://spectrum.ieee.org/russian-data-centers-drone-attacks`
- **Atom**：`https://github.blog/feed/atom/` → 抓到 **10 条**，标题/时间/链接完整。

说明：页面「添加信源」→ `custom_sources.json` → 后台抓取这条链路是通的，Atom/RSS 都能吃；**公众号单号 feed 建议直接填 `wechat_sources.json` 的 `rss_url`**，这样会走 `_keep_wx_item()` 的公众号过滤与来源署名，而不是显示成「自定义 · xxx」。

---

## 7. 参考来源

- WeWe-RSS 仓库与 README：<https://github.com/cooderl/wewe-rss>
- WeWe-RSS docker-compose：<https://github.com/cooderl/wewe-rss/blob/main/docker-compose.yml>
- RSSHub 微信路由文档（镜像）：<https://rsshub-docs-mirror.github.io/routes/wechat>
- RSSHub 部署文档（镜像）：<https://rsshub-docs-mirror.github.io/deploy/>
- RSSHub FAQ（公共实例说明）：<https://rsshub-docs-mirror.github.io/guide/faqs>
