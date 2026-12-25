# 同类开源产品与部署方式调研

> 调研时间：2026-10-23。版本、资源数字与许可条款会变，落地前以官方文档为准。
>
> 目标不是列一个“Awesome List”，而是回答三个工程问题：
> 1. 它的**数据模型**长什么样？
> 2. 它的**部署形态**需要多少台机器、多少内存、几个服务？
> 3. 哪些设计能直接借，哪些是个人/小团队应该避开的坑？

---

## 0. 结论先行

### 0.1 六种部署形态

| 形态 | 代表 | 服务数 | 典型资源 | 适合谁 | 代价 |
|---|---|---:|---|---|---|
| **单进程 + 嵌入式库** | 本项目 `global-news-timeline`、新闻聚合小工具 | 1 | 100–500 MB RAM，SQLite 几百 MB | 个人、本机、NAS | 并发弱，只适合单机 |
| **轻量自托管** | Ushahidi、Taranis AI | 3–10 个容器 | 2–8 GB RAM | 小团队、编辑部 | 要维护 Postgres/Redis |
| **重型自托管平台** | OpenCTI、Aleph | 10–25 个容器 | 8–32 GB RAM，ES 占大头 | 安全团队、调查机构 | 运维复杂，升级成本高 |
| **云数据仓库 / 公共数据集** | GDELT on BigQuery、PortWatch ArcGIS | 0（自建侧） | 按查询计费 | 分析型用户 | 依赖云、查询成本 |
| **边缘采集 + 静态站** | news-globe | 1 个采集器 + CDN | 极小 | 只读大流量 | 无交互写入 |
| **SaaS** | Ushahidi 托管版、ACLED、Janes | 0 | 订阅费 | 无运维能力 | 数据出境、许可限制 |

### 0.2 对本项目的三条硬结论

1. **事件层不要自建全球流水线。** GDELT 已经做到 15 分钟级、65 种语言、CAMEO 编码；UCDP/ACLED 已经做完人工编码。我们自建一套全球 NLP 事件抽取，质量和成本都不可能超过它们。
2. **我们真正要建的是“事件层 + 实体层 + 专题层”。** 即：把多源信号归一成事件，把事件挂到人物/组织/船舶/港口/型号上，再按用户定义的专题聚合、打分、告警。
3. **部署从单进程 SQLite 起步。** Elasticsearch + RabbitMQ + MinIO + 多 worker 的架构是为“多用户、全文检索、海量文档”准备的；个人阶段上这套，维护成本远大于收益。

---

## 1. 事件数据源：它们怎么生产事件

### 1.1 GDELT 2.0 —— 行星级事件流

**它是什么**

- 全球新闻事件数据库，采用 CAMEO 的**二元事件格式**（Actor1 对 Actor2 做了什么），带 Goldstein 冲突强度分、地理编码、65 种语言的实时机器翻译。
- 三张核心表：`events`（事件）、`eventmentions`（每一次媒体报道提及）、`gkg`（Global Knowledge Graph，主题/人物/组织/情绪/引语等）。
- **每 15 分钟更新**。

**怎么部署 / 怎么消费**

- GDELT 自己运行全球流水线，使用者**不部署流水线**。
- 两条消费路径：
  1. **Google BigQuery 公共数据集**：`gdelt-bq.gdeltv2.events`、`eventmentions`、`gkg`，可实时 SQL 查询、导出、建模。
  2. **CSV 文件**：`data.gdeltproject.org/events/` 按天提供 `.export.CSV.zip`，2026 年单日压缩包约 **4–8 MB**；`GDELT.MASTERREDUCEDV2.1979-2013.zip` 约 **1.1 GB**。
- 官方明确说：2015 年 GKG 单年就超过 **2.5 TB**，本地电脑很难直接处理全量，所以主推 BigQuery。

**可借鉴**

- **事件与提及分离**：一个事件可以有一百篇报道，`mentions` 表记录每家媒体、发布时间、在文章中的位置、置信度。这正是“事件 ≠ 文章”的标准做法。
- **Confidence 字段**：允许按置信度过滤“最早的风声”还是“高置信的大事件”。
- **事件 ID 稳定**：`GLOBALEVENTID` 可被下游引用。
- **不要自己重做全球抓取 + 翻译 + 编码**，直接把它当上游。

**局限**

- CAMEO 编码对“组织犯罪”“物流”“装备研发”这类细分领域不够用，需要自己的分类法。
- 事件的地理位置是“估计”，不是精确坐标；同一事件可能重复。
- 全量数据在 BigQuery，离线/无云环境要自己裁剪。

---

### 1.2 UCDP GED —— 学术级冲突事件

**它是什么**

- 瑞典乌普萨拉大学 UCDP 的**地理参考事件数据集**（Georeferenced Event Dataset），是冲突研究里最常被引用的权威数据之一。
- 每个事件包含：冲突双方、暴力类型（国家间/非国家/单边）、日期、地点、死亡人数（最好估计/低/高）、信息来源。
- 当前版本 **GED 26.1**；API 示例返回 **417,968** 条事件。
- 另有 Candidate GED：月度版 `26.0.9`、季度版 `26.01.26.09`，用于更快看到新事件。
- 年度数据集还包括：UCDP/PRIO Armed Conflict、Dyadic、Non-State、One-Sided Violence、Battle-Related Deaths、Organized Violence Country-Year。

