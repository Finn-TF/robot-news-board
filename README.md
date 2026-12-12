# 机器人产业机构周报 / 科技画报 · 国联民生证券研究所汽车组

面向机构与基金客户的机器人产业研究看板：首页先给「本周核心观点 + 三条关键催化」，再用分板块精炼条目浏览，细节按需展开；右上角「🎨 科技画报」提供每周**五页一套**的图片画报。

- 线上地址：<https://finn-tf.github.io/robot-news-board/>
- 仓库：<https://github.com/finn-tf/robot-news-board>
- 技术栈：纯静态 HTML + Python 标准库；画报额外依赖 Pillow 与中文字体；无需前端构建。

## 这一版做了什么

- **读起来更短**：默认只展示 6 条新闻，标题 + 来源 + 环节 + 核验级别；点「详情」才展开摘要，点「查看全部」再加载更多。
- **结构更清楚**：本周核心观点 → 三条关键催化 → 分板块精炼（全部 / 国内 / 海外 / 大厂 / 段子）→ 产业链判断与公司 → 跟踪信号 → 抓取状态，后三块默认折叠。
- **画报重做**：白底科技网格 + 品牌蓝/电光青/红色强调，五页一套（封面 / 公司场景 / 技术供应链 / 政策资本 / 产业映射），封面主视觉使用仓库内宇树 H2-X 真实素材 `assets/robot_hero_light.png`。
- **字统一**：页面与画报优先使用 Microsoft YaHei（微软雅黑）；无法安装时自动降级 PingFang / Noto Sans CJK，见「字体说明」。
- **更新更快**：常规抓取每 30 分钟一次；每天 09:00 生成正式日报；每周日 17:00 生成五页科技画报；页面「⚡ 手动更新」可触发一次云端 `daily.yml`。
- **信源更多**：内置 173 个抓取通道（国内 88 / 海外 44 / 大厂 41）+ 62 个公众号白名单（54 个自动、8 个待核验）+ 用户自定义信源；其中 22 个号已接 WeWe-RSS 单号 feed。
- **可自填信源**：页面「➕ 添加信源」做基础合规校验，导出或同步 `custom_sources.json` 后进入下一轮抓取与展示链路。
- **已删除**页面上「建议结合原文核对细节」这句话。

## 迁移到新的 Git 远端

本目录是自洽仓库：源码、数据、归档、公众号白名单、自定义信源、画报脚本、五页画报、workflow 和主视觉素材都在仓库内。

### 1. 推到新远端

```bash
cd robot-news-board
git remote remove origin                # 如果不想保留旧远端
git remote add origin <新平台仓库地址>
git push -u origin main
```

也可以使用仓库自带脚本（默认仍是旧仓库，务必传新地址）：

```bash
./deploy_github.sh https://github.com/<新owner>/<新repo>.git
# Windows PowerShell:
# .\deploy_github.ps1 -RepoUrl https://github.com/<新owner>/<新repo>.git
```

### 2. 需要改的路径 / 账号 / 凭据

| 项 | 位置 | 换平台时怎么改 |
|---|---|---|
| Git 远端 | `git remote -v` | 改成新平台地址；`README` 顶部链接同步改 |
| 静态发布 | `.github/workflows/deploy.yml`（被 daily/fetch/morning/weekly 复用） | 非 GitHub Pages 时，把 `_site/`（index、posters、data、archive、posters、assets）交给新平台托管 |
| 页面内手动更新 | `index.html` 的 `detectRepo()` 回退值、`ghRepo` 输入框 | GitHub Pages 会自动识别 `owner/repo`；换域名后把回退值改成新 GitHub 仓库，或首次在弹窗里填一次 `owner/repo` + Token |
| 手动更新的 Token | 浏览器 `sessionStorage`（勾选记住才进 `localStorage`） | 不写仓库、不进 workflow；建议 Fine-Grained Token 只给目标仓库 `Actions: Read and write` + `Contents: Read and write`（只手动触发可只给 `Contents: Read`）；用完可撤销 |
| 公众号 RSS 中转（可选） | 仓库 Actions Variables / Secrets：`WEWE_RSS_BASE_URL` | WeWe-RSS 或 RSSHub 的公网地址；四个工作流已读取；详见 [docs/wechat-rss.md](docs/wechat-rss.md) |
| 自定义信源 | `custom_sources.json` | 结构不用改；网页端导出/同步即可；`fetch_news.py` 每次抓取自动读取并做合规审查 |
| 公众号白名单 | `wechat_sources.json` | 不需要改；`status: active` 的自动抓取，`manual` 的需人工核验认证主体 |
| 画报主视觉 | `assets/robot_hero_light.png` | 换图请用可追溯的真实素材，并同步修改 `make_posters.py` 中的主视觉说明 |
| 每日 9 点 / 每 30 分钟 | `.github/workflows/daily.yml` / `fetch.yml` | GitHub cron 用 UTC；换平台后按等价定时器配置 |
| Actions 权限 | 仓库 Settings → Actions → Workflow permissions | 需要 `contents: write`、`pages: write`、`id-token: write` |
| DeepSeek（可选） | 仓库 Secrets：`DEEPSEEK_API_KEY` | 未配置时自动降级规则式日报；不配也能跑 |
| 迁移快照 | `/workspace/robot-news-board-migrate`、`.zip`、`.bundle` | 单次提交快照，可直接推到新平台；tree 与当前 main 一致 |

