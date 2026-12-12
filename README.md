# 机器人产业机构周报 / 日报看板 · 国联民生证券研究所汽车组

面向客户的机器人产业机构周报 / 日报看板（静态页面，v5 视觉）：首屏是「本周核心主线与重点催化 + 产业链方向与关联标的」，下方按本周精选、国内动态、海外前沿、大厂重点、权威公众号、国联民生专栏六个入口浏览，支持搜索、时间与公司筛选、多来源核对。右上角「🎨 科技画报」提供每日 / 每周两套可保存的图片海报。

- 原线上地址：<https://finn-tf.github.io/robot-news-board/>（原仓库 <https://github.com/Finn-TF/robot-news-board>）
- 本目录是面向迁移整理的自洽 Git 仓库：源码、数据、公众号白名单、自定义信源、抓取脚本、海报生成脚本、定时 workflow 与已生成海报都在仓库内，**不依赖旧环境的绝对路径或本地凭据**。
- 技术栈：纯静态 HTML + Python 标准库脚本（海报渲染额外依赖 Pillow 与 Noto CJK 字体），无需构建。

## 迁移到新的 Git 远端（workbuddy）

### 1. 换远端并推送

```bash
# 查看当前远端（迁移快照已移除旧 origin）
git remote -v

# 方式 A：直接改 origin
git remote set-url origin <新仓库地址>
git push -u origin main

# 方式 B：保留 origin，另加一个 workbuddy 远端
git remote add workbuddy <新仓库地址>
git push -u workbuddy main
```

本包是**单次提交的迁移快照**（不携带旧仓库的大量自动更新历史），可直接 `git push` 到新平台；旧历史仍保留在原 GitHub 仓库，不影响使用。

也可以直接用仓库自带的一键脚本（默认仍是旧仓库，记得把地址换成新的）：

```bash
./deploy_github.sh https://github.com/<新owner>/<新repo>.git
# Windows PowerShell:
# .\deploy_github.ps1 -RepoUrl https://github.com/<新owner>/<新repo>.git
```

### 2. 需要按新平台修改的路径 / 密钥 / 账号

| 项目 | 位置 | 迁移时要做什么 |
| --- | --- | --- |
| Git 远端 | `git remote -v` | 改成 workbuddy 提供的新仓库地址；不要继续推到旧仓库 |
| DeepSeek Key（可选） | 仓库 Secret `DEEPSEEK_API_KEY` | 新平台 Actions/CI 的 Secret 里重新建同名变量；不配也能跑，日报自动降级为规则式 |
| DeepSeek 接口 | `config.json` → `llm.base_url` / `model` / `api_key_env` | 换供应商时改这三项；`enabled` 为 `true` 时必须有对应 Secret，否则自动降级 |
| 静态站点发布 | `.github/workflows/*.yml` 的 `deploy` job | 新平台若不是 GitHub Pages，按平台方式托管 `_site/`（目录内是 `index.html`、`posters.html`、`data.*`、`archive/`、`posters/`） |
| 站点域名 / 仓库地址 | `README.md` 顶部、本章占位符 | 换成新平台的访问地址；页面本身不硬编码域名 |
| 页面内「手动立即更新 / 信源同步」 | `index.html` 的 `detectRepo()` 回退值 `Finn-TF/robot-news-board`、`ghRepoIn` 输入框 | GitHub Pages 下会自动识别当前 `owner/repo`；换到 workbuddy 后需把回退值改成新 GitHub 仓库，或让用户首次在弹窗填一次 `owner/repo` + Fine-Grained Token（Contents / Actions 读写）。Token 只存浏览器 localStorage，不写进仓库 |
| 自定义信源 | `custom_sources.json` | **不需要改结构**；网页端添加信源后导出/同步，`fetch_news.py` 每次抓取自动读取并做合规审查（仅接受 RSS / 站点 / 文章 / 公众号，拦截非国联民生系券商来源） |
| 一键推送脚本 | `deploy_github.sh`、`deploy_github.ps1` | 默认仓库地址仍是旧仓库；迁移时传入新地址，如 `./deploy_github.sh https://github.com/<owner>/<repo>.git`，或修改脚本首行默认值 |
| Actions 权限 | 仓库 Settings → Actions → Workflow permissions | 需要 `contents: write`（提交数据/海报）与 Pages 发布权限；新平台若用别的 CI，按等价权限配置 |
| 公众号白名单 | `wechat_sources.json`、`wechat_articles.json` | **不需要改**，是内容来源配置，不含账号密码；如需增删号直接编辑这两个文件 |
| 段子内容 | `data.json` → `boards.jokes.items` | 手动维护，不随迁移变化 |

仓库内所有脚本通过 `os.path.dirname(os.path.abspath(__file__))` 定位文件，**没有 `/Users/...`、`C:\...` 之类的绝对路径**；除可选的 DeepSeek Key 外不读取任何本机凭据。

### 3. 每天怎么跑