**怎么部署 / 怎么消费**

- **RESTful JSON API**：`https://ucdpapi.pcr.uu.se/api/gedevents/26.1?pagesize=100`
- **需要 token**：发邮件给维护者申请，请求头 `x-ucdp-access-token`。
- **必须带版本号**；官方承诺同一 URL 永远返回同一版本的数据，便于复现研究。
- 强制分页；响应里带 `TotalCount`、`TotalPages`、`NextPageUrl`。

**可借鉴**

- **版本化数据集**：`/gedevents/26.1` 这种 URL 设计，比“最新版覆盖旧版”更适合做证据链。
- **Candidate vs Final 双轨**：先用 candidate 快速发现，再用 final 校正。我们的系统也应该有“临时事件”和“已确认事件”两种状态。
- **每个事件带 source_article 原文引用**，可追溯。
- **死亡人数给区间**，不假装精确。

**局限**

- 更新慢（年度正式版），不适合实时追踪。
- 只覆盖“有组织暴力”，不覆盖普通犯罪、物流、装备研发。
- token 申请有门槛。

---

### 1.3 ACLED —— 政治暴力与抗议

**它是什么**

- Armed Conflict Location & Event Data Project，覆盖政治暴力、抗议、镇压等事件，按周更新（官方通常周二发布）。
- 事件编码包含事件类型、参与者、地点、死亡数、来源、笔记。
- 有 Codebook 和详细的编码规则。

**怎么部署 / 怎么消费**

- API：`https://acleddata.com/api/acled/read`
- 需要注册 myACLED 账号。
- 两种认证：
  - Cookie（浏览器/Postman）
  - **OAuth**：`POST https://acleddata.com/oauth/token`，`grant_type=password`、`client_id=acled`、`scope=authenticated`；access token 24 小时，refresh token 14 天。
- **商业使用需要授权**；学术/非商业通常免费。

**可借鉴**

- **OAuth + 短期 token + refresh** 是数据源接入的标准模式，连接器要能自动刷新。
- **周更 + 修订**：事件数据不是一次写死，后续会回填/修订，所以要有 `dataset_version` 和 `revision` 概念。
- **事件类型 + 参与者 + 地点 + 死亡数** 是冲突事件的通用最小字段集。

**局限**

- 许可限制：不能把 ACLED 数据当作自有数据再分发。
- 周更，不适合分钟级告警。

---

## 2. 情报平台：它们怎么部署

### 2.1 Taranis AI —— 最接近“新闻 OSINT 工作台”的开源项目

**它是什么**

- 面向新闻/OSINT 的采集、分析、报告平台。核心能力：源管理、定时采集、NLP 处理（NER、聚类、摘要、情感）、报告/简报、LLM bot。
- 由 SK-CERT / 奥地利背景团队维护，设计目标就是情报分析员日常使用。

**部署栈（docker compose）**

从官方 `docker/compose.yml` 看，至少这些服务：

| 服务 | 作用 |
|---|---|
| `core` | 主 API（Granian） |
| `frontend` | Web 前端 |
| `collector` | 采集 worker |
| `workers` | Presenters / Publishers / Bots / Connectors / Misc |
| `cron` | 定时任务 |
| `database` | PostgreSQL 18 |
| `redis` | Redis 8，RQ 队列 + 缓存 |
| `centrifugo` | 实时推送（SSE） |
| `llm-inference` | 可选，内置 Gemma 4 E4B GGUF，CPU 推理 |
| `telemetry` | 可选，Grafana + OTel LGTM |

**部署方式**

- 一键脚本：`curl -fsSL https://taranis.ai/install.sh | bash`
- 或 `git clone` 后 `cd docker && cp env.sample .env && docker compose up -d`
- 默认端口 `8080`，默认账号 `user/user`、`admin/admin`，**必须改**。
- 首次启动后到 `/config/sources` 点 “load default sources” 导入默认源。

**资源判断**

- Postgres + Redis + 6 个 Python 服务 + 前端 + Nginx，空载经验值约 **2–4 GB RAM**；开本地 LLM 推理再 +4–8 GB。
- 这是“小团队自托管”的合理上限：比 OpenCTI 轻，但比单进程重得多。

**可借鉴**

- **采集 / 处理 / 发布分离**：collector 只负责抓，workers 只负责处理，cron 只负责调度。这样某个源挂了不会拖垮整个系统。
- **Redis + RQ** 做队列，比 Kafka/RabbitMQ 轻，足够个人/小团队。
- **LLM 是可选增强，不是主路径**：摘要、NER、聚类可以走 LLM，但规则/NLP 管线仍然独立。
- **默认源目录可导入/导出**，方便复制一套配置。

**局限**

- 仍然假设“新闻文章”是主数据，不是“结构化事件”。
- 没有实体图谱（人物/组织/船舶/港口之间的长期关系）。
- 没有多源数据集的版本管理。

---

### 2.2 OpenCTI —— 威胁情报知识图谱的事实标准

**它是什么**

- Filigran 出的开源网络威胁情报平台，基于 **STIX 2.1** 数据模型：Indicator、Malware、Threat Actor、Campaign、Report、Relationship 等。
- 强项是**实体关系图谱 + 连接器生态**：MITRE ATT&CK、MISP、VirusTotal、AbuseIPDB 等几百个 connector。

**部署栈（docker compose）**

