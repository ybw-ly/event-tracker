# 经纬 · Event Tracker

> **2026-12-20 六站更新**　[本机入口](http://127.0.0.1:8770/) · [逐源审计](../deliverables/intel-suite-20261220/report.html) · [界面预览](../deliverables/intel-suite-20261220/preview.html)
>
> 配置 206 个来源，启用 205 个。本轮新增 7 个，包括Supply Chain Dive、Container News、Trucking Dive、Marine Insight · Shipping News、Via Satellite、Serious Fraud Office · News、New Zealand Police · News。美国司法部与英国国家打击犯罪局沿用原编号，改用机构直接发布的内容。保留原有事件分类及关联规则。
>
> 默认使用浅色报刊版式，可在页首切换深色。选择「信源体检」查看本站最近采集状态，按异常、新增、变更或停用筛选。文末旧版实测数字仅对应各自的测试时间。[界面维护说明](../tools/intel-suite/README.md)

> 追踪 **战争 / 犯罪 / 组织犯罪 / 物流 / 先进设备开发进展** 的本地事件情报工作台。
>
> 不是“又一个新闻列表”：它把多源信号归一成**结构化事件**，挂到**实体**上，按**专题**聚合，并用**独立信源结构**给出证据等级。

| 时间线 | 地图 |
|---|---|
| ![时间线](docs/screenshot-main.png) | ![地图](docs/screenshot-map.png) |

| 事件详情 / 证据链 |
|---|
| ![证据链](docs/screenshot-detail.png) |

---

## 1. 它现在能做什么

- **六领域分类**：67 种事件类型，覆盖战争、犯罪、组织犯罪、物流、先进设备、选举与政治进程（2026-11-26 新增，追踪未来一年的各国大选与公投）。
- **多源采集**覆盖 192 个媒体与机构订阅（42 个直接订阅、150 个限定检索）和 13 个启用的专用接口。另保留 1 个停用的 Reddit 入口。原始信号通过分类规则后才会关联到事件。
- **事件化**：每条事件包含时间、地点、类型、行为体、目标、量化指标、状态和证据链。
- **实体抽取**：19 语种国家/城市/人物/组织词典 + 装备型号库（T-90M、HIMARS、F-35、Shahed、DF-41 等）+ 船舶/IMO/MMSI 规则。
- **去重与聚类**：确定性指纹精确去重；同地点/同类型/时间窗内的标题相似事件自动合并。
- **交叉统计验证**：统计独立信源、信源国家、原始语种、媒体/社交信号、同稿转载折叠、官方/数据集属性；输出“强证据 / 中等证据 / 单一来源 / 官方来源 / 数据集来源 / 仅社交媒体”等级。
- **专题汇总**：主视图按大标签汇总，每个专题只展示「最新 3 条 + 最重要 3 条」，其余折叠；可展开或切到时间线看全部。
- **多语言搜索**：输入中文、英文或阿拉伯文关键词，自动扩展到同义概念、Taxonomy 事件类型和地名别名；同时检索结构化事件与未归入事件的原始信号，标题命中优先于正文。
- **按条翻译 + 浏览时自动翻译**：与新闻脉冲共用一套翻译后端——手动点某条或顶部「自动翻译」开关都走本工具 /api/translate，服务端自动优先代理新闻脉冲（其免费接口链 + SQLite 缓存，同段文本两个工具只翻一次）；新闻脉冲不在跑时依次回退 Google 网页翻译、Apertium（仅支持的语言对）、本地 Ollama、MyMemory，结果在本工具同样缓存。点某条的「翻译」只译该条，不批量翻译。
- **GDELT 数据质量提示**：所有 GDELT 来源事件显示「GDELT 机器编码」标记；详情页自动抓取原文标题/首段做对照，避免把机器 actor 当成确认事实。
- **专题看板（37 个，分标签页）**：左侧「追踪专题」按类目分标签——**冲突·对峙**（俄乌、中东、苏丹、缅甸、刚果（金）M23、海地、萨赫勒、美伊以霍尔木兹、埃塞俄比亚、索马里青年党、阿巴边境、台海、南海、委内瑞拉、红海、全球其他）、**大选·政治**（16 个：厄瓜多尔 2026-11-29 → 法国 2027-04-18 → 芬兰 → 墨西哥中期 → 危地马拉 → 蒙古 → 肯尼亚 → 安哥拉 → 斯洛伐克 → 阿根廷 → 瑞士 → 斯洛文尼亚 → 波兰 → 印度 → 尼日利亚 2027-01-16 → 总览）、**犯罪·治安**、**物流·航运**、**装备·科技**，可自建。
- **时间线 + 世界地图 + 事件详情 + 实体档案 + CSV 导出**；地图支持可切换优质底图（CARTO 暗色 / Esri 卫星影像 / OSM 路网 / OpenTopoMap 地形 / 无网矢量），可拖拽、缩放，右下角标注来源版权，右上角内置 9 个深度分析用的外部开源地图直达链接（ISW 战况图、DeepState战线图、LiveUAMap、ACLED、OCHA HDX、ReliefWeb、PortWatch、GDELT、SeaLight）。
- **零第三方依赖**：Python 标准库 + SQLite + 原生 JS，无 npm、无构建、无 Elasticsearch。

---

## 2. 快速开始

### 环境

- Python **3.10+**（开发/测试用 3.12）
- 无需 `pip install`
- 首次启动需要网络访问 RSS/API

### Windows

```bat
run.bat
```

或：

```powershell
python server\app.py
```

### macOS / Linux

```sh
./run.sh
```

打开 <http://127.0.0.1:8770>。

首次启动会在后台抓取全部启用源，已有 205 个启用源，默认 5 并发，耗时随响应速度变化；页面会先显示已有数据，完成后自动/手动刷新。

### 常用参数

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `HOST` | `127.0.0.1` | 监听地址 |
| `PORT` | `8770` | 端口；被占用时自动尝试 8771–8784 |
| `EVENT_DB` | `data/events.db` | SQLite 路径 |
| `EVENT_NO_FETCH` | 空 | 设为 `1` 关闭后台抓取（只读演示） |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | 本地翻译服务 |
| `OLLAMA_MODEL` | `qwen3-vl:8b-instruct` | 本地翻译模型；失败时尝试 `qwen3-vl:8b` |
| `OLLAMA_TIMEOUT` | `12` | 单次本地翻译超时秒数；超时后进入冷却并回退 |
| `MYMEMORY_TIMEOUT` | `12` | MyMemory 请求超时秒数 |
| `GOOGLE_WEB_TRANSLATE_ENDPOINT` / `GOOGLE_WEB_TRANSLATE_TIMEOUT` | Google `translate_a/single` / `10` | 免 Key 的非正式 Google 网页翻译端点与超时 |
| `APERTIUM_TRANSLATE_ENDPOINT` / `APERTIUM_TRANSLATE_TIMEOUT` | `https://apertium.org/apy` / `10` | 免 Key 的 Apertium 端点与超时；仅支持部分语言对 |
| `GOOGLE_WEB_TRANSLATE_ENABLED` / `APERTIUM_TRANSLATE_ENABLED` | `1` / `1` | 设为 `0` 可从自动链禁用对应云端通道 |
| `OLLAMA_COOLDOWN` | `600` | 本地模型超时后的冷却秒数，冷却期内跳过 Ollama |
| `TRANSLATE_PROVIDER` | `auto` | `auto` / `news` / `google_web` / `apertium` / `ollama` / `mymemory` |
| `TRANSLATE_FALLBACK` | `1` | 设为 `0` 关闭最终 MyMemory 兜底；完全本地请选 `TRANSLATE_PROVIDER=ollama` |

```sh
# 只读启动，不联网
EVENT_NO_FETCH=1 python server/app.py
```

---

## 3. 数据源

| 源 | 类型 | 频率 | 认证 | 说明 |
|---|---|---|---|---|
| **GDELT 2.0** | 事件流 | 15 分钟 | 无 | 读取 `lastupdate.txt` 指向的 `.export.CSV.zip`；只保留 root event，按 CAMEO 映射，聚焦 40 个冲突国家 |
| **IMF PortWatch** | 数据集 | 每周 | 无 | 24 个咽喉要道的通航量/载重吨；7 日窗口 vs 28 日基线，阈值 25% |
| **UK Police** | 数据集 | 每日 | 无 | 伦敦/曼彻斯特/伯明翰/卡迪夫 的公开犯罪数据（OGL），映射为袭击/抢劫/贩运等事件 |
| **专业媒体 RSS/Atom** | 新闻 | 45–180 分钟 | 无 | `config/feeds.json` 的 33 个直连源：防务（Defense News、Breaking Defense、TWZ、Naval News）、调查/组织犯罪（OCCRP、GI-TOC、Bellingcat、C4ADS）、航运物流（gCaptain、Splash247、Loadstar、FreightWaves）、半导体/航天（IEEE Spectrum、SemiEngineering、EE Times、SpaceNews 走 Google News） |
| **Google News `site:`** | 新闻（聚合） | 90–180 分钟 | 无 | 116 个无稳定 RSS 的专业媒体（含 InSight Crime、Janes、Lloyd’s List、TradeWinds、SIPRI 等），按 `site:outlet.com` 限定；聚合器只作传输层，`<source>` 中的原媒体才是 publisher。覆盖英语、中文（简/繁）、日文、韩文、阿拉伯文、波斯文、俄文、乌克兰文、希伯来文、土耳其文、德文、法文、意大利文、波兰文、西班牙文、葡萄牙文 |
| **Telegram** | 社交 | 30–60 分钟 | 无 | `t.me/s/<channel>` 公开预览页：Rybar、Intel Slava、NEXTA、Bellingcat |
| **Mastodon** | 社交 | 30–60 分钟 | 无 | 公开标签时间线：#ukraine、#osint、#sanctions、#logistics、#redsea |
| **Reddit** | 社交 | 60 分钟 | 无 | r/UkrainianConflict RSS |
| **X · Polymarket** | 社交 | 15 分钟 | 无（FxTwitter 公共桥接） | @Polymarket 的公开时间线，抓最近 40 条原创/引用，默认跳过回复和转推；作为预测市场视角的突发新闻线索 |

> 社媒只作为“信号”，不计入独立确认；只有媒体/官方/数据集来源才进入交叉统计的“独立信源”计数。
>
> X/Polymarket 通过第三方 FxTwitter 公共接口读取，不是 X 官方 API；可能限流或随上游改版失效，健康度面板会标红。
>
>
> **信源政策：只保留专业媒体。** 综合国际媒体（BBC World、NYT World、Guardian、CNN、Al Jazeera、France 24、DW、Reuters 等）全部移除；保留的是防务/安全、航运/物流、调查/组织犯罪、半导体/航天/装备等条线媒体，以及各语言、各地区的本地条线媒体（2026-11-26 起新增选举条线与冲突区域专业媒体）。当前 192 个订阅按领域分布为战争 82、先进设备 32、组织犯罪 27、物流 20、犯罪 8、选举 23。对仍保留的全国性媒体，Google News 查询会在 `site:` 后追加版块关键词（如 `军事`、`防衛`、`국방`、`defense`、`savunma`），只取该条线内容，不抓整份报纸。

### 添加 / 修改源

- 媒体目录由 `scripts/gen_feeds.py` 生成；改完运行 `python scripts/gen_feeds.py`，再 `python scripts/check_feeds.py` 检查全部 URL。
- 个别源可编辑 `config/feeds.json`，或放到 `config/sources.json` 的 `extra_feeds`（目前只保留 Reddit 社媒源）。
- 社媒/数据集：编辑 `config/sources.json` 的 `sources`。
- 重启服务，或在 UI 点「同步」。
- 如果整批替换信源（例如从综合媒体切到专业媒体），先停服并备份 `data/events.db*`，再删除数据库文件后重启，避免旧信源事件继续留在库里。本次切换前的旧库已备份在 `data/backup-general-media-20261023/`。

---

## 4. 领域分类法

分类法在 `config/domains.json`（由 `scripts/gen_domains.py` 生成后手工扩展 elections 域），共 **6 个领域、67 种事件类型**。

| 领域 | 代表事件类型 |
|---|---|
| **战争** | 空袭/打击、交火、控制区变化、停火、动员、军售/军援、装备损失、伤亡、流离失所、基础设施破坏、大规模暴力、胁迫、抗议、外交施压 |
| **犯罪** | 凶杀、绑架、敲诈、贩运、查获、逮捕、腐败、诈骗、抢劫、团伙火并 |
| **组织犯罪** | 犯罪市场、走私路线、枢纽、资金流、制裁、起诉、网络变化、保护伞、海上走私 |
| **物流** | 港口异常、咽喉中断、船舶异常、航班异常、贸易流变化、基础设施中断、受制裁资产、供应短缺、罢工 |
| **先进设备** | 专利、论文、招标、合同授标、原型、试验、量产、部署、出口管制、供应链变化、设施建设 |

### 分类精度保护

- 标题权重 ×2.2，正文 ×1.0；多词短语加分，短词降权。
- **领域上下文门槛**：`protest`、`indictment`、`other` 等歧义类型必须出现该领域的上下文词，否则丢弃。
  例如 “housing battle lines” 不会变成战争事件，“abortion protest” 不会变成战争抗议。
- **组织犯罪高精度门槛**：必须出现 cartel/mafia/gang/smuggling/trafficking/洗钱/走私 等强上下文，否则不进入组织犯罪。
- 社媒的 `other` 事件要求更高分数；摘要/日报类帖子会被跳过。

---

## 5. 交叉统计验证

每条事件都计算：

| 指标 | 含义 |
|---|---|
| `independent_sources` | 独立信源数；同一标题被多家转载只算 1 个 |
| `media_signals` | 媒体/官方/数据集信号数 |
| `social_signals` | 社交媒体信号数（不计入独立确认） |
| `countries` | 信源国家数（仅人类媒体/官方） |
| `languages` | 原始语种数（仅人类媒体/官方） |
| `syndication_collapsed` | 因同稿/转载被折叠的信号数 |
| `official` / `dataset` | 是否含官方/结构化数据集来源 |
| `social_only` | 是否只有社媒信号 |

等级：

- **强证据**：≥3 个独立来源，或 2 个独立来源且跨国家/语种，或 2 个独立来源中含官方来源；跨国家/语种会额外标注“跨 N 国 / M 语种”。
- **中等证据**：≥2 个独立来源。
- **单一来源**：1 个媒体来源。
- **官方来源 / 数据集来源**：只有一个官方或数据集来源。
- **仅社交媒体**：没有媒体/官方/数据集来源。
- **未评级**：没有可用信号。

> 这套指标衡量的是**报道结构**，不是事实核查结论，也不是“可信度分数”。转载、通讯社分发、协同宣传都可能让“多源”看起来比实际更独立。

---

## 6. 架构

```text
config/*.json
   │
   ▼
Connectors ──► signals（原始信号，不可变）
   │              │
   │              ▼
   │         normalize + classify
   │              │
   ▼              ▼
events（结构化事件）──► entities（人物/组织/国家/城市/装备/船舶）
   │              │
   └──────► corroboration（交叉统计）
                  │
                  ▼
        SQLite (WAL) ──► /api/* ──► 原生 JS 前端
```

```text
event-tracker/
├── server/
│   ├── app.py            # HTTP 服务、API、静态文件
│   ├── db.py             # SQLite schema 与查询
│   ├── taxonomy.py       # 六领域分类法（含 elections）、上下文门槛、实体抽取
│   ├── events.py         # 事件构建、指纹、聚类、交叉统计
│   ├── ingest.py         # 源引导、调度、并发抓取
│   ├── fetch.py          # gzip/条件 GET/代理
│   ├── config.py         # 配置加载
│   ├── textutil.py       # 文本/时间/哈希/分词
│   ├── translate.py      # 新闻代理 + Google/Apertium/Ollama/MyMemory 翻译链 + SQLite 缓存
│   ├── article.py        # GDELT 原文标题/首段抓取 + 缓存
│   └── connectors/
│       ├── rss.py        # RSS 2.0 + Atom
│       ├── fxtwitter.py  # X/Twitter 公开时间线（FxTwitter 桥接）
│       ├── gdelt.py      # GDELT 15 分钟 CSV
│       ├── portwatch.py  # IMF PortWatch ArcGIS
│       ├── telegram.py   # t.me/s 公开频道
│       └── mastodon.py   # 公开标签时间线
├── config/
│   ├── domains.json      # 67 种事件类型（生成物 + 2026-11-26 elections 域扩展）
│   ├── sources.json      # 数据集/社媒/额外 RSS
│   ├── feeds.json        # 192 个媒体与机构订阅（直连 + Google News site:/主题）
│   ├── keywords_i18n.json # 德/意/波/土/希/韩 事件类型补充词
│   ├── search_terms.json  # 多语言搜索概念组（沙特/国防部/攻击/阵亡/高层/大楼…）
│   ├── gazetteer.json    # 19 语种国家/城市/人物/组织
│   ├── gazetteer_extra.json # 城市坐标 + 装备型号库
│   ├── countries.json    # 国家元数据/质心
│   └── watchboards.json  # 默认专题
├── web/                  # index.html / app.js / styles.css / 地图
├── tests/test_core.py    # 84 个离线测试
├── data/events.db        # 运行时生成
├── scripts/gen_domains.py
├── scripts/gen_feeds.py / check_feeds.py
├── Dockerfile
├── docker-compose.yml
├── run.bat / run.sh
└── docs/                 # 同类产品调研 + 架构设计
```

---

## 7. API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/events` | 事件查询：`domain/type/hours/country/q/min_confidence/source_type/watchboard/limit/offset` |
| GET | `/api/search` | 多语言搜索：`q/hours/domain/type/country/limit`；返回 `events` + `signals` + 扩展词/概念组 |
| GET | `/api/digest` | 专题汇总：每个专题返回最新 N、最重要 N、其余折叠；参数同事件查询 + `per_topic` |
| GET | `/api/events/{id}` | 事件详情 + 证据链 + 实体 + 同簇成员 |
| GET | `/api/entities` | 实体搜索：`q/type/limit` |
| GET | `/api/entities/{id}` | 实体档案 + 关联事件 |
| GET | `/api/watchboards` | 专题列表 |
| POST | `/api/watchboards` | 创建/更新专题 `{id?, name, domain, definition}` |
| GET | `/api/watchboards/{id}/events` | 专题事件流 |
| POST | `/api/watchboards/{id}/pin` | 置顶事件 `{event_id, pinned}` |
| GET | `/api/sources` | 数据源目录 + 健康度 |
| GET | `/api/stats` | KPI/聚合 |
| GET | `/api/status` | 调度状态 |
| POST | `/api/refresh` | 触发同步 `{source_id?, force}` |
| POST | `/api/translate` | 单条翻译 `{text, target?, source?}` |
| POST | `/api/translate/batch` | 批量翻译 `{items:[{id,text}], target?}`，最多 20 条 |
| GET | `/api/article?url=...` | 抓取并缓存原文标题/首段，用于 GDELT 事件对照 |
| GET | `/api/export.csv` | 按当前筛选导出 CSV |
| GET | `/api/health` | 健康检查 |

示例：

```sh
curl "http://127.0.0.1:8770/api/events?domain=war&hours=168&country=UA&limit=20"
curl "http://127.0.0.1:8770/api/events?watchboard=red-sea-shipping"
curl "http://127.0.0.1:8770/api/export.csv?domain=logistics&hours=720" -o logistics.csv
```

### 7.1 多语言搜索

搜索框输入中文、英文、阿拉伯文等都可以。后端会：

1. 从 `config/search_terms.json` 匹配概念组，例如「沙特」→ `Saudi / السعودية / KSA`，「国防部」→ `Ministry of Defense / وزارة الدفاع`；
2. 用 `config/domains.json` 的事件类型关键词和地名别名继续扩展；
3. 同时检索**结构化事件**和**未归入事件的原始信号**；
4. 标题命中权重远高于正文，避免长文章因为第六段提到关键词而排到前面。

示例：

```bash
curl "http://127.0.0.1:8770/api/search?q=沙特国防部大楼被攻击%20高层阵亡&hours=720&limit=20"
```

返回 `events`、`signals`、扩展后的 `terms` 和命中的概念组 `groups`。网页端会把命中的原始信号直接列在事件下面，可点「打开原文」。

### 7.2 按条翻译

- **顺序**：新闻脉冲免费代理 → Google 网页翻译（免 Key、非正式接口）→ Apertium（仅支持的语言对）→ 本地 Ollama → MyMemory 公共接口。
- **缓存**：按「源语言 + 目标语言 + 原文哈希」存 SQLite `translations` 表，重复查看零请求。
- **前端**：**只翻译你点的那一条**——每张事件卡片/汇总卡片都有「翻译」按钮，详情面板也可单独翻译；译后中文在上、原文在下，不做全量自动翻译。
- **不会卡住**：点击后显示「翻译中…」；前端 30 秒无响应自动中止并保留原文。后端启动时用 2-token 探针检查本地模型，超时/不可用会冷却 10 分钟并跳过 Ollama，继续使用其他免费通道，避免每次点击都等本地模型。
- **批量接口**：`/api/translate/batch` 仍保留，供脚本/集成使用，界面默认不调用。
- **本地优先**：

  ```sh
  ollama serve
  ollama pull qwen3-vl:8b-instruct
  ```

- **完全不出本机**：

  ```sh
  TRANSLATE_PROVIDER=ollama TRANSLATE_FALLBACK=0 python server/app.py
  ```

- **隐私提示**：自动链会把公开新闻标题/摘要发给新闻脉冲所使用的云端通道；新闻脉冲离线时还可能直接发送给 Google、Apertium 或 MyMemory。不希望这样就用上面的本地模式。

### 7.3 GDELT 事件核对

- 事件卡片、汇总卡片、详情页都会给 GDELT 来源事件加 **「GDELT 机器编码」** 标记。
- 详情页的「原文对照」会抓取来源 URL 的 `<title>`、meta description/首段，显示：
  - GDELT 摘要（机器编码）
  - 原文标题
  - 原文首段
  - 打开原文链接
- 抓取结果缓存 **7 天**，失败缓存 **1 小时**；只对 GDELT 事件按需抓取，不遍历 RSS。
- 原因：GDELT 的 actor/country 抽取会误判（例如把「印度游艇」识别成 `CHINA`），所以 `A → B` 只能当线索，不能当确认事实。

---

## 8. 测试

```sh
python -m unittest discover -s tests -v
```

当前：**84 tests, OK**。覆盖：

- 六领域分类 + 假阳性拒绝（housing battle lines / abortion protest / Tibet earthquake / NCA bomber / IEA weapon）
- 多语言分类补充：德/意/波/土/希/韩 标题→事件类型；希伯来语港口拥堵、韩语装备原型等
- 信源目录政策：149 个媒体源、ID 唯一、无综合国际媒体、Google News 仅限 `site:` 查询
- 官方来源 tier（`official`）与信号元数据刷新
- 事件指纹稳定性、URL 规范化、RFC822/ISO/GDELT 时间解析
- 国家/城市/人物/装备/船舶实体抽取
- RSS 2.0 / Atom / Telegram / Mastodon 解析
- GDELT TSV→事件映射、国家聚焦过滤
- PortWatch 异常检测（下降 50%、零值不报事件）
- 交叉统计：强/中/单一/仅社交/同稿折叠/数据集不充作人类确认
- 翻译：Ollama 超时冷却、启动探针、MyMemory 回退、SQLite 缓存命中、中文直通、未翻译结果拒绝
- 专题汇总：最新/最重要/折叠计数、重要度排序、专题范围过滤
- 原文对照：标题/首段提取、meta 回退、内网 URL 拒绝、抓取缓存
- SQLite 写入、幂等重入、聚类、专题查询

---

## 9. 部署

### 本机 / NAS

```sh
python server/app.py
```

默认只监听 `127.0.0.1`。数据在 `data/events.db`，备份这个文件即可（建议同时备份 `-wal`/`-shm`，或先停服务）。

### Docker

```sh
docker compose up -d --build
```

打开 <http://127.0.0.1:8770>。`./data` 挂载持久化，`./config` 只读挂载。

### 公网


---

## 10. 已知限制

- **分类是关键词 + 上下文门槛**，不是语义模型；多语言覆盖有限，漏判/误判仍会有。
- **GDELT 的 actor 抽取噪声较大**；已用 root event、国家聚焦、泛化角色过滤、提及数阈值降低噪声，但不能保证每条都精确。
- **事件聚类基于标题 token 相似度 + 时间/地点/类型**，会漏掉改写较大的报道，也可能把同一事件的持续报道合并得偏宽。
- **社媒覆盖依赖公开页面**；X/Twitter 通过 FxTwitter 第三方公共桥接接入，不是官方 API，可能限流或失效；Telegram 只读公开预览页。
- **个别 RSS 源声明错误编码**，历史数据可能出现 `ï¿½` 替换字符；新抓取已优先按 UTF-8 解码。
- **源可用性会波动**：SpaceNews、InSight Crime 等可能返回 403；健康度面板会标红，不影响其它源。
- **PortWatch 是 AIS 衍生估计**，有覆盖盲区和周更延迟；不等于实时航运。
- **交叉统计不是事实核查**；转载/通讯社/协同宣传会造成“伪多源”。
- **MyMemory 翻译偏直译**，专有名词和短语可能不准；启动本地 Ollama 后质量更好，且文本不出本机。
- **只存标题/摘要/必要引用**，不抓全文再分发；原文版权归各媒体。
- **无登录/权限**；默认本机。

---

## 11. 数据与合规

- ACLED、SIPRI、OpenSanctions 等未直接接入；如后续接入，需遵守其商业/再分发许可。
- GDELT、PortWatch 开放数据需署名。
- 社媒仅归档公开内容；归档 ≠ 验证。
- 犯罪/组织犯罪领域涉及个人数据，默认最小化；生产使用需设置保留期和访问控制。
- 翻译默认链会把公开新闻标题/摘要发给 Google、Apertium 或 MyMemory 等第三方；敏感内容请用 `TRANSLATE_PROVIDER=ollama` 强制完全本地翻译。

---

## 12. 调研文档

- [`docs/01-opensource-survey.md`](docs/01-opensource-survey.md) — GDELT/UCDP/ACLED/Taranis/OpenCTI/OpenSanctions/Aleph/Ushahidi/PortWatch/Oryx/SIPRI 等同类产品的数据模型、部署栈、资源开销与许可。
- [`docs/02-architecture.md`](docs/02-architecture.md) — 事件模型、SQLite DDL、五领域分类法、连接器规范、交叉统计公式、P0/P1/P2 路线。

## License

代码 MIT。新闻元数据、图片、数据集版权归原来源所有。