**方式 A：平台支持 GitHub Actions（推荐）**

直接沿用 `.github/workflows/`：

- `morning.yml`：每天 UTC 00:50（北京 08:50）全量抓取；
- `daily.yml`：每天 UTC 01:00（北京 09:00）生成正式日报 → 生成每日/每周海报 → 提交 → 发布；
- `fetch.yml`：每 30 分钟抓取并发布（不生成海报，沿用最近一次海报）；
- `deploy.yml`：push 到 `main` 后发布静态站点。

**方式 B：普通服务器 cron**

```cron
# 北京 08:50 早间抓取
50 0 * * * cd /path/to/robot-news-board && python3 fetch_news.py --max 60 --per-source 16
# 北京 09:00 正式日报 + 海报
0 1 * * * cd /path/to/robot-news-board && python3 fetch_news.py --daily --max 60 --per-source 16 && python3 make_posters.py --all
```

**方式 C：常驻进程**

```bash
python3 fetch_news.py --daemon          # 按 config.json 的 interval_minutes 循环抓取
# 另开一个每日定时任务生成海报：
python3 make_posters.py --all
```

依赖（只需装一次）：

```bash
python3 -m pip install Pillow
sudo apt-get install -y fonts-noto-cjk    # Ubuntu/Debian；其余系统装任意 Noto Sans/Serif CJK
```

没有 Pillow 或中文字体时，抓取与页面仍正常，只有海报生成会失败并在日志中明确报错。

### 4. 海报在哪取

| 产物 | 路径 |
| --- | --- |
| 每日封面 | `posters/daily/YYYY-MM-DD/01-cover.png` |
| 每日看点 | `posters/daily/YYYY-MM-DD/02-highlights.png` |
| 每日数据 | `posters/daily/YYYY-MM-DD/03-market.png` |
| 每周封面 / 要闻 / 数据 | `posters/weekly/YYYY-Www/01-cover.png`、`02-highlights.png`、`03-market.png` |
| 海报索引 | `posters/manifest.json`、`posters/manifest.js` |
| 在线浏览 | 站点根目录的 `posters.html`（周报页右上角「🎨 科技画报」入口） |

每期海报目录下还有 `meta.json`（日期、摘要、板块条数、图片清单）；`posters.html` 读取 `manifest.js`，按每日/每周分组展示封面、三张正文图、往期切换与「保存图片」。

## 日报是怎么生成的

每次抓取都会做同一套规则筛选，作为「候选池」：

1. **事件聚类**：用标题指纹（中文 2 字窗口 + 英文词，Jaccard ≥ 0.30）把同一事件的多家报道聚成一组；
2. **打分**：多家独立站点交叉印证 > 标题含量产/交付/订单/融资/上市/政策/财报等硬信息 > 发布时间最新 > 机器人本体与核心零部件词 > 头部机器人公司；
3. **去重**：同一标题反复出现、或同一家公司同一类事件（如「上市」）只保留一条；
4. **固定口径**：候选池最多 16 条，日报的重点新闻、跟踪信号**只能**从候选池里产生，候选池以外的内容不进入日报。

在此基础上：

- **三日窗口**：日报统计近 3 天（72 小时）的新闻，当日条目置顶，其余按发布时间倒序；三日内的新闻同时参与主线提炼、重点筛选、关键变化、利好利空与上市公司匹配。
- **规则模式（默认，无需 key）**：按打分排序取 3–5 条重点新闻；「影响判断」按事件类型套用固定口径（量产/融资/上市/政策/新品/组织调整），识别不了时明确写「暂无明确信号」；跟踪信号从量产、融资、上市、政策、财报、新品类条目中提取；利好利空按事件方向与产业链环节聚合，上市公司从已核验的白名单中按环节匹配。
- **DeepSeek 模式（配置 key 后启用）**：把候选池按编号交给模型，使用固定提示词与固定 JSON 结构输出「主线 + 关键变化 + 利好利空 + 受影响上市公司 + 重点新闻 + 信号」；脚本对输出做严格校验（编号必须来自候选池、不得重复、长度合规，上市公司 code+name 必须与白名单完全一致），不合格的条目直接丢弃并回落到规则结果，有效重点新闻不足 3 条则整体降级为规则模式。**链接一律取真实条目，不使用模型给出的链接。**
- 模型只能看到脚本给的候选条目，提示词明确禁止引入候选之外的公司、数字、订单、金额与来源，禁止目标价与投资评级。
- **正文只写结论**：固定提示词要求 mainline、关键变化、利好利空、重点新闻、信号只写事实与判断，**禁止出现条数、覆盖多少信息、通道数、来源数、交叉印证数量、覆盖率、抓取统计等元信息**；规则式降级模板同样不再输出统计口径，主线固定为「近三日机器人板块主线在「事件」，整体偏多/偏空，后续看……」的结论句。统计数字只放在报头与「数据口径」等独立位置。