| 服务 | 作用 |
|---|---|
| `opencti` | 主平台（Node.js） |
| `worker` | 后台任务，默认 3 副本 |
| `elasticsearch` | 搜索/索引，8.x，单节点，关闭 xpack security |
| `rabbitmq` | 消息队列 |
| `redis` | 缓存/队列 |
| `minio`（pgsty/silo） | S3 兼容对象存储，存文件 |
| `pgsql-xtm-one` | 可选，pgvector PostgreSQL |
| 大量 `connector-*` | 导入/导出/分析连接器，每个一个容器 |

**资源判断**

- Elasticsearch 需要独立堆内存；加 RabbitMQ、Redis、MinIO、Node 平台、3 个 worker，**经验上 12–24 GB RAM** 起步（不是官方最低要求，是实际跑顺的估算）。
- 容器数量轻松 15–25 个。

**可借鉴**

- **实体 + 关系 + 时间** 的三元组是情报平台的核心，不是“文章列表”。
- **Connector 作为独立容器**：每个数据源一个 connector，通过统一 API/token 接入，坏了不影响主平台。
- **STIX 2.1** 虽然是网络威胁领域的标准，但其“对象 + 关系 + 置信度 + 有效期”的设计可以借用到一般事件图谱。

**局限**

- 对“战争/犯罪/物流/装备”这些领域，STIX 的词汇不匹配，硬套会很别扭。
- 太重。个人机器上跑一套 OpenCTI，光 ES 就吃掉大部分内存。
- 升级/迁移复杂，connector 版本兼容性经常出问题。

---

### 2.3 OpenSanctions / yente —— 把“实体筛查”做成服务

**它是什么**

- OpenSanctions 汇总全球制裁名单、PEP、犯罪/通缉、 maritime 制裁等实体数据，使用 **FollowTheMoney (FtM)** 数据模型。
- `yente` 是它的开源自托管 API 服务，提供实体搜索、匹配、筛查。

**数据规模（官方 bulk 页面，2026-10）**

| 数据集 | 实体数 | 更新 |
|---|---:|---|
| OpenSanctions Default | 1,797,919 | 持续 |
| Consolidated Sanctions | 105,030 | 持续 |
| Debarred Companies and Individuals | 213,958 | 每日 |
| Maritime-related sanctions | 154,840 | 每日 |
| Politically Exposed Persons | 942,329 | 每日 |
| Warrants and Criminal Entities | 263,556 | 每日 |
| KYB Datasets | 93,223,592 | 每月 |

**部署（官方要求）**

- Python API + Elasticsearch。
- 每个 Python 服务约 **800 MB RAM**；Elasticsearch **4–16 GB RAM**、**10–30 GB 磁盘**；SSD 明显更快。
- Docker Compose 示例；规模化用 Kubernetes。
- 首次启动索引需要 **5–10 分钟**。
- 需要 `OPENSANCTIONS_DELIVERY_TOKEN`；数据每小时刷新。
- 生产环境建议单独 CronJob 做 reindex，避免多个 worker 互相踩。

**可借鉴**

- **实体筛查是独立服务**：不要在主应用里手写“名字相似度”；用成熟的匹配 API。
- **FtM 模型**：`Person`、`Company`、`Organization`、`Vessel`、`Asset`、`Sanction`、`Ownership` 等 schema，比自建表更通用。
- **标识符优先**：IMO、MMSI、LEI、UEI、护照号、税务号，比名字可靠。
- **犯罪/海事两个 collection 直接对应“组织犯罪”和“物流”领域。**

**局限**

- 数据许可：非商业免费，商业使用需要授权；再分发有限制。
- Elasticsearch 依赖，个人机器上为“查几百个名字”跑一套 ES 不划算；可以先用 bulk 文件 + SQLite FTS。

---

### 2.4 OCCRP Aleph —— 文档调查与实体索引

**它是什么**

- OCCRP 的开源调查平台，用于上传、搜索、交叉比对大量文档（PDF、Word、Excel、邮件、CSV 等），自动做 OCR、语言识别、NER、模式提取（邮箱、账号、电话等）。
- 适合“组织犯罪”调查：把泄露文件、法院文件、公司注册文件放进去，按人物/公司/国家检索。

**部署栈**

| 组件 | 作用 |
|---|---|
| `aleph` API | Flask，Web UI + alephclient + 上传 |
| `aleph-ui` | React SPA |
| `worker` | 导出、索引、交叉比对 |
| `ingest-file` | 文档解析、OCR、文本抽取、NER |
| PostgreSQL (FtM store) | 存 FollowTheMoney 实体 |
| PostgreSQL (app DB) | 用户、权限、集合元数据（建议独立库） |
| Elasticsearch | 搜索，按 schema 建索引，如 `aleph-entity-company-v1` |
| Redis | 任务元数据、会话、缓存 |
| RabbitMQ | 磁盘型任务队列 |
| File archive | 本地文件系统 / S3 / GCS |

**Ingest 管线**

```text
上传 → 归档（按 SHA1 去重）→ 建 Document 记录 → 转 PDF → 抽文本
     → 写 fragments → 语言识别 → NER → 模式提取 → 写 fragments
     → 投递 index 任务 → worker 合并 fragments → 写 Elasticsearch
```

**可借鉴**