### 3. 每天怎么跑

| 时间（北京时间） | 工作流 | 做什么 |
|---|---|---|
| 每 30 分钟 | `fetch.yml` | 抓取最新新闻，更新 `data.json` / `data.js` / `archive/` 并发布；**不重算画报** |
| 每天 09:00 | `daily.yml` | 全量抓取 + DeepSeek/规则日报 → 提交 `data`、`archive` → 发布；不生成画报 |
| 每周日 17:00 | `weekly.yml` | 汇总当前自然周（周一至周日），生成五页周报画报并发布 |
| 手动 | 页面「⚡ 手动更新」 | 调 GitHub Actions `daily.yml` 的 `workflow_dispatch`；填一次 Token 即可 |

- **并发控制**：`fetch.yml` / `daily.yml` / `morning.yml` / `weekly.yml` 各用独立并发组；部署统一复用 `deploy.yml`，调用方在 `pages-queue`、实际发布在 `pages-deploy` 排队（`cancel-in-progress: false` + `queue: max`），抓取和日报不会再顶掉部署。

> GitHub 的 `schedule` 不保证准点，每 30 分钟是“约每 30 分钟”，高峰期可能顺延几分钟；这是平台限制，不是脚本丢任务。工作流有 `concurrency: pages`，不会并发互相覆盖。

## 科技画报（每周，五页一套）

画报由 `make_posters.py` 用仓库内真实数据离线渲染，不联网、不调用模型、不编造内容。

| 页 | 内容 |
|---|---|
| 01 封面 | 品牌、日期/期号、核心观点、四条看点、宇树 H2-X 真实主视觉 |
| 02 公司场景 | 整机与商业化、行业应用与场景 |
| 03 技术供应链 | 具身技术与模型、零部件与供应链 |
| 04 政策资本 | 政策标准、投融资与资本市场；无新增时展示跟踪信号 + 产业判断，并明确标注“未补写” |
| 05 产业映射 | 产业链环节、当周公司映射、来源与口径 |

- 每周版：`posters/weekly/YYYY-Www/01-cover.png … 05-market.png`，由 `weekly.yml` 每周日生成；每日画报已下线，页面不再提供每日入口。
- 索引：`posters/manifest.json` 与 `posters/manifest.js`，只包含 `weekly` 期次，`posters.html` 直接读取。
- 在线查看：首页右上角「🎨 科技画报」，或直接打开 `/posters.html`；五页按顺序**连续纵向滚动**阅读，点单页看大图，每页可单独保存图片。

### 字体说明（重要）

- 页面 CSS 字体栈：`Microsoft YaHei → PingFang SC → Noto Sans CJK SC → 系统无衬线`。
- 画报字体候选：`C:/Windows/Fonts/msyh.ttc` / `msyhbd.ttc` 优先；macOS 用 PingFang；Linux / GitHub Actions 用 `fonts-noto-cjk` 的 Noto Sans CJK。
- **没有把微软雅黑字体文件打包进仓库**（商业字体授权限制）。Windows 本机生成时就是微软雅黑；Linux/CI 环境会降级为 Noto Sans CJK，字形风格接近但并非微软雅黑。若必须在 CI 得到严格微软雅黑，需要自行提供有授权的字体文件并放到 `assets/fonts/msyh.ttc`。

### 本地生成

```bash
python3 -m pip install Pillow
python3 make_posters.py --weekly                # 当前自然周（按北京时间），五页
python3 make_posters.py --weekly --date 2026-11-23
```

## 页面结构