日报写入 `data.json` 的 `report` 字段，页面直接渲染。

## 科技画报 / 海报画报（每日 / 每周）

海报由 `make_posters.py` 用仓库内的真实数据离线渲染，**不联网、不调用模型、不额外编造内容**。每期是一套 3 张的组合：

1. **封面**：品牌、期号/日期区间、今日主线（周报为本周焦点）、4 条看点；
2. **看点**：每日版为「今日主线 + 重点新闻 TOP 3–5 + 关键变化 + 跟踪信号」，每周版为「本周主线 + 一周要闻」；
3. **数据**：板块分布、产业链环节、利好利空方向、受影响上市公司；每周版另有 7 天入库柱状图与本周累计。

- **每日版**：取 `data.json` 最新一期 `report`（或 `--date` 指定的归档），输出到 `posters/daily/YYYY-MM-DD/`；
- **每周版**：汇总 `archive/YYYY-MM-DD.json` 中**最近一个完整自然周（周一至周日）**，输出到 `posters/weekly/YYYY-Www/`；每天运行会按同一周重算一次，结果稳定，不会出现半天半周的海报；
- **视觉（v5）**：深空蓝黑底 + 国联民生品牌红、电光青、香槟金，科技网格与线描机器人主视觉；历史期也已统一为新版，不依赖任何外部图片素材；
- **索引**：自动生成 `posters/manifest.json` 与 `posters/manifest.js`，`posters.html` 直接读取，支持每日/每周切换、往期浏览、查看大图与保存。

生成命令：

```bash
python make_posters.py --all                 # 每日 + 每周（默认按 data.json 日期）
python make_posters.py --daily               # 只生成每日
python make_posters.py --weekly              # 只生成每周
python make_posters.py --date 2026-11-23     # 指定基准日期
```

`daily.yml` 在每天 9:00 生成日报后会自动执行 `python make_posters.py --all`，并随数据一起提交、发布；无需手动操作。30 分钟的常规抓取不重算海报，只沿用最近一次结果，避免无意义地反复写图。

## 时间安排

| 任务 | 频率 | 北京时间 | GitHub cron（UTC） | 是否会调用 DeepSeek |
| --- | --- | --- | --- | --- |
| 常规抓取（`fetch.yml`） | 每 30 分钟 | 每小时 00 / 30 分（09:00 那轮跳过） | `*/30 * * * *` | 否，只更新列表与规则式日报 |
| 早间抓取（`morning.yml`） | 每天一次 | 08:50 | `50 0 * * *` | 否，只刷新数据 |
| 正式日报（`daily.yml`） | 每天一次 | 09:00 | `0 1 * * *` | 是（有 key 时），失败自动降级 |
| 海报生成（`daily.yml` 内） | 每天一次 | 09:00 日报后 | 同上 | 否，只读数据渲染 |

- GitHub Actions 的 cron **只认 UTC**；北京时间 08:50 = UTC 00:50，09:00 = UTC 01:00。
- **08:50 早间抓取**：刷新全部网页/检索通道、公众号白名单和「汽车琰究」文章栏（`wechat_articles.json`），不调用模型，只把最新数据写回 `data.json` 与当日归档。
- **09:00 正式日报**：`--daily` 内部会**重新执行一次完整抓取**，不是读 08:50 的结果；因此 08:50 延迟或没跑完也不会用旧数据。生成后还有一步「数据新鲜度校验」，超过 30 分钟直接停止发布。
- **09:00 海报**：数据落盘并通过新鲜度校验后，`daily.yml` 运行 `make_posters.py --all` 生成当日版与最近完整周版，和 `data.json` / `archive` 一起提交发布。
- **顺序保障**：三条 workflow 共用 `concurrency: group: pages`（`cancel-in-progress: false`），后到的任务排队等待前一个结束，不会并发写 `data.json`；`fetch.yml` 在 UTC 01:00-01:14 主动跳过，避免和日报抢队列。
- 30 分钟的常规抓取**不会**调用 DeepSeek；当天已有 DeepSeek 日报时保持不覆盖，只刷新下方列表。
- 若 9:00 那次 DeepSeek 调用失败（超时、限流、key 无效、JSON 解析失败等），自动用规则式生成当日日报并照常归档，不会出现「当天没有日报」；失败原因写入 `report.llm.error` 与 Actions 日志（不含 key）。

## 归档机制

- 每期日报完整快照写到 `archive/YYYY-MM-DD.json`，索引写到 `archive/index.json`；
- 同一日期重跑只覆盖当日快照（当天日报滚动更新），**其他日期永不改写**，重新抓取不会覆盖历史日报；
- 期号按归档天数递增，同一天沿用同一期号；
- 页面右上角「往期」下拉可切换日期，默认最新一期；用 `?date=YYYY-MM-DD` 可直接分享某一期；
- 归档目录会随 Pages 一起发布（`deploy.yml` / `daily.yml` / `fetch.yml` 都会复制 `archive/`）；
- 本地双击打开（`file://`）时，浏览器无法读取 `archive/` 目录，只能看最新一期；要回看往期请用本地服务或线上地址。