- **文档去重按内容 SHA1**，不是文件名。
- **fragments → merge → index** 的增量索引模式，适合大文档。
- **按 schema 分索引**，比一张大表更灵活。
- **处理阶段可插拔**：官方文档明确说可以加自定义 stage（例如翻译），通过 `ALEPH_INGEST_PIPELINE=analyze:translate` 启用。

**局限**

- 面向“文档集合”，不是“实时事件流”。
- 组件多、资源重，个人维护成本高。
- OCR/NER 质量取决于语言和文档质量。

---

### 2.5 Ushahidi —— 众包危机地图

**它是什么**

- 危机/选举/灾害场景的众包信息平台：通过 SMS、邮件、Twitter、Web 表单收集报告，变成带地点/分类/状态的帖子，展示在地图和列表上。

**部署栈**

- Platform API：PHP / Laravel；Web Client：JS SPA；MySQL；Redis；Nginx。
- Docker Compose 一键起；官方最低 **2 GB RAM + 10 GB 磁盘**。
- 也有托管版（ushahidi.io），无需运维。
- 生产建议：两个域名（前端 + API）、TLS、SMTP、备份、日志轮转。

**可借鉴**

- **“报告 → 帖子 → 地图”** 的众包模型，适合人工线人/前线报告。
- **调查问卷式数据模型**：不同部署可以自定义字段，而不是固定 schema。
- **隐私控制**：PII 字段可以按角色隐藏，地点可以模糊化。

**局限**

- 没有自动采集/抓取，靠人填。
- 不适合结构化数据集（AIS、贸易、专利）。
- 代码老（Laravel 版本、AngularJS 客户端），现代化程度不如 Taranis。

---

## 3. 物流与实体运动数据

### 3.1 IMF PortWatch —— 港口与咽喉要道的“现成指标”

**它是什么**

- IMF 的开放平台，用 AIS 卫星信号监测全球海运。
- 覆盖 **1,666 个港口、24 个主要咽喉要道**（苏伊士、巴拿马、霍尔木兹、马六甲等）。
- 数据从 **2019-01-01** 起，**每周二 9:00 ET 更新**。
- 指标：
  - 港口挂靠次数（port calls）
  - 货物吞吐量估计（metric tons）
  - 咽喉要道过境次数/吨位
  -  disruptions 图层（GDACS 自然灾害 + 地缘政治事件）
  - spillover 模拟器

**怎么消费**

- 网页下载 CSV。
- **ArcGIS REST API**，例如：
  ```text
  https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query?where=1%3D1&outFields=*&outSR=4326&f=json
  ```
- 返回 `features[].attributes`，可直接转 DataFrame。

**可借鉴**

- **衍生指标 > 原始 AIS**：港口挂靠、吨位、过境量已经帮你把噪声处理掉了。
- **咽喉要道是天然的事件聚合器**：一个“苏伊士过境量下降 40%”比一万条船舶坐标更有情报价值。
- **周更 + 历史回填**：适合做趋势基线，再做异常检测。

**局限**

- 周更，不是实时。
- AIS 覆盖有盲区（2024 年官方就发现过 Bosporus/东南亚 coverage 下降并回填）。
- 只覆盖海运，不覆盖铁路/公路/航空。

---

### 3.2 OpenSky Network —— 开源 ADS-B 航空数据

**它是什么**

- 非营利组织，志愿者/机构部署 ADS-B/Mode S 接收器，提供全球飞机实时与历史数据。
- 提供 REST API、历史数据库、科研用途。

**怎么部署 / 怎么消费**

- 官方 API：`https://opensky-network.org/api/states/all` 等。
- 有速率限制；匿名/注册用户额度不同；科研可申请更高额度。
- 也可自己部署接收器（RTL-SDR + dump1090/readsb），数据回传社区。

**可借鉴**

- **航空器状态向量**（ICAO24、呼号、经纬度、高度、速度、是否在地面）是物流/军事活动的原始信号。
- 对“先进设备”追踪：试飞、运输机、加油机、预警机的异常活动。
- 自建接收器可以拿到本地低空数据，但覆盖有限。

**局限**

- 不是所有飞机都开 ADS-B；军机常关闭或使用假呼号。
- 速率限制严格，不适合全量历史拉取。
- 数据不能用于飞行安全/作战决策。

---

### 3.3 AIS（船舶）—— 开源与商业的边界

- **AISStream**：免费 WebSocket 实时 AIS（需注册），适合原型。
- **AIS-catcher**：开源 AIS 接收/解码器，可自建岸站。
- **Global Fishing Watch**：研究用途 API，渔船活动/暗船检测。
- **MarineTraffic / Spire / ORBCOMM**：商业数据，覆盖和延迟更好。
- **OpenSanctions maritime collection**：154,840 条海事相关制裁实体，可直接做“黑名单船舶”匹配。

**工程建议**

- 原始 AIS 是高频流（每秒数千条），个人系统不要全量入库；按**关注船舶/关注港口/关注区域**订阅。
- 用 MMSI/IMO 做实体主键；注意 MMSI 会被篡改，需要交叉校验。
- “暗船”（AIS gap）本身是事件：关闭信号、位置跳跃、异常会合。

---

## 4. 装备、军工与“先进设备开发进展”

### 4.1 Oryx —— 视觉确认的装备损失

**它是什么**