1. **顶栏**：机构与团队、期号、日期、更新时间、通道状态、往期下拉；按钮为「科技画报 / 添加信源 / 手动更新 / 复制简报」。
2. **本周核心观点**：一句话主线 + 近 3 日、当日、多源印证、事件覆盖四个指标。
3. **三条关键催化**：按影响与印证度取前三条，点击直达原文。
4. **分板块精炼**：全部 / 国内 / 海外 / 大厂 / 段子；默认 6 条，支持搜索、环节筛选、单条展开、查看全部。
5. **产业链判断与受影响公司**（折叠）：按环节给方向与传导逻辑；公司只列已核验白名单。
6. **值得跟踪的信号**（折叠）。
7. **抓取状态与来源**（折叠）：如实列出失败/受限通道，不补写、不伪装。

## 信源与更新

- **内置 173 个通道**：国内 88、海外 44、大厂 41；含一手媒体、公司/机构官网、政府协会、券商智库、海外源、Google News 矩阵、Bing 兜底与公众号检索。
- **公众号白名单 62 个**：54 个 `active` 自动抓取，8 个 `manual` 待人工核验认证主体；新增「文章级核验」类型，用于页面未暴露认证标识、但样本文章可稳定解析的垂直号——必须配置固定链接/RSS/合集才自动抓，并每轮复核，纯名称不泛抓。抓不到的会在 `source_report` 里如实记录，不冒充已收录。
- 其中 22 个号已接 WeWe-RSS 单号 feed（高工机器人、高工人形机器人、机器之心、量子位、新智元、智东西、优必选科技、宇树、擎朗、埃斯顿等）；优先走 RSS，RSS 为空或失败时回退固定文章链接，署名仍为「公众号·原名」。
- **自定义信源**：页面「➕ 添加信源」支持 RSS / 站点 / 新闻直链 / 公众号文章；校验 http(s)、域名、重复项，并拦截非国联民生系券商来源。导出或同步 `custom_sources.json` 后，`fetch_news.py` 下一轮自动读取。
- **抓取限制**：微信公众号没有公开全量 API，脚本通过公开检索与文章页抓取，受微信反爬、搜狗/搜索引擎限流影响；部分站点 403/404 属正常，页面会显示受限通道。权威号的最新文章“能抓到多少写多少”，不保证全量。
- **公众号 RSS 中转（可选）**：想自动发现新文章，可自建 WeWe-RSS，把单号 feed 填进 `wechat_sources.json` 的 `rss_url`，或填 `feed_id` + 仓库变量 `WEWE_RSS_BASE_URL`。部署、扫码、字段格式、验证与风险见 **[docs/wechat-rss.md](docs/wechat-rss.md)**。RSSHub 的微信路由仍存在，但公共实例对严格反爬路由不稳定，只建议临时用。

## 手动更新与自定义信源

1. 点「⚡ 手动更新」，首次填 `owner/repo` 与 Fine-Grained Token（`Actions` 读写 + `Contents` 读写）；勾选“在本机记住”后，之后点「⚡ 手动更新」会**直接用已保存凭据触发，不再弹输入框**。
2. 未勾选记住时 Token 只存 `sessionStorage`，关浏览器即失效；已保存时可在弹窗里「更换 token / 清除」。
3. 触发前会先做权限预检（读取 `daily.yml` 与仓库内容），再调用 `workflow_dispatch`；页面会显示排队状态并轮询 `data.json`，有新数据自动刷新。
4. 失败会分类提示：401 Token 无效/过期、403 权限不足（或组织 SSO 未授权）、404 仓库/workflow 不存在或无权访问、422 Actions 拒绝（分支或 `workflow_dispatch` 配置问题）。Token 不会写入仓库、提交或 workflow。
5. 「➕ 添加信源」校验通过后先在本页即时展示文章/公众号直链；点「☁️ 同步到仓库」写入 `custom_sources.json` 并触发一次更新（用同一套 Token），或点「⬇ 导出」手动上传。

## 文件说明