## 接入 DeepSeek（用户自行配置 key）

### 第一步：先在本地确认 key 可用（推荐）

key 还没配到仓库前，可以先在本机自检，不写任何文件、不打印完整 key：

```powershell
# PowerShell（只对当前终端生效，关闭窗口即失效）
$env:DEEPSEEK_API_KEY = "sk-..."   # 换成你自己的 key，不要写进 config.json
python check_llm.py
```

- 成功会打印：`[成功] DeepSeek 连通，模型有正常返回。`，并显示模型回显与 token 用量；
- 失败会直接翻译原因：401 表示 key 无效/复制不完整，402 表示余额不足，404 表示接口或模型名不对，429 表示限流，超时表示网络/代理问题；
- 退出码：0 成功、1 未设置 key、2 调用失败；脚本不会把 key 写入任何文件或日志。

key 在 DeepSeek 开放平台 <https://platform.deepseek.com> 的 **API keys** 页面创建，**只在创建时显示一次**，关掉页面就看不到了，请当场复制。

### 第二步：把 key 加到 GitHub 仓库（图文步骤）

1. 打开迁移后的新仓库页面（workbuddy 提供的 Git 仓库地址）；
2. 点右上角 **Settings**（仓库设置，不是个人账号设置）；
3. 左侧栏找到 **Secrets and variables** → 点下面的 **Actions**；
4. 页面分两块：**Environment secrets** 和 **Repository secrets**。**只用下面那块 Repository secrets**，Environment secrets 不用管；
5. 点右下角绿色按钮 **New repository secret**；
6. **Name** 填：`DEEPSEEK_API_KEY`（全大写、下划线，前后不要有空格）；
7. **Secret** 粘贴你的 key（粘贴后输入框不会显示明文，这是正常的）；
8. 点 **Add secret**；
9. 回到列表，看到 `DEEPSEEK_API_KEY` 一行、右侧显示更新时间，就说明保存成功。

注意事项：

- 保存后**再也看不到 key 原文**，这是 GitHub 的正常设计；忘了只能删除重建；
- 如果页面显示 “This repository has no secrets.”，说明还没保存成功，重新走第 5–8 步；
- 名称必须完全一致 `DEEPSEEK_API_KEY`，写成 `DEEPSEEK-KEY`、`DEEPSEEK_API_KEY `（带空格）都不会生效；
- 不要用 Environment secrets 代替，本项目的 workflow 读取的是仓库级 secret。

### 第三步：确认配置并触发

`config.json` 中已预设：

```json
"llm": {
  "enabled": true,
  "provider": "deepseek",
  "model": "deepseek-chat",
  "base_url": "https://api.deepseek.com",
  "api_key_env": "DEEPSEEK_API_KEY",
  "max_tokens": 8192,
  "temperature": 0.3,
  "timeout": 60
}
```

- `enabled` 已为 `true`：secret 一旦配好，下一次每天 9:00（北京）的日报任务会自动使用 DeepSeek，**不需要改代码或再推一次**；
- 想立刻验证：Actions → **每日 9 点生成日报** → **Run workflow**；
- 看运行日志里的 `日报：DeepSeek（deepseek-chat）生成成功` 即成功；若显示 `DeepSeek 失败，降级为规则式（原因）`，按括号里的原因处理（见上面 401/402/404 的说明）；
- 成功后页面报头右侧会显示「DeepSeek 辅助生成 · deepseek-chat」，否则显示「规则口径」。

## 本地运行

**直接双击 `index.html`** 即可打开（页面读取同目录 `data.js` 的内嵌数据，含最新一期与归档索引）。

也可以用本地服务打开（能读到 `data.json` 并切换往期）：

```
python -m http.server 8765
# 浏览器访问 http://127.0.0.1:8765/index.html
```

常用命令：

```
python fetch_news.py                 # 常规抓取：更新列表 + 规则式日报 + 当日归档
python fetch_news.py --daily         # 正式日报：允许调用 DeepSeek，强制归档当日一期
python fetch_news.py --no-translate  # 不翻译，英文保留原文
python fetch_news.py --max 80        # 每板块最多条数（默认 60）
python fetch_news.py --sync-only     # 不联网，仅用当前 data.json 重新生成 data.js
python fetch_news.py --daemon        # 常驻定时抓取（间隔读 config.json，默认 30 分钟）

python make_posters.py --all         # 生成每日 + 每周海报与索引（读 data.json / archive/）
python make_posters.py --daily       # 只生成每日海报
python make_posters.py --weekly      # 只生成每周海报
```

海报依赖：`python -m pip install Pillow`，并安装 Noto CJK 字体（Ubuntu：`sudo apt-get install -y fonts-noto-cjk`）。没有依赖时抓取与页面不受影响，只是不生成海报。