- 开源情报团队，逐条记录有**照片/视频证据**的装备损失。
- 明确排除：巡飞弹、诱饵无人机、民用车辆、废弃装备。
- 分类：destroyed / damaged / abandoned / captured。
- 每条记录可点开看图片；按型号统计（T-72、BMP-2、T-90M 等）。
- 抓取时俄罗斯损失总数 **24,192**（destroyed 19,155 / damaged 1,002 / abandoned 1,194 / captured 2,841）。

**可借鉴**

- **证据标准写清楚**：只统计有视觉证据的，明确说“实际数量更高”。
- **型号级粒度**：这对“先进设备开发进展/战场表现”很有价值。
- **去重规则**：捕获后又被摧毁，只算原拥有者一次。

**局限**

- 手工维护，更新慢；没有官方 API，只能抓网页。
- 只覆盖有公开影像的损失，存在宣传/选择偏差。

---

### 4.2 SIPRI Arms Transfers Database —— 年度军贸数据

**它是什么**

- 斯德哥尔摩国际和平研究所的军贸数据库，覆盖 **1950–2025** 年主要常规武器转让。
- 2026-03-09 更新。
- 用 **TIV（Trend Indicator Value）** 衡量流量，不是金额。
- 可回答：谁卖给谁、卖了什么、地区军备积累、出口管制执行等。

**怎么消费**

- 网页查询 `https://armstransfers.sipri.org/`。
- 公开版年度更新；**商业使用需要授权**。
- 有 sources and methods 文档。

**可借鉴**

- **年度基线**：军贸是慢变量，适合做“国家/地区能力”的背景层，不是实时事件。
- **TIV 不是美元**：展示时要解释清楚，避免误读。

---

### 4.3 专利、论文、采购、招标 —— 研发进展的领先信号

“先进设备开发进展”不能只靠新闻。可用的结构化信号：

| 信号 | 数据源 | 访问方式 | 频率 | 价值 |
|---|---|---|---|---|
| 专利申请 | **PatentsView**（美国） | REST API，`X-Api-Key`，45 请求/分钟 | 定期 | 技术方向、申请人、发明人 |
| 专利族 | **EPO OPS** | REST/XML，OAuth；免费 4 GB/周 | 定期 | 全球专利族、法律状态 |
| 论文/研究 | **OpenAlex** | REST，免费，可选 key；CC0；3 亿+ works | 持续 | 机构、作者、主题、引用 |
| 美国联邦采购机会 | **SAM.gov Get Opportunities API v2** | API key；每日更新 | 每日 | 预招标、招标、授标、来源 sought |
| 美国联邦支出 | **USAspending API v2** | 无需 key | 持续 | 授标对象、金额、地点 |
| 欧盟招标 | **TED API** | 已发布公告匿名可访问 | 每日 | 欧洲采购、合同 |
| 贸易流 | **UN Comtrade** | 预览 API 免 key；完整 API 需订阅 key | 月/年 | HS 编码商品流、双用途物项 |
| 出口管制 | BIS Entity List、EU 双用途清单 | 网页/PDF/CSV | 不定期 | 受限实体、物项 |
| 公司披露 | SEC EDGAR full-text search | API | 实时 | R&D 支出、风险因素、合同 |
| 设施建设 | Sentinel-1/2、NASA FIRMS | STAC/API | 数天 | 工厂、试验场、发射场 |
| 人才信号 | 招聘网站 | 抓取（注意 ToS） | 持续 | 团队扩张、技能需求 |

**可借鉴**

- **研发进展是“里程碑链”**：专利 → 论文 → 招标 → 合同 → 原型 → 试验 → 量产 → 部署 → 出口管制。单一新闻只能覆盖其中一两环。
- **每条信号都要带“证据等级”**：官方公告 > 公司披露 > 专利 > 媒体 > 社交媒体。
- **按项目/型号建实体**，把散落的专利、合同、新闻挂到同一个 `program` 上。

---

## 5. 证据保存与调查工具

### 5.1 Bellingcat Auto Archiver

- Python 工具，MIT 许可；Docker 镜像 `bellingcat/auto-archiver`。
- 输入：CLI、CSV、Google Sheets、Atlos、API。
- 管线：**Feeder → Extractor → Enricher → Storage / Database**。
- 能归档网页、社交媒体帖子、视频、图片；生成截图、哈希、时间戳、SSL 信息；存本地/S3/Google Drive。
- 明确提醒：**归档 ≠ 验证**；仍需地理定位、时间定位、交叉核对。

**可借鉴**

- 采集时立即归档：`archive_url`、`content_hash`、`retrieved_at`、`screenshot_path`。
- 证据链字段应该是事件表的一等公民，而不是事后补。
- 对高风险内容（可能被删除的帖子/视频），先存档再分析。

---

## 6. 现有 `global-news-timeline` 的位置

它已经是一个可运行的单进程系统：

- 100 个 RSS/Atom 频道（默认启用 97 个），20 种语言。
- SQLite：`articles` 2,749 条（当前演示库）。
- 3,000+ 多语言关键词分类；事件地点识别；跨语言聚类；硬新闻/分析/评论分流；结构性交叉检验。
- 纯标准库 Python + 原生 JS，无 npm、无构建、无数据库服务。
- 40 个离线单元测试。

**它缺的正是这次要做的：**

| 已有 | 缺少 |
|---|---|
| 文章流 | 结构化事件（谁对谁做了什么） |
| 事件地点 | 实体（人物/组织/船舶/港口/型号）与关系 |
| 聚类/交叉检验 | 专题看板（watchboard）与告警 |
| RSS | 外部数据集连接器（GDELT/UCDP/PortWatch/OpenSanctions/专利/采购） |
| 通用分类 | 五领域细分类法与领域指标 |