| 文件 | 作用 |
|---|---|
| `index.html` | 机构周报首页：摘要、催化、分板块精炼、折叠详情、手动更新、添加信源 |
| `posters.html` | 每周科技画报连续阅读页：五页纵向滚动、单页大图、下载 |
| `make_posters.py` | 五页周报画报生成器：读取 `archive/`，输出每周画报与 manifest |
| `posters/` | 已生成的每周画报（weekly / manifest） |
| `fetch_news.py` | 抓取 + 候选池 + 日报（规则 / DeepSeek）+ 公众号 + 自定义信源 + 归档 |
| `data.json` / `data.js` | 最新一期数据；`data.js` 供 `file://` 双击打开 |
| `archive/` | 往期完整快照与索引 |
| `config.json` | 抓取间隔、条数、翻译、DeepSeek 开关 |
| `custom_sources.json` | 自定义信源（网页端写入，带合规审查） |
| `wechat_sources.json` | 公众号白名单（62 个，含认证状态、rss_url、抓取方式与失败原因） |
| `docs/wechat-rss.md` | 公众号 RSS 配置说明：WeWe-RSS 部署/扫码/字段、RSSHub 路由现状、验证与账号风险 |
| `wechat_articles.json` | 「汽车琰究」文章栏配置 |
| `assets/robot_hero_light.png` | 画报封面主视觉（宇树 H2-X 真实素材） |
| `deploy_github.sh` / `.ps1` | 一键推送脚本；默认旧地址，迁移时传新地址 |
| `.github/workflows/` | `fetch.yml` 每 30 分钟、`daily.yml` 每日 9 点日报、`weekly.yml` 每周日画报、`deploy.yml` 统一发布（被前三个复用） |

## 相关性口径

- 主线只保留：机器人/人形机器人/具身智能、核心零部件（减速器、丝杠、伺服、传感器、灵巧手、关节模组等）、具身大模型、产业链与政策资本。
- **汽车类**：与机器人/具身智能/自动驾驶/车载 AI/智能制造/供应链相关则保留；纯车型发布、降价、销量等消费者汽车新闻仍排除。
- **数据中心类**：与 AI 算力、GPU/芯片、服务器、液冷、电力与算力基础设施相关则保留（尤其能连到机器人训练/具身智能算力需求的）；纯财报、纯采购八卦、与 AI 无关的 IDC 新闻仍排除。
- 泛科技源（爱范儿、IT之家、量子位、NVIDIA Blog 等）**按条目过滤**，不整源剔除；标题必须直接讲机器人/具身，或摘要有明确的机器人主体。
- 综合早报/多主题条目，机器人/汽车/数据中心产业主题需占 60% 以上；夹带手机定价、消费电子发布会、纯数码评测时整条挡掉。
- 每条入库记录带 `relevance` 字段（`score` / `why` / `segment` / `flags`），页面「详情」里显示“相关性：标题命中……；环节：……”，可追溯为什么被收录。

### 排序与权重

默认列表、「关键催化」和「本周核心观点」按以下顺序取新闻：

1. **科技大厂**在人形机器人/具身智能上的进展（华为、小米、阿里、腾讯、字节、百度、英伟达、特斯拉、苹果、三星等）；
2. **机器人本体与大厂**（宇树、优必选、智元、傅利叶、Figure、Agility、波士顿动力、发那科、ABB 等）；
3. **政策与标准**（国家/地方政策、行业标准、监管）；
4. 其后才是融资、产业链、零部件、其他。

同类里 **官方发布 > 权威媒体 > 自媒体**；排序只调整顺序，不会把相关性不符的条目放进来。页面条目带「大厂 / 本体 / 政策 / 产业链」标签，详情里同时显示命中的相关性原因。

## 已知限制

1. **微软雅黑不能随仓库分发**：CI 用 Noto Sans CJK 降级；页面在 Windows 客户端会使用本机微软雅黑。
2. **公众号抓取不稳定**：无公开全量 API，受反爬/限流影响；白名单里 `manual` 的 9 个号需人工核验后才能自动抓。要自动发现新文章，推荐自建 WeWe-RSS（见 [docs/wechat-rss.md](docs/wechat-rss.md)）；其依赖微信读书非官方接口，**账号可能被限流/封控**，请用小号并保留 `links` 兜底。
3. **GitHub cron 有延迟**：每 30 分钟是近似值；每日 9:00 也可能晚几分钟开始。
4. **部分海外源为英文原文**：画报在中文稿不足时会在技术/供应链/政策资本页保留英文标题并标注「英文原文」，不机翻冒充中文。
5. **数据覆盖有限**：页面与画报都只基于本轮抓到的公开信息，不保证全网完整，不构成投资建议。

## 常用命令

```bash
python3 fetch_news.py --daily --max 60 --per-source 16   # 正式日报 + 归档
python3 fetch_news.py --max 60 --per-source 16           # 常规抓取（规则式）
python3 make_posters.py --weekly                         # 每周五页（当前自然周，北京时间）
python3 make_posters.py --weekly --date 2026-11-23       # 指定日期所在的自然周
python3 check_llm.py                                     # 检查 DEEPSEEK_API_KEY
```