`config.json` 字段：

```json
{
  "interval_minutes": 30,
  "retries": 2,
  "max": 60,
  "per_source": 16,
  "translate": true,
  "llm": { "...": "见上" }
}
```

`interval_minutes` 常驻模式抓取间隔（分钟，默认 30）；`retries` 单轮失败重试次数；`max` 每板块最多条数；`per_source` 单通道每板块条数上限；`translate` 是否把英文标题/摘要翻成中文。

## 页面结构

固定顺序，不随日期漂移：

1. **顶栏**：国联民生证券研究所 · 汽车组、`机器人产业机构周报 · 第 N 期`、数据更新时间、最新一期下拉、`🎨 科技画报`、`➕ 添加信源`、`复制机构简报`、`手动立即更新`；
2. **统计卡片**：本周收录新闻、多源交叉印证、大厂与整机动态、有效信源通道（x/总数）；
3. **本周核心主线与重点催化**：本周主线一句话 + 3 条重点催化卡片，每条含事件、影响判断与来源；
4. **产业链方向与关联标的**：按环节给出利好/利空方向与传导逻辑，右侧列出匹配到的上市公司标签（代码、环节）；
5. **分类入口**：本周精选 / 国内动态 / 海外前沿 / 大厂重点 / 权威公众号 / 国联民生专栏；支持全部、本体与整机、大模型与算法、执行器与关节、感知与传感器、融资与政策、落地应用与场景、材料与结构件等环节筛选；
6. **新闻列表**：每条含标题、摘要、影响判断、来源与「已核 / 单一来源」徽标，可点原文；
7. **添加新闻源 / 网址**：网页端做 URL 与来源合规校验，校验通过后写入 `custom_sources.json`（可导出或同步到仓库），供下一轮抓取使用；
8. **页脚**：免责声明、数据口径与来源清单。

## 抓取来源（173 个内置通道 + 公众号白名单 + 自定义信源）

- **新增 Google News 实时矩阵**：人形机器人、具身智能、头部整机厂、供应链与部件、量产融资订单、财联社定向、微信文章补位、Tesla/Figure、BD/NVIDIA/DeepMind、全球机器人融资与并购、灵巧手与触觉 AI 等中英文检索通道，作为 Bing 失效时的兜底；
- **新增行业垂直与学术源**：MIT News Robotics、Robotics & Automation News、高工机器人/机器人大讲堂/中国机器人网、量子位/机器之心/智东西/雷峰网、财联社/一财/证券时报/每经、国产主机厂、灵巧手/执行器/减速器/丝杠/传感器链、车企跨界、具身智能新锐、A 股订单公告、VLA/世界模型、进厂实训与交付、国联民生研报观点等；
- **自定义信源**：`custom_sources.json`，网页端「添加新闻源 / 网址」校验通过后写入，支持 `rss` / `site` / `article` / `wechat`，仅允许国联民生系券商来源，其余券商来源会被合规审查拦截；
- **国内财经与科技媒体（直连）**：量子位、雷峰网、IT之家、钛媒体、36氪、虎嗅、机器之心、智东西、爱范儿、界面新闻、新浪科技、中国机器人网、OFweek 机器人、中国工控网、新华网科技、人民网科技、极客公园、中国新闻网财经；
- **境外可访问的中文转载/聚合源（直连）**：cnBeta（转载，页面标「转载」）、科技新报、iThome 台湾、中央社科技、联合报财经、科技橘报；这类站点在境外机房可直连，作为国内站被拦时的补充；
- **国内定向检索（23 个 channel=bing_site）**：为财联社、证券时报、第一财经、每日经济新闻、经济观察网、36氪、虎嗅、机器之心、量子位、界面、IT之家、钛媒体、智东西、OFweek、雷峰网、极客公园、爱范儿、中国工控网、新浪财经、东方财富、网易科技、腾讯新闻、搜狐科技各配一条 `site:域名 机器人` 通道。页面来源显示原站名（如 36氪、IT之家），`data.json` 条目保留 `via_kind="bing_site"`、`channel`、`channel_detail`（含 site: 查询串），页脚「抓取状态」逐条列出「Bing 定向检索 · 站点名」；
- **国内泛检索**：Bing 中文新闻检索（人形机器人、机器人产业链、具身智能、优必选、机器人融资、机器人量产、外骨骼、政策、订单交付、行业研报、上市公司、机器人产业联盟、具身智能融资、巨潮公告、互动易、世界机器人大会、世界人工智能大会、高工机器人等）；
- **海外机器人垂直媒体**：IEEE Spectrum Robotics、TechCrunch Robotics、The Robot Report、Robotics 24/7、Robohub、VentureBeat AI、The Verge、Engadget、WIRED AI、Ars Technica、TechXplore Robotics、ScienceDaily Robotics、IEEE Spectrum AI、TechCrunch AI、SiliconANGLE AI；
- **海外检索**：Bing 英文检索（humanoid robot、Figure AI、Boston Dynamics、robotics funding、humanoid deployment、dexterous hand、warehouse automation，以及 Reuters、Bloomberg、TechXplore、ScienceDaily、The Verge 等站点检索）；
- **大厂官方博客 / 新闻室**：OpenAI、NVIDIA、Google DeepMind、Google AI、Meta AI、Microsoft Research、Amazon Science、Apple Machine Learning、Boston Dynamics Blog、Samsung Newsroom；
- **大厂与头部公司检索**：OpenAI、英伟达、特斯拉 Optimus、DeepMind、Meta、宇树、优必选、智元、Figure、Boston Dynamics、Agility、1X、Physical Intelligence 等。