**结论：在它上面加一层，而不是重写。**

---

## 7. 横向对比总表

> 资源量级为**经验估算**（空载/小数据量），只有 yente、Ushahidi 的数字来自官方文档；生产环境按数据量和并发上调。

| 产品 | 形态 | 核心存储 | 关键依赖 | 资源量级 | 更新 | 许可 | 最适合借什么 |
|---|---|---|---|---|---|---|---|
| GDELT | 云数据服务 | BigQuery / CSV | 无（消费侧） | 查询计费 | 15 分钟 | 开放（需署名） | 事件/提及分离、Confidence |
| UCDP | 版本化数据集 + API | 自有 | token | 小 | 年/月 | 免费（需引用） | 版本化、Candidate/Final |
| ACLED | 版本化数据集 + API | 自有 | OAuth | 小 | 周 | 非商业免费/商业授权 | OAuth、事件最小字段 |
| Taranis AI | Docker Compose | PostgreSQL | Redis、Centrifugo | 2–8 GB | 实时 | 开源 | collector/worker/cron 分离 |
| OpenCTI | Docker Compose | Elasticsearch + MinIO | RabbitMQ、Redis、PG | 12–24 GB | 实时 | 开源 | 实体图谱、connector 生态 |
| yente | Docker Compose/K8s | Elasticsearch | 无 | 5–17 GB | 每小时 | 数据非商业免费 | 实体筛查、FtM、标识符 |
| Aleph | Docker Compose | PostgreSQL + ES | RabbitMQ、Redis | 8–16 GB | 实时 | 开源 | 文档 ingest、fragments、OCR |
| Ushahidi | Docker Compose/SaaS | MySQL | Redis | 2 GB | 实时 | 开源 | 众包报告、隐私控制 |
| PortWatch | 云数据服务 | ArcGIS | 无 | 极小 | 周 | 开放 | 港口/咽喉指标、异常基线 |
| OpenSky | 云 API | 自有 | 无 | 极小 | 实时 | 免费有限额 | 航空器状态 |
| Oryx | 网页 | 无 | 无 | 极小 | 日 | 引用 | 视觉证据标准 |
| SIPRI | 网页/年度 | 无 | 无 | 极小 | 年 | 商业需授权 | 年度军贸基线 |
| PatentsView | API | 无 | key | 极小 | 定期 | 公开 | 专利信号 |
| EPO OPS | API | 无 | OAuth | 极小 | 定期 | 免费 4 GB/周 | 全球专利族 |
| OpenAlex | API | 无 | 无 | 极小 | 持续 | CC0 | 论文/机构 |
| SAM.gov | API | 无 | key | 极小 | 每日 | 公开 | 采购机会 |
| USAspending | API | 无 | 无 | 极小 | 持续 | 公开 | 合同/授标 |
| TED | API | 无 | 无 | 极小 | 每日 | 公开 | 欧盟招标 |
| UN Comtrade | API | 无 | key（完整） | 极小 | 月/年 | 免费预览 | 贸易流 |
| Auto Archiver | CLI/Docker | 本地/S3 | 无 | 小 | 按需 | MIT | 证据归档 |
| global-news-timeline | 单进程 | SQLite | 无 | 100–300 MB | 45 秒调度 | MIT | 复用底座 |

---

## 8. 十二条设计结论

1. **事件 ≠ 文章。** 文章是信号，事件是“谁在何时何地对谁做了什么”的结构化断言；一个事件对应多篇文章。
2. **三层数据分层。** 原始层（raw signal / 原始 JSON/HTML）→ 归一化层（event/entity）→ 派生层（专题聚合/指标/告警）。不要一边抓一边算，否则无法回溯。
3. **确定性 ID + 幂等写入。** 事件指纹用规范化字段哈希；同一数据重复导入不产生重复行。
4. **证据链是一等公民。** 每条事件必须能回答：来自哪个 URL、何时抓取、原文哈希、哪家媒体、什么语言、是否存档。
5. **置信度不是真值。** 输出“几家独立信源 / 几个国家 / 几种语言 / 是否有官方确认”，不要给“可信度 87%”这种伪精确分数。
6. **实体解析是长期难点。** 名字有别名、转写、缩写；优先用标识符（IMO、MMSI、ICAO24、LEI、UEI、QID、制裁 ID），名字匹配只做召回。
7. **连接器要统一抽象。** 每个源：认证、分页、限流、游标、ETag、错误退避、版本号、许可元数据。不要把 20 个源的逻辑写进一个 `ingest.py`。
8. **快照与版本。** 外部数据集要保存 `dataset_version` / `retrieved_at`；UCDP 的版本化 URL 是最好的示范。
9. **许可元数据随数据走。** 每条记录带 `license` / `attribution` / `redistribution` 字段；ACLED、SIPRI、OpenSanctions 都有商业限制。
10. **优先用衍生指标。** PortWatch 的港口挂靠/吨位、GDELT 的 Goldstein/Confidence，比原始坐标/原文更容易产生情报价值。
11. **运维简单优先。** 个人/小团队：单进程 + SQLite；需要并发再上 Postgres；不要为了“架构先进”先上 ES/RabbitMQ/K8s。
12. **专题（watchboard）是产品核心。** 用户不是来看“全世界所有新闻”，而是“我关心的这 5 个局势现在怎么样”。专题 = 实体 + 地理 + 关键词 + 事件类型 + 源 + 阈值。