每个通道的成败逐条记录在 `data.json.source_report`（含 `kind` 字段区分 direct / reprint / bing / bing_site），页面页脚可展开查看「原始条数 / 入库条数 / 失败原因」；抓不到的通道如实标红，不会用假数据填充。云端抓取受 GitHub 美国机房网络影响，国内部分站点（36氪、虎嗅、机器之心、界面等）可能返回 403/超时，属已知情况；机器之心、中国机器人网在 Bing 新闻索引中几乎无结果，定向通道会显示 0 条，不做数据填充。

公众号白名单与「汽车琰究」文章栏分别设 5 分钟 / 4 分钟总预算（搜狗微信偶尔慢速吐字节，单靠 socket 超时兜不住）。超时未完成的账号标 `timeout`，页脚显示「超时」，下轮重试，不顶替、不伪造。

**直连优先、定向补充与同事件合并**：

- 每个板块选入时先放直连源条目，检索通道最多占该板块一半；检索池内再优先放定向检索条目、按媒体轮转保证每家至少一条，泛检索只用于补位，避免列表被 Bing 结果淹没；
- 同一板块内标题指纹相似的报道会合并成一条「事件」，保留覆盖最全的摘要，并把最多 6 个原文链接挂在同一条下（页面显示「同事件原文：媒体 A / 媒体 B」）；只合并同一事件，不做跨事件拼接。

### 微信公众号白名单

`wechat_sources.json` 是可维护的白名单配置，字段：`name`（号名称）、`type`（公司/行业/新闻/智库/券商）、`certified`（是否已微信认证）、`reason`（收录理由）、`status`（active/manual）、`error`（原因）、`links`（可选，固定文章直链数组）。

- **只收权威、官方且已认证的号**：公司官方号、行业号、主流财经/科技新闻号、智库/研究机构/协会/展会主办方号；非认证号、个人号、营销号、内容农场、搬运号一律不收。
- **券商类只收录国联民生证券一家**：白名单中券商类型只允许「汽车琰究」（国联民生证券汽车组官方号，固定信源）；脚本额外做了硬校验，即使配置被误改，其他券商号也不会被抓取。
- **抓取方式**：通过搜狗微信检索按号名抓取近期文章；搜狗只按关键词返回前 10 条、且不保证覆盖该号最新文章，因此白名单条目可另配 `links` 固定直链，每轮直连文章页补收。如遇反爬验证、无更新或认证状态未核验，会在 `data.json.wechat.accounts` 与页脚「抓取状态」中标记 `fail / empty / manual` 及原因，**不用其他来源顶替、不伪造该号内容**。
- **引用规范**：公众号条目入库后，来源显示为「公众号·号名」，并带发布时间与可打开的原文入口。

### 「汽车琰究」文章栏（近期段子板块内）

页面「近期段子」板块顶部固定展示「汽车琰究」最新文章（标题、发布日期、作者、摘要、原文链接），段子内容继续保留在下方。该栏目是**固定信源**：即使某次一篇都没抓到，栏目和「汽车琰究」这个名字也不会被删除，并显示最近一次成功抓取时间与失败原因。

配置在 `wechat_articles.json`：

| 字段 | 作用 |
| --- | --- |
| `links` | 手动维护的文章直链数组。从公众号文章页复制 `https://mp.weixin.qq.com/s/...` 贴进去即可 |
| `auto_discover` | 是否尝试解析合集/专辑页 |
| `albums[]` | 合集参数数组（`album_id` / `label` / `count`）；只覆盖被合集收录的文章，**不能保证覆盖全号** |
| `max_items` | 栏目展示条数（默认 7）；按发布时间倒序，超出部分从旧到新丢弃 |

以后加新文章：把链接追加到 `links` → 跑一次 `python fetch_news.py`（或等下一次 8:50 / 30 分钟抓取）→ 提交推送，页面自动出现。抓取失败、链接失效、反爬都会在栏目内标注原因，不使用其他券商或公众号内容顶替。

**筛选口径与能力边界**：栏目按发布时间倒序取**最新 `max_items` 篇（默认 7 篇）**，不限日期；日期跨度较大时每篇照常显示发布日期，页头同时显示「日期跨度 X ~ Y」，避免把旧文误认为近一周内容。实测各条自动发现路径：

| 路径 | 实测结果 |
| --- | --- |
| 搜狗微信按号检索（桌面 UA） | 302 跳转到 `antispider/?antip=wx_sh2` 验证码页，无结果块 |
| 搜狗微信按号检索（移动 UA） | 能解析出结果块和公众号名，但该号索引停在 2020-2024 年，**没有近一周文章**；加 `tsn` 时间筛选后返回 3813B 空壳页 |
| 公众号历史页 `profile_ext` | 返回微信验证页（需客户端登录/令牌），无法直接抓 |
| 合集总目录 `getalbumlist` | 返回 `{"ret":-3,"errmsg":"no session"}`，需要登录态 |
| 文章页合集参数 | 只能解析到该文章所属的单个合集；从合集文章页继续挖掘，共找到 2 个合集（小鹏系列、2024 汽车出海系列），均无近一周新文章 |
| 文章页内链 | 仅有一条 2020 年的“名誉保护投诉指引”，非该号文章，无法滚雪球 |
| 手动链接清单 | **可用**，支持一次贴多篇，按发布时间倒序进入最新 7 篇 |

因此，若要保证「近一周全部文章」，需要在 `links` 里补齐该周文章直链（白名单条目与「汽车琰究」文章栏都支持），或接入 RSS 中转（Wechat2RSS 私有部署需付费订阅、自建服务器并完成微信/微信读书授权；其免费公共清单不含「汽车琰究」。RSSHub 的公众号路由依赖第三方服务，自身不能直接抓）。

### 段子内容维护（近期段子板块下方）

段子**不自动抓取、不写入任何示例占位内容**，只来自用户手动提供：

- 存放位置：`data.json` → `boards.jokes.items`（数组）；
- 单条字段：`title`（必填，段子正文或标题）、`summary`（可选，补充说明）、`source`（可选，如「手动录入」）、`published`（可选，ISO 时间，如 `2026-11-19T10:00:00+08:00`，用于按时间倒序）；
- 写入后运行 `python fetch_news.py --sync-only`（不联网，只把 `data.json` 重新生成到 `data.js`），再提交推送；或等下一次 8:50 / 30 分钟抓取，脚本会保留已有段子原样不动；
- 一条段子都没有时，板块标题、汽车琰究栏目和板块结构都保留，下方显示「暂无段子，可随时补充」，不会留大片空白，也不会出现假内容。

## 上市公司白名单

`fetch_news.py` 中的 `COMPANY_CHAIN` 是受影响上市公司白名单，共 155 家（151 家 A 股 + 4 家港股：优必选、越疆、地平线机器人-W、极智嘉-W），覆盖 17 个环节：本体 15、减速器 12、伺服/电机 15、丝杠 11、轴承 7、灵巧手 1、执行器 2、传感器 12、电子皮肤 3、控制器 7、机器视觉 15、软件/具身智能 8、结构件 13、连接器 5、材料 12、热管理 3、应用场景 14。名单不含 ETF、指数基金、LOF、债券等非个股，也不含 300024（机器人）；全部 155 只均通过真实行情接口逐个核验（腾讯 `smartbox` 检索证券类型，`qt.gtimg.cn` / 港股 `hk` 行情比对名称；北交所 920593 直接按 `bj` 前缀行情核验），类型不是个股或名称对不上的不进名单。

- DeepSeek 只能从该白名单选公司，且 `code + name` 必须完全一致，否则该条直接丢弃；
- 规则模式按新闻命中的产业链环节匹配，每个环节最多取 3 家，最多 10 家；不足 8 家时在同环节补可比公司，保证名单覆盖面；日报仍输出 4–10 家，不因白名单扩大而变成长名单；
- 白名单同时包含直接竞争对手（埃斯顿、新时达、埃夫特等本体厂商）与间接受益方（磁材、结构件、电子皮肤、连接器、物流自动化等）；
- 拿不准的环节宁可不列，页面不会展示白名单之外的公司。

## 板块内产业链环节分组

抓取时为每条新闻计算一个主环节（`segment` 字段），按标题+摘要的关键词加权判定，顺序即同分优先级：大模型与算法、感知与传感器、执行器与关节、减速器与传动、伺服与电机、材料与结构件、量产与供应链、融资与政策、落地应用与场景、本体与整机；无任何关键词命中的归入「其他」，不硬塞。

- 每个板块（国内 / 海外 / 大厂）的筛选区新增一排环节按钮，按钮上的数字是当前搜索/时间/大厂筛选后的条数；
- 点选环节后列表即时过滤，与关键词搜索、时间范围、公司筛选叠加生效；「近期段子」不展示环节按钮；
- 有环节筛选时板块标题行显示「筛选后 / 总数 条」；切板块或切往期归档会重置筛选；
- 往期归档若没有 `segment` 字段，页面自动隐藏该排按钮，不影响旧数据浏览。