---

## 9. 五个领域的数据源矩阵

### 9.1 战争 / 冲突

| 源 | 提供什么 | 访问 | 频率 | 许可/注意 | 优先级 |
|---|---|---|---|---|---|
| GDELT 2.0 | 全球事件流、CAMEO、提及 | BigQuery / CSV | 15 分钟 | 开放，需署名 | P0 |
| UCDP GED | 人工编码冲突事件、死亡数 | REST + token | 年/月 | 免费，需引用 | P0 |
| ACLED | 政治暴力/抗议、周更 | REST + OAuth | 周 | 非商业免费 | P1 |
| Oryx | 视觉确认装备损失 | 网页抓取 | 日 | 引用 | P1 |
| SIPRI | 年度军贸 | 网页 | 年 | 商业需授权 | P2 |
| ISW / 防务媒体 RSS | 战况分析 | RSS | 实时 | 版权归原媒体 | P0 |
| UN OCHA / HDX | 人道/流离失所 | API/CSV | 不定期 | 开放 | P2 |
| NASA FIRMS | 火点/爆炸热异常 | API | 近实时 | 开放 | P2 |
| Sentinel-1/2 |  SAR/光学影像 | STAC | 数天 | 开放（Copernicus） | P3 |

### 9.2 犯罪（普通犯罪）

| 源 | 提供什么 | 访问 | 频率 | 许可/注意 | 优先级 |
|---|---|---|---|---|---|
| 地方警察开放数据 | 案件点位/类型 | REST/CSV（如 UK Police API、Chicago/NYC Open Data） | 日/月 | 各地不同 | P1 |
| 新闻 RSS | 案件报道 | RSS | 实时 | 版权 | P0 |
| 警方/检方新闻稿 | 逮捕、起诉 | RSS/网页 | 不定期 | 公开 | P1 |
| UNODC Data Portal | 凶杀、毒品、枪支、人口贩运 | 网页/下载 | 年 | 引用 | P2 |
| 法院公告 | 判决、庭审 | 网页/API | 不定期 | 公开 | P2 |

> 注意：普通犯罪数据高度本地化，且涉及个人隐私。系统应默认只存“事件级”信息，不建个人档案；人名只在有公开司法来源时保留。

### 9.3 组织犯罪

| 源 | 提供什么 | 访问 | 频率 | 许可/注意 | 优先级 |
|---|---|---|---|---|---|
| OpenSanctions | 制裁、PEP、犯罪/通缉、海事 | bulk / yente API | 日/小时 | 非商业免费，商业授权 | P0 |
| OCCRP Aleph | 调查文档、公司/人物索引 | API/自托管 | 按需 | 开源，文档版权复杂 | P1 |
| GI-TOC Global Organized Crime Index | 193 国犯罪市场/ actors/韧性 | Excel | 年 | 引用 | P2 |
| 美国 DOJ / OFAC / EU 制裁公告 | 起诉、制裁 | RSS/网页/XML | 不定期 | 公开 | P0 |
| OpenCorporates / GLEIF LEI | 公司注册、母公司 | API | 持续 | 各有条款 | P2 |
| UNODC / FATF | 报告、高风险地区 | 网页 | 年 | 引用 | P3 |
| AIS / 贸易数据 | 走私路线、异常航运 | 见物流 | 实时/月 | 商业限制 | P2 |

### 9.4 物流

| 源 | 提供什么 | 访问 | 频率 | 许可/注意 | 优先级 |
|---|---|---|---|---|---|
| IMF PortWatch | 1,666 港口 + 24 咽喉，挂靠/吨位 | ArcGIS REST / CSV | 周 | 开放 | P0 |
| UN Comtrade | HS 商品贸易流 | API | 月/年 | 免费预览/订阅 | P1 |
| OpenSky | 航空器状态 | REST | 实时 | 有限额 | P1 |
| AISStream / AIS-catcher | 船舶 AIS | WebSocket / 自建 | 实时 | 免费/自建 | P1 |
| OpenSanctions maritime | 受制裁船舶/公司 | bulk/API | 日 | 非商业免费 | P1 |
| 港口/运河管理局公告 | 拥堵、关闭、罢工 | RSS/网页 | 不定期 | 公开 | P1 |
| 航运/铁路/公路新闻 RSS | 中断、运价 | RSS | 实时 | 版权 | P0 |
| Sentinel-1/2 | 港口/航道影像 | STAC | 数天 | 开放 | P3 |

### 9.5 先进设备开发进展

| 源 | 提供什么 | 访问 | 频率 | 许可/注意 | 优先级 |
|---|---|---|---|---|---|
| PatentsView | 美国专利、申请人、发明人 | API key，45 rpm | 定期 | 公开 | P1 |
| EPO OPS | 全球专利族、法律状态 | OAuth，4 GB/周免费 | 定期 | 免费额度 | P1 |
| OpenAlex | 论文、机构、主题 | REST，CC0 | 持续 | CC0 | P1 |
| SAM.gov | 美国采购机会 | API key | 每日 | 公开 | P0 |
| USAspending | 美国合同/授标 | API | 持续 | 公开 | P0 |
| TED | 欧盟招标 | API | 每日 | 公开 | P1 |
| UN Comtrade | 双用途物项贸易 | API | 月/年 | 免费预览 | P2 |
| BIS Entity List / EU 双用途 | 出口管制 | 网页/PDF | 不定期 | 公开 | P1 |
| SEC EDGAR | 公司 R&D/风险披露 | API | 实时 | 公开 | P2 |
| 防务媒体 RSS | 项目进展、试验 | RSS | 实时 | 版权 | P0 |
| 卫星影像 | 工厂/试验场/船厂 | STAC | 数天 | 开放/商业 | P3 |
| 招聘网站 | 团队扩张信号 | 抓取 | 持续 | **注意 ToS** | P3 |