## 信息核对

每条资讯底部列出该事件的来源清单：同一事件在 **≥2 家独立站点（按域名判定）** 出现时标绿色「✓ 已核」；单家报道的条目照常展示，只是不加徽标。

- 来源名可点击，直接打开对应原文；
- 核对结果只来自本轮真实抓到的条目，抓不到第二家就不打「已核」标，不会编造「已核」；
- `data.json` 中每条记录带 `verify` 字段（`level: cross/single`、`count`、`sources[]`）。

## 文件说明

| 文件 | 作用 |
| --- | --- |
| `index.html` | 机构周报 / 日报看板入口，无外部依赖，双击可用；右上角「🎨 科技画报」跳转 `posters.html` |
| `posters.html` | 科技画报画廊：每日/每周切换、往期浏览、查看大图、保存图片 |
| `make_posters.py` | 海报生成器：读取 `data.json` / `archive/`，输出每日/每周 3 张图与 `manifest` |
| `posters/` | 已生成海报（`daily/YYYY-MM-DD/`、`weekly/YYYY-Www/`、`manifest.json`、`manifest.js`） |
| `fetch_news.py` | 抓取 + 候选池 + 日报生成（规则 / DeepSeek）+ 自定义信源合规审查 + 归档 |
| `data.json` | 最新一期完整数据：`report`（日报）+ `boards`（分类详表）+ `source_report`（通道状态） |
| `data.js` | `data.json` 的内嵌副本 + 归档索引，供 `file://` 双击打开时使用 |
| `archive/YYYY-MM-DD.json` | 往期日报快照（完整数据） |
| `archive/index.json` | 归档索引（日期、期号、主线、板块条数） |
| `config.json` | 抓取间隔、条数、翻译开关、DeepSeek 开关 |
| `custom_sources.json` | 网页端添加的自定义信源（RSS / 站点 / 文章 / 公众号），带合规审查 |
| `wechat_sources.json` | 微信公众号白名单（号名称 / 类型 / 认证状态 / 收录理由 / 抓取状态） |
| `wechat_articles.json` | 「汽车琰究」文章栏配置（手动直链清单 + 合集自动发现 + 展示条数） |
| `check_llm.py` | DeepSeek 连通性自检（读环境变量，不写文件、不打印完整 key） |
| `translate_cache.json` | 英文翻译缓存（本地运行加速，不提交仓库） |
| `daemon.log` | 常驻模式日志（运行后生成，不提交） |
| `deploy_github.sh` / `deploy_github.ps1` | 一键推送 GitHub 脚本；默认仓库地址需换成新仓库 |
| `update.ps1` | 一键 commit + push（Windows） |
| `.github/workflows/deploy.yml` | push 到 main 后发布 Pages（含 `posters/`） |
| `.github/workflows/fetch.yml` | 每 30 分钟抓取 → 提交 → 发布（9:00 那轮跳过，沿用最近海报） |
| `.github/workflows/morning.yml` | 每天 UTC 00:50（北京 08:50）全量抓取 → 提交 → 发布 |
| `.github/workflows/daily.yml` | 每天 UTC 01:00（北京 09:00）生成正式日报 → 海报 → 归档 → 发布 |

## 免责声明

页面页脚当前为通用占位表述：「本资料仅供交流参考，不构成投资建议」。该文字可由使用方替换为机构正式合规模板，直接修改 `index.html` 页脚 `.disclaimer` 区块即可；本仓库不包含任何机构正式合规条款。

## 已知限制

1. **微信公众号抓取不稳定**：通过搜狗微信检索抓取会触发反爬验证或返回空结果；白名单中的号若抓取失败、无更新或认证状态未核验，会在 `data.json.wechat.accounts` 与页脚「抓取状态」中如实标记，不用其他来源顶替、不伪造内容。公众号文章的实际可抓取性取决于微信/搜狗策略，可能需要人工补充。
2. **Google News 链接为跳转地址**：v5 新增的 Google News 矩阵用于补位与兜底，RSS 里的链接可能是 `news.google.com` 跳转；脚本优先解析原始来源，解析不到时保留跳转链接并如实标注来源。
3. **部分站点反爬**：如 36氪、虎嗅、机器之心、界面、Robotics 24/7、Meta AI Blog 等可能 403/404/限流，脚本如实记录失败，不造假。
4. **翻译**：英文条目的中文标题/摘要调用 Google 翻译公开接口，机翻可能有偏差，页面保留英文原标题便于核对；接口不可用时保留英文原文。
5. **信息核对的边界**：只做「多家独立站点是否报道同一事件」的交叉印证，不等于事实核查；转载、通稿会被当作多来源，标题聚类也可能漏配，判断真伪仍需点开原文。
6. **规则式影响判断**：无 key 时「影响判断」是按事件类型生成的通用口径，不是针对具体公司的深度分析，页面会标明「规则口径」。