---

## 10. 许可、合规与伦理清单

| 事项 | 要点 |
|---|---|
| **ACLED** | 非商业免费；商业使用需授权；不得再分发原始数据。 |
| **SIPRI** | 公开查询免费；商业使用需许可；TIV 不是金额。 |
| **OpenSanctions** | 数据非商业免费；商业使用需授权；再分发有限制。 |
| **UCDP** | 免费，需引用；API token 申请时说明用途。 |
| **GDELT** | 开放，但需署名；不要声称拥有其数据。 |
| **Oryx** | 引用来源；图片版权归原拍摄者。 |
| **PortWatch** | IMF 开放数据，需署名；AIS 衍生指标有误差。 |
| **OpenSky** | 有限额；不得用于飞行安全/作战决策。 |
| **新闻 RSS** | 只存标题/摘要/链接；不抓全文再分发；遵守 robots/ToS。 |
| **社交媒体** | 公开内容才归档；注意平台 ToS；保存证据不等于可以再利用。 |
| **个人数据** | 犯罪/组织犯罪领域涉及 PII；默认最小化，按角色隐藏，设置保留期。 |
| **出口管制/制裁** | 筛查结果可能误报；不能作为法律结论；需人工复核。 |
| **部署安全** | 默认只监听 `127.0.0.1`；公网必须加认证；API 参数化；禁止用户传入任意 URL（SSRF）。 |

---

## 11. 参考链接

**事件数据**

- GDELT 数据页 — https://gdeltproject.org/data.html
- GDELT 2.0 发布说明 — https://blog.gdeltproject.org/gdelt-2-0-our-global-world-in-realtime/
- GDELT Event Codebook v2.0 — http://data.gdeltproject.org/documentation/GDELT-Event_Codebook-V2.0.pdf
- GDELT 事件文件目录 — https://data.gdeltproject.org/events/
- UCDP API 文档 — https://ucdp.uu.se/apidocs/
- UCDP 下载中心 — https://ucdp.uu.se/Downloads/
- ACLED API 入门 — https://acleddata.com/api-documentation/getting-started
- ACLED Codebook — https://acleddata.com/methodology/acled-codebook

**平台与部署**

- Taranis AI — https://github.com/taranis-ai/taranis-ai
- Taranis 部署文档 — https://taranis.ai/docs/getting-started/01_deployment/
- Taranis compose — https://github.com/taranis-ai/taranis-ai/blob/master/docker/compose.yml
- OpenCTI 部署概览 — https://docs.opencti.io/latest/deployment/overview/
- OpenCTI compose — https://github.com/OpenCTI-Platform/docker/blob/master/docker-compose.yml
- yente 部署 — https://yente.followthemoney.tech/deploy/
- OpenSanctions 数据集 — https://www.opensanctions.org/datasets/
- Aleph 架构 — https://docs.aleph.occrp.org/developers/explanation/architecture/
- Aleph ingest 管线 — https://docs.aleph.occrp.org/developers/explanation/ingest-pipeline/
- Ushahidi 发布说明 — https://github.com/ushahidi/platform-release
- Ushahidi Docker API — https://docs.ushahidi.com/platform-developer-documentation/set-up-the-developer-environment-for-ushahidi/set-up-your-developer-environment/setting-up-the-api-with-docker

**物流 / 装备 / 研发**

- IMF PortWatch 数据与方法 — https://portwatch.imf.org/pages/data-and-methodology
- IMF PortWatch 论文 — https://www.imf.org/-/media/files/publications/wp/2025/english/wpiea2025093-print-pdf.pdf
- OpenSky — https://opensky-network.org/about
- Oryx 装备损失 — https://www.oryxspioenkop.com/2022/02/attack-on-europe-documenting-equipment.html
- SIPRI 军贸数据库 — https://www.sipri.org/databases/armstransfers
- PatentsView API — http://search.patentsview.org/docs/docs/Search%20API/SearchAPIReference/
- EPO OPS — https://www.epo.org/en/searching-for-patents/data/web-services/ops
- OpenAlex API — https://help.openalex.org/api/
- SAM.gov Opportunities API — https://open.gsa.gov/api/get-opportunities-public-api/
- USAspending API — https://api.usaspending.gov/
- TED API — https://docs.ted.europa.eu/api/latest/index.html
- UN Comtrade API — https://uncomtrade.org/docs/un-comtrade-api/
- GI-TOC Organized Crime Index — https://ocindex.net/downloads
- UNODC Data Portal — http://data.unodc.org/dataportal

**证据与调查**

- Bellingcat Auto Archiver — https://github.com/bellingcat/auto-archiver
- Auto Archiver 文档 — https://auto-archiver.readthedocs.io/en/latest/
