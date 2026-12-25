# 事件追踪软件架构设计

> 目标：为本机 / 小团队构建一个**以专题为中心**的事件情报工作台，覆盖战争、犯罪、组织犯罪、物流、先进设备开发进展。
>
> 设计原则：**上游用成熟数据源，我们做事件化、实体化、专题化、证据化。**
> 部署原则：**先单进程 SQLite，后 Postgres/容器；不为未来过度设计。**

---

## 1. 产品定位

### 1.1 一句话

> 用户定义若干“追踪专题”（watchboard），系统持续从新闻、冲突数据、制裁名单、港口/船舶/航班、专利/采购等来源采集信号，归一成结构化事件，挂到人物/组织/港口/船舶/型号等实体上，按证据强度排序并在时间线、地图、实体档案和告警中呈现。

### 1.2 与普通新闻聚合器的区别

| 普通新闻聚合器 | 本产品 |
|---|---|
| 以文章为单位 | 以**事件**为单位，文章只是证据 |
| 按时间倒序 | 按专题、实体、地理、事件类型聚合 |
| 关键词分类 | 五领域细分类法 + 领域字段（死亡数、吨位、型号、合同额） |
| 不知道“谁和谁” | 实体图谱：人物/组织/船舶/港口/型号/项目 |
| 一次性阅读 | 持续追踪、状态变化、告警、复盘 |
| 没有证据链 | 每条断言可追溯到 URL、抓取时间、原文哈希、存档 |

### 1.3 非目标（第一版不做）

- 不做全球全量新闻抓取（用 RSS + GDELT）。
- 不做全文再分发（只存标题/摘要/必要引用）。
- 不做自动“事实核查”结论（只做结构性证据强度）。
- 不做实时作战/飞行安全决策（数据有延迟和误差）。
- 不做多租户 SaaS（先单用户/小团队）。

---

## 2. 总体架构

```text
┌─────────────────────────────────────────────────────────────────────┐
│ 数据源层 Sources                                                     │
│  RSS/Atom │ REST API │ 批量数据集 │ 网页抓取 │ 人工录入              │
│  GDELT UCDP ACLED PortWatch OpenSanctions Oryx SIPRI PatentsView ... │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ Connector（认证/分页/限流/游标/许可）
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 原始信号层 Signals（不可变，可回溯）                                  │
│  id, source_id, url, title, body, published_at, fetched_at,         │
│  content_hash, archive_url, payload_json, license                   │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ Normalize（字段映射/时间/地理/类型）
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 事件层 Events（结构化断言）                                           │
│  domain, event_type, occurred_at, country/city/lat/lon,             │
│  actors, targets, magnitude, status, confidence, fingerprint        │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ Dedupe / Cluster / Link / Assess
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 实体与评估层 Entities & Assessment                                    │
│  Person / Org / Unit / Vessel / Aircraft / Facility / Port /        │
│  EquipmentModel / Program；Event↔Entity 角色；证据强度；事件关系      │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 应用层 Views & Alerts                                                │
│  专题看板 │ 时间线 │ 地图 │ 实体档案 │ 事件详情 │ 告警 │ CSV/API     │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.1 分层理由

- **原始层不可变**：上游改数据、删帖子、回填修订时，能回答“我当时看到的是什么”。
- **事件层可重建**：归一化规则改了，可以从 signals 重跑，不用重新抓。
- **实体层可积累**：事件会过期，实体关系不会；实体档案是长期资产。
- **应用层可替换**：前端、告警、导出都读同一套 API，换 UI 不影响数据。

---

## 3. 五个领域的分类法

分类法放在 `config/domains.json`，可热改；每个事件类型声明必填字段、可选字段、默认证据强度。

### 3.1 战争 `war`

| 类型 | 说明 | 关键字段 |
|---|---|---|
| `armed_clash` | 双方交火/战斗 | actors, location, casualties |
| `strike` | 空袭/导弹/炮击/无人机 | weapon, target, casualties |
| `territorial_change` | 控制区变化/占领 | from_actor, to_actor, area |
| `ceasefire` | 停火/谈判/协议 | parties, terms, status |
| `mobilization` | 动员/部署/增兵 | unit, size, destination |
| `arms_transfer` | 军援/军售/转让 | supplier, recipient, item, quantity |
| `equipment_loss` | 装备损失/缴获 | item, count, loss_type, evidence |
| `casualty` | 伤亡事件 | deaths, injured, affiliation |
| `displacement` | 流离失所 | displaced_count, destination |
| `infrastructure_damage` | 基础设施破坏 | asset_type, operator, capacity |

### 3.2 犯罪 `crime`

| 类型 | 说明 | 关键字段 |
|---|---|---|
| `homicide` | 凶杀 | victims, weapon, location |
| `kidnapping` | 绑架/劫持 | victims, demand, status |
| `extortion` | 敲诈/保护费 | target, amount |
| `trafficking` | 贩运（毒品/人口/武器/野生动物） | commodity, route, quantity |
| `seizure` | 查获 | commodity, quantity, agency |
| `arrest` | 逮捕/起诉 | person, charge, agency |
| `corruption` | 腐败/贿赂 | official, amount, entity |
| `fraud` | 诈骗/洗钱 | scheme, amount, victims |
| `robbery` | 抢劫/盗窃 | target, loss |
| `cartel_clash` | 团伙火并 | actors, casualties |

### 3.3 组织犯罪 `organized_crime`

| 类型 | 说明 | 关键字段 |
|---|---|---|
| `market_activity` | 犯罪市场活动 | market, commodity, volume, price |
| `route` | 走私路线 | origin, transit, destination, commodity |
| `hub` | 枢纽/中转点 | facility, role, capacity |
| `money_flow` | 资金流/洗钱 | amount, channel, institutions |
| `sanction` | 制裁/列名 | authority, entity, program |
| `indictment` | 起诉/判决 | court, defendants, charges |
| `network_change` | 组织变化 | actor, change_type (arrest/split/succession) |
| `corruption_link` | 保护伞/渗透 | official, actor, sector |
| `maritime_smuggling` | 海上走私 | vessel, route, commodity |

### 3.4 物流 `logistics`

| 类型 | 说明 | 关键字段 |
|---|---|---|
| `port_anomaly` | 港口挂靠/吞吐异常 | port, metric, deviation |
| `chokepoint_disruption` | 咽喉要道中断/拥堵 | chokepoint, transit_change, cause |
| `vessel_anomaly` | 船舶异常（AIS 关闭、会合、改旗） | vessel, mmsi, behavior |
| `flight_anomaly` | 航班异常（绕飞、关闭应答机） | aircraft, icao24, behavior |
| `trade_flow_shift` | 贸易流变化 | commodity, reporter, partner, change |
| `infrastructure_disruption` | 铁路/公路/桥梁/仓库中断 | asset, cause, duration |
| `sanctioned_asset` | 受制裁船舶/公司活动 | entity, sanction_program |
| `supply_shortage` | 供应短缺/运价异常 | commodity, index, change |
| `strike_action` | 罢工/停工 | operator, port/facility, duration |

### 3.5 先进设备 `equipment`

| 类型 | 说明 | 关键字段 |
|---|---|---|
| `patent_filing` | 专利申请 | assignee, inventors, cpc, title |
| `research_output` | 论文/技术报告 | institution, authors, topic |
| `tender` | 招标/征求信息 | agency, program, value, deadline |
| `contract_award` | 合同授标 | agency, contractor, value, program |
| `prototype` | 原型/样机 | program, milestone |
| `test` | 试验/试飞/试射 | program, location, result |
| `production` | 量产/产线 | program, facility, rate |
| `deployment` | 部署/服役 | program, unit, quantity |
| `export_control` | 出口管制/列名 | authority, entity, item |
| `supplier_change` | 供应链变化 | program, supplier, component |
| `facility` | 设施建设/扩建 | facility, location, capacity |

### 3.6 共享修饰符

每个事件还可以带：

- `status`: `reported` / `claimed` / `confirmed` / `disputed` / `retracted`
- `time_precision`: `minute` / `hour` / `day` / `month` / `unknown`
- `geo_precision`: `exact` / `city` / `admin1` / `country` / `region` / `unknown`
- `evidence_tier`: `official` / `dataset` / `major_media` / `local_media` / `social` / `unknown`
- `magnitude`: 领域相关数值（死亡、吨位、合同额、数量），统一放 JSON，并保留单位。

---

## 4. 数据模型

### 4.1 SQLite DDL（第一版）

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- 数据源目录
CREATE TABLE IF NOT EXISTS sources (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    domain          TEXT NOT NULL,              -- war|crime|organized_crime|logistics|equipment|general
    kind            TEXT NOT NULL,              -- rss|rest|dataset|scrape|manual
    url             TEXT,
    homepage        TEXT,
    license         TEXT,
    attribution     TEXT,
    enabled         INTEGER NOT NULL DEFAULT 1,
    schedule        TEXT,                       -- 例如 "*/30 * * * *"
    config_json     TEXT,                       -- 源特有参数
    last_sync_at    TEXT,
    last_status     TEXT,
    last_error      TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_success_at TEXT,
    last_item_count INTEGER NOT NULL DEFAULT 0
);

-- 增量游标
CREATE TABLE IF NOT EXISTS source_state (
    source_id       TEXT PRIMARY KEY,
    cursor          TEXT,                       -- 分页/时间戳/offset
    etag            TEXT,
    last_modified   TEXT,
    dataset_version TEXT,
    updated_at      TEXT NOT NULL
);

-- 原始信号（不可变）
CREATE TABLE IF NOT EXISTS signals (
    id              TEXT PRIMARY KEY,           -- sha256(source_id + external_id/url + published_at)
    source_id       TEXT NOT NULL,
    external_id     TEXT,
    url             TEXT,
    title           TEXT,
    body            TEXT,
    language        TEXT,
    published_at    TEXT,
    fetched_at      TEXT NOT NULL,
    content_hash    TEXT,
    archive_url     TEXT,
    payload_json    TEXT,
    license         TEXT,
    UNIQUE (source_id, external_id)
);
CREATE INDEX IF NOT EXISTS idx_signals_published ON signals(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_signals_source ON signals(source_id, published_at DESC);

-- 事件（结构化断言）
CREATE TABLE IF NOT EXISTS events (
    id              TEXT PRIMARY KEY,           -- 确定性哈希
    canonical_id    TEXT,                       -- 合并后指向 lead event
    domain          TEXT NOT NULL,
    event_type      TEXT NOT NULL,
    subtype         TEXT,
    occurred_at     TEXT,
    occurred_end    TEXT,
    time_precision  TEXT NOT NULL DEFAULT 'unknown',
    country         TEXT,
    admin1          TEXT,
    city            TEXT,
    lat             REAL,
    lon             REAL,
    geo_precision   TEXT,
    summary         TEXT,
    status          TEXT NOT NULL DEFAULT 'reported',
    confidence      REAL NOT NULL DEFAULT 0,
    corroboration_json TEXT,
    magnitude_json  TEXT,
    fingerprint     TEXT NOT NULL UNIQUE,
    first_seen_at   TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_domain_type ON events(domain, event_type, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_geo ON events(country, admin1, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_canonical ON events(canonical_id);
CREATE INDEX IF NOT EXISTS idx_events_canonical_time ON events(canonical_id, occurred_at DESC);

-- 事件 ↔ 信号（证据）
CREATE TABLE IF NOT EXISTS event_signals (
    event_id        TEXT NOT NULL,
    signal_id       TEXT NOT NULL,
    relation        TEXT NOT NULL DEFAULT 'source',  -- source|mention|evidence|contradiction
    quote           TEXT,
    PRIMARY KEY (event_id, signal_id, relation)
);

-- 实体
CREATE TABLE IF NOT EXISTS entities (
    id              TEXT PRIMARY KEY,
    type            TEXT NOT NULL,              -- person|org|unit|vessel|aircraft|facility|port|equipment_model|program|country
    name            TEXT NOT NULL,
    aliases_json    TEXT,                       -- 多语言别名/转写
    identifiers_json TEXT,                      -- imo|mmsi|icao24|lei|uei|qid|sanctions_id|unlocode
    country         TEXT,
    attributes_json TEXT,
    risk_json       TEXT,                       -- 制裁/通缉/争议标记
    first_seen_at   TEXT,
    last_seen_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_entities_type_name ON entities(type, name);

-- 事件 ↔ 实体（角色）
CREATE TABLE IF NOT EXISTS event_entities (
    event_id        TEXT NOT NULL,
    entity_id       TEXT NOT NULL,
    role            TEXT NOT NULL,              -- actor|target|location|supplier|recipient|operator|victim
    confidence      REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (event_id, entity_id, role)
);

-- 事件关系
CREATE TABLE IF NOT EXISTS event_links (
    from_event_id   TEXT NOT NULL,
    to_event_id     TEXT NOT NULL,
    relation        TEXT NOT NULL,              -- updates|contradicts|part_of|caused_by|follows
    confidence      REAL,
    PRIMARY KEY (from_event_id, to_event_id, relation)
);

-- 专题看板
CREATE TABLE IF NOT EXISTS watchboards (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    domain          TEXT,
    definition_json TEXT NOT NULL,              -- entities, keywords, geo, event_types, sources, thresholds
    created_at      TEXT,
    updated_at      TEXT
);

CREATE TABLE IF NOT EXISTS watchboard_events (
    watchboard_id   TEXT NOT NULL,
    event_id        TEXT NOT NULL,
    pinned          INTEGER NOT NULL DEFAULT 0,
    added_at        TEXT,
    PRIMARY KEY (watchboard_id, event_id)
);

-- 告警
CREATE TABLE IF NOT EXISTS alerts (
    id              TEXT PRIMARY KEY,
    watchboard_id   TEXT,
    name            TEXT,
    rule_json       TEXT NOT NULL,
    channel         TEXT,                       -- local|webhook|email|telegram
    enabled         INTEGER NOT NULL DEFAULT 1,
    last_fired_at   TEXT
);

-- 全文检索（可选，SQLite FTS5）
CREATE VIRTUAL TABLE IF NOT EXISTS signals_fts USING fts5(
    title, body, content='signals', content_rowid='rowid'
);
```

> 说明：
> - `signals.id` 用内容/来源/时间哈希，保证重复抓取幂等。
> - `events.fingerprint` 保证同一事件重复导入不产生新行。
> - `canonical_id` 实现“合并但不删除”，保留原始事件的可追溯性。
> - 需要多用户/高并发时，把这套 schema 平移到 PostgreSQL，字段基本不用改。

### 4.2 事件身份算法

```text
如果数据源提供稳定 ID（GDELT GLOBALEVENTID、UCDP relid、ACLED event_id）：
    fingerprint = sha1(source_id + ":" + external_id)

否则：
    time_bucket =
        minute 精度 → YYYYMMDDHHMM
        hour   精度 → YYYYMMDDHH
        day    精度 → YYYYMMDD
        month  精度 → YYYYMM
        unknown     → 用 first_seen 的日期
    actor_key   = 排序后的实体 ID 或规范化名称
    target_key  = 排序后的实体 ID 或规范化名称
    geo_key     = country + admin1 + city（没有则用 geohash 前 5 位）
    fingerprint = sha1(domain|event_type|time_bucket|geo_key|actor_key|target_key|discriminator)
```

`discriminator` 用于同一时间同一地点同一对 actor 的多个事件（例如同一天两次空袭）：优先用源 ID；没有源 ID 时用“关键数值 + 标题指纹”区分，避免过度合并。

### 4.3 合并 / 聚类

两级：

1. **精确去重**：`fingerprint` 相同 → 同一事件。
2. **近似聚类**：满足以下任意两条，合并到 `canonical_id`：
   - 时间差 ≤ 24 小时（战争/犯罪）或 ≤ 7 天（装备/物流慢变量）
   - 地点距离 ≤ 50 km，或同省/同城市
   - 共享至少 1 个 actor/target 实体
   - 事件类型相同或兼容（`strike` 与 `casualty` 可关联但不必合并）
   - 标题/摘要相似度 ≥ 阈值（SimHash / 字符 n-gram Jaccard）

合并后：
- lead event 保留信息最全的一条；
- 其余事件 `canonical_id = lead.id`；
- 证据、实体、数值合并去重；
- UI 只显示 lead，但可展开看所有来源。

### 4.4 证据强度（不要叫“可信度”）

```text
score = 0.30 * source_strength
      + 0.25 * independence
      + 0.15 * official_confirmation
      + 0.10 * geo_precision
      + 0.10 * time_precision
      + 0.10 * consistency
```

| 因子 | 取值 |
|---|---|
| `source_strength` | 官方/数据集 1.0；主流媒体 0.8；地方媒体 0.6；社交 0.4；未知 0.3 |
| `independence` | `1 - 1/(1 + 独立信源数)`；同一通讯社转载要去重 |
| `official_confirmation` | 政府/国际组织/法院/公司公告 1.0；无 0 |
| `geo_precision` | exact 1.0；city 0.8；admin1 0.6；country 0.4；unknown 0.2 |
| `time_precision` | minute 1.0；hour 0.9；day 0.7；month 0.4；unknown 0.2 |
| `consistency` | 无矛盾 1.0；有争议 0.5；被撤回 0 |

展示时给**等级**而不是百分数：

- `强证据`：≥ 3 个独立信源；跨国家/语种会额外标注
- `中等证据`：2 个独立信源
- `单一来源`：1 个媒体来源
- `官方来源` / `数据集来源`：只有官方或数据集信号
- `仅社交媒体`：没有媒体/官方/数据集信号
- `未评级`：没有可用信号

> 这套分数只衡量“报道结构”，不是事实核查结论。UI 必须明确写这句话。

---

## 5. 采集连接器规范

### 5.1 统一接口

```python
class Connector:
    id: str                 # "gdelt_events"
    domain: str             # "war"
    kind: str               # "rest" | "dataset" | "rss" | "scrape" | "manual"
    license: str            # "open" | "cc-by" | "non-commercial" | "proprietary"
    schedule: str           # cron 表达式

    def fetch(self, state: SourceState) -> Iterator[Signal]:
        """只负责取数；不解析业务字段。必须支持游标/ETag/退避。"""

    def normalize(self, signal: Signal) -> Iterator[EventDraft]:
        """把一条原始信号映射成 0..N 个事件草稿；不写库。"""

    def validate(self, draft: EventDraft) -> list[str]:
        """返回缺失/可疑字段，供质量面板展示。"""
```

### 5.2 连接器清单（按优先级）

| 连接器 | 领域 | 类型 | 认证 | 频率 | 第一版 |
|---|---|---|---|---|---|
| `rss_general` | general | RSS | 无 | 15–60 分钟 | ✅ |
| `gdelt_events` | war/crime/logistics | REST/CSV | 无 | 15 分钟 | ✅ |
| `portwatch` | logistics | REST (ArcGIS) | 无 | 周 | ✅ |
| `ucdp_ged` | war | REST | token | 月/年 | P1 |
| `opensanctions` | organized_crime/logistics | bulk/API | token | 日 | P1 |
| `oryx` | war/equipment | scrape | 无 | 日 | P1 |
| `sipri` | war/equipment | 手动/CSV | 无 | 年 | P2 |
| `patentsview` | equipment | REST | API key | 月 | P1 |
| `sam_gov` | equipment | REST | API key | 日 | P1 |
| `usaspending` | equipment | REST | 无 | 周 | P1 |
| `ted` | equipment | REST | 无 | 日 | P2 |
| `acled` | war/crime | REST | OAuth | 周 | P2 |
| `opensky` | logistics | REST | 可选账号 | 实时 | P2 |
| `aisstream` | logistics | WebSocket | key | 实时 | P2 |
| `comtrade` | logistics/equipment | REST | key | 月 | P2 |
| `manual_report` | all | 人工 | 无 | 按需 | ✅ |

### 5.3 采集器必须处理的 8 件事

1. **认证**：无 / API key / OAuth / token；token 过期自动刷新。
2. **分页**：offset、cursor、page、next_url；保存游标。
3. **限流**：每源 QPS/日额度；429 退避；优先级队列。
4. **条件请求**：ETag / Last-Modified；304 不重复下载。
5. **超时与重试**：单请求超时、指数退避、最大重试次数。
6. **原始快照**：大 payload 落盘 `data/raw/<source>/<date>/`，DB 只存路径/哈希。
7. **许可元数据**：每条 signal 带 `license` / `attribution`。
8. **可观测性**：`last_status`、`last_error`、条数、耗时；前端“数据源健康度”面板。

### 5.4 配置示例

```json
{
  "id": "gdelt_war",
  "name": "GDELT · 冲突相关事件",
  "domain": "war",
  "kind": "rest",
  "url": "https://api.gdeltproject.org/api/v2/doc/doc",
  "license": "open",
  "attribution": "The GDELT Project",
  "schedule": "*/15 * * * *",
  "config": {
    "query": "(strike OR airstrike OR shelling OR offensive OR ceasefire)",
    "countries": ["UA", "RU", "IL", "PS", "SD", "MM"],
    "max_records": 250,
    "mode": "artlist"
  }
}
```

> GDELT 的 Doc API 适合按关键词/国家拉取；如果要完整事件表，走 BigQuery 导出或每日 CSV，再按国家/事件类型过滤。

---

## 6. 处理管线

```text
fetch
  → 存 signal（原始）
  → normalize（字段映射、时间解析、地理编码、类型判定）
  → exact dedupe（fingerprint）
  → near dedupe（标题/摘要 SimHash）
  → cluster（时间/地点/实体/类型）
  → entity extraction（规则 + 地名库 + 可选 LLM）
  → entity resolution（别名/标识符/模糊匹配）
  → assess（证据强度、状态）
  → link（updates/part_of/contradicts）
  → index（SQLite FTS + 聚合表）
  → alert（规则匹配）
```

### 6.1 实体抽取

优先级：

1. **结构化字段**：数据集自带的 actor/target/location（UCDP、ACLED、GDELT、PortWatch）。
2. **词典匹配**：国家/城市/组织/人物/型号库（可复用 `global-news-timeline` 的 gazetteer）。
3. **规则**：船名（`MV ...`）、IMO/MMSI、合同号、型号（`T-90M`、`BMP-2`）、公司后缀（Ltd/Inc/LLC/SA）。
4. **LLM（可选）**：给定标题/摘要，输出 JSON（actors、targets、location、event_type、quote）；必须要求返回原文引文，且只接受能在原文中找到的字段。

### 6.2 实体解析

- 标识符完全匹配 → 直接合并。
- 别名表匹配（多语言/转写/缩写）。
- 名称规范化（大小写、去重音、去公司后缀、全半角）。
- 模糊匹配（Jaro-Winkler / token set ratio）只做候选，人工确认后写入别名表。
- 每个实体保留 `merged_from` 历史，避免误合并无法回滚。

### 6.3 地理编码

- 国家 → ISO2；城市 → 经纬度；港口 → UN/LOCODE；咽喉 → 预定义坐标。
- 优先级：数据源坐标 > 城市库 > 国家中心点。
- 不允许把“信源国家”当作“事件地点”（现有项目已经这么做，继续保持）。
- 地理精度写入 `geo_precision`，UI 用不同大小的点表示。

### 6.4 时间处理

- 统一存 UTC ISO8601；展示时转本地时区。
- 只有日期时，`time_precision=day`，`occurred_at` 设为当天 00:00 UTC，但 UI 显示“日期”。
- 未来时间钳制（超过当前时间 15 分钟按当前时间），沿用现有项目做法。
- 数据源修订时间时，保留 `first_seen_at` 与 `updated_at`。

---

## 7. UI 信息架构

### 7.1 主界面（三栏）

```text
┌──────────────┬──────────────────────────────────────┬─────────────────────┐
│ 专题 / 筛选   │ 时间线 / 地图                          │ 实体 / 证据          │
│              │                                      │                     │
│ ▸ 全部        │  [时间线] [地图] [矩阵] [对比]          │ 选中事件：           │
│ ▸ 俄乌战争    │                                      │  摘要               │
│ ▸ 中东冲突    │  08:12  ● 空袭 · 基辅 · 强证据         │  实体 chips         │
│ ▸ 拉美组织犯罪│        3 家信源 · 2 国 · 2 语          │  证据列表           │
│ ▸ 红海航运    │        [来源] [地图] [详情]            │   原文链接/存档      │
│ ▸ 某装备项目  │                                      │  相关事件           │
│              │  07:40  ● 港口挂靠 -38% · 苏伊士        │  证据强度解释        │
│ 领域 ▾        │                                      │                     │
│ 时间 ▾        │                                      │                     │
│ 国家 ▾        │                                      │                     │
│ 类型 ▾        │                                      │                     │
│ 证据强度 ▾    │                                      │                     │
└──────────────┴──────────────────────────────────────┴─────────────────────┘
```

### 7.2 关键页面

1. **专题汇总**：每个专题只展示「最新 N + 最重要 N」，其余折叠；重要度 = 置信度 + 独立来源 + 时效 + 事件类型权重。
2. **专题看板**：KPI（今日新增、强证据事件、活跃实体、异常指标）+ 时间线 + 地图 + 告警。
3. **事件详情**：结构化字段、摘要、证据列表（每家媒体标题/时间/语言/链接）、实体关系、相关事件、原始数据 JSON。
4. **实体档案**：基本信息、标识符、别名、时间线、关系图、关联事件、制裁/风险标记。
5. **地图**：点/热力/轨迹；按 `geo_precision` 区分点大小；点击聚合到事件列表。
6. **数据源健康度**：每个源的最后同步、条数、错误、延迟、许可。
7. **专题编辑器**：实体、关键词、地理围栏、事件类型、源、阈值、告警渠道。

### 7.3 交互原则

- 默认按“证据强度 + 时间”排序，不按单一媒体刷屏。
- 同一事件的多家报道折叠，展开才看。
- 任何数字都能点开看“怎么算的”。
- 任何事件都能一键跳到原文/存档。
- 移动端只保留时间线 + 事件详情 + 告警。

---

## 8. API 设计

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/events` | 事件查询：domain/type/hours/country/watchboard/q/status/min_confidence/limit/offset |
| GET | `/api/events/{id}` | 事件详情（含 signals、entities、links） |
| GET | `/api/events/{id}/evidence` | 证据链 |
| GET | `/api/entities` | 实体搜索：type/q/country |
| GET | `/api/entities/{id}` | 实体档案 + 时间线 + 关系 |
| GET | `/api/watchboards` | 专题列表 |
| POST | `/api/watchboards` | 创建/更新专题 |
| GET | `/api/watchboards/{id}/events` | 专题事件流 |
| GET | `/api/sources` | 数据源目录 + 健康度 |
| POST | `/api/refresh` | 触发同步（可指定 source） |
| GET | `/api/stats` | KPI/聚合 |
| GET | `/api/export.csv` | 按当前筛选导出 |
| GET | `/api/health` | 健康检查 |

响应中每个事件至少包含：

```json
{
  "id": "evt_...",
  "domain": "war",
  "event_type": "strike",
  "occurred_at": "2026-10-23T05:12:00Z",
  "time_precision": "hour",
  "country": "UA",
  "city": "Kyiv",
  "lat": 50.45,
  "lon": 30.52,
  "geo_precision": "city",
  "summary": "...",
  "status": "reported",
  "confidence": 0.78,
  "confidence_label": "强证据",
  "corroboration": {
    "independent_sources": 3,
    "countries": 2,
    "languages": 2,
    "official": false,
    "notes": ["2 家媒体引用同一通讯社"]
  },
  "entities": [
    {"id": "ent_ru_mo", "type": "org", "role": "actor", "name": "Russian Ministry of Defence"},
    {"id": "ent_kyiv", "type": "city", "role": "location", "name": "Kyiv"}
  ],
  "sources": [
    {"publisher": "Reuters", "url": "...", "published_at": "...", "language": "en", "archive_url": "..."}
  ]
}
```

---

## 9. 部署方案

### 9.1 方案 A：扩展现有 `global-news-timeline`（推荐）

```text
global-news-timeline/
├── server/
│   ├── app.py                 # 增加 /api/events 等路由
│   ├── events/                # 新包
│   │   ├── schema.py          # DDL + migration
│   │   ├── taxonomy.py        # 五领域分类法
│   │   ├── model.py           # EventDraft / Signal / Entity
│   │   ├── ids.py             # fingerprint
│   │   ├── store.py           # SQLite CRUD
│   │   ├── query.py           # 分面查询
│   │   ├── pipeline.py        # normalize/dedupe/cluster/link/score
│   │   ├── alerts.py
│   │   └── connectors/
│   │       ├── base.py
│   │       ├── rss_general.py
│   │       ├── gdelt.py
│   │       ├── portwatch.py
│   │       ├── ucdp.py
│   │       └── ...
│   └── ...
├── web/
│   ├── events.html            # 或把事件视图并入 index.html
│   ├── events.js
│   └── events.css
├── config/
│   ├── domains.json
│   ├── sources.json
│   └── watchboards.json
└── data/
    ├── news.db                # 复用，新增表
    └── raw/                   # 原始快照
```

优点：复用抓取、SQLite、地名库、聚类、交叉检验、前端；一个进程、一个端口、一份备份。
缺点：`app.py` 会变大，需要把事件路由拆成 blueprint 风格的模块。

### 9.2 方案 B：独立 `event-tracker` 单进程

- 端口 `8770`，独立 SQLite。
- 通过 HTTP 从 `global-news-timeline` 读文章，或共享 `news.db`（只读）。
- 适合“新闻”和“事件”生命周期不同的情况。

优点：边界清晰，互不影响。
缺点：两套服务、两份数据、重复代码。

### 9.3 方案 C：容器化扩展（多人/公网时）

```text
docker compose:
  app        (Python API + 前端静态文件)
  worker     (采集/处理队列)
  scheduler  (cron)
  postgres   (替代 SQLite)
  redis      (队列/缓存)
  meilisearch 或 elasticsearch (可选，全文检索)
```

资源估算：

| 规模 | 事件数 | 信号数 | 存储 | 内存 |
|---|---:|---:|---:|---:|
| 个人 | 1 万 | 10 万 | 0.5–2 GB | 0.5–1 GB |
| 小团队 | 10 万 | 100 万 | 5–20 GB | 2–4 GB |
| 多用户 | 100 万+ | 1000 万+ | 50 GB+ | 8–16 GB |

> 第一版不要上 Elasticsearch。SQLite FTS5 对 10 万级信号足够；真的不够再换 Meilisearch（比 ES 轻）。

### 9.4 本机落地细节

- 数据放 `<WORKSPACE>\agentworkplace3\...\data`，不占 C 盘。
- 端口避开 `8765`（现有新闻服务）、`8766`（IndexTTS）、`31821`（Lumina）。
- 备份：停服务后复制 `news.db` + `-wal`/`-shm`，或 `sqlite3 .backup`。
- 定时：沿用现有进程内调度器；或用 Windows 任务计划程序跑 `scripts/ingest_once.py`。
- 代理：本机系统代理 `127.0.0.1:7897`；抓国外源时注意 `NO_PROXY` 不要包含畸形值。

---

## 10. MVP 路线

### P0：能跑起来（第一优先）

**目标**：7 天内的事件能进库、能在时间线和地图上看、每条都有来源。

- [ ] `server/events/schema.py`：建表 + migration。
- [ ] `config/domains.json`：五领域分类法（先各 6–10 类）。
- [ ] 连接器：`rss_general`（复用现有 feeds）、`gdelt`（按国家/关键词过滤）、`portwatch`（24 咽喉 + 重点港口）。
- [ ] 归一化：GDELT/PortWatch/RSS → `EventDraft`。
- [ ] 指纹去重 + 简单聚类。
- [ ] 事件 API：`/api/events`、`/api/events/{id}`。
- [ ] 前端：事件时间线 + 点地图 + 事件详情（来源列表）。
- [ ] 一条命令启动，一个 SQLite 文件。

**验收**：
- 导入 7 天 GDELT 冲突事件（按 5–10 个国家过滤）不重复。
- PortWatch 24 个咽喉的周指标能显示同比/环比异常。
- 每条事件至少 1 个可点击来源；重复导入不新增行。
- 页面首屏 < 2 秒（1 万事件以内）。

### P1：能追踪（第二优先）

- [ ] UCDP GED 导入（版本化 + candidate）。
- [ ] OpenSanctions 导入（制裁/犯罪/海事 collection），实体匹配。
- [ ] Oryx 装备损失抓取（型号级）。
- [ ] PatentsView + SAM.gov + USAspending 连接器（装备领域）。
- [ ] 实体表 + 事件↔实体角色 + 实体档案页。
- [ ] 专题看板（保存筛选、置顶事件、KPI）。
- [ ] 告警规则（新事件、强证据、实体命中、指标阈值）+ 本地通知/Webhook。
- [ ] 证据归档（URL、抓取时间、内容哈希、可选 Wayback/本地快照）。

**验收**：
- 能建一个“红海航运”专题：实体=若干船舶/港口、地理=红海、类型=chokepoint_disruption/vessel_anomaly，触发一次告警。
- 能建一个“某型号装备”专题：专利、合同、新闻、损失事件挂在同一个 `program` 实体上。

### P2：能分析（第三优先）

- [ ] ACLED 连接器（OAuth）。
- [ ] OpenSky/AIS 关注列表（按区域/船舶）。
- [ ] UN Comtrade 贸易流。
- [ ] 事件关系（updates/part_of/contradicts）+ 时间线叙事。
- [ ] LLM 辅助抽取/摘要（本地 Ollama 优先，云端可选；必须带引文）。
- [ ] 对比视图（两个时间段/两个地区）。
- [ ] 静态导出 / 只读分享。
- [ ] 多用户认证（如需要）。

---

## 11. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| **源不稳定** | RSS 403/超时、API 改版 | 连接器隔离、退避、健康度面板、多源冗余 |
| **许可问题** | ACLED/SIPRI/OpenSanctions 商业限制 | 每条数据带 license；导出时提示；商用前取得授权 |
| **事件重复** | 同一事件多源多条目 | 指纹 + 聚类 + 人工合并/拆分 |
| **误合并** | 同地点同日不同事件被合并 | 保留 `canonical_id` 可拆分；合并需实体/类型/距离多重条件 |
| **地理错误** | 把信源国家当事件地点 | 强制 `geo_precision`；未识别就留空，不猜 |
| **时间错误** | 未来时间、时区错 | UTC 存储、未来钳制、源时间戳校验 |
| **LLM 幻觉** | 编造 actor/地点 | 只接受原文引文；结构化 schema 校验；人工复核入口 |
| **隐私** | 犯罪/组织犯罪涉及个人 | 最小化字段、角色权限、保留期、脱敏 |
| **偏见** | 只覆盖英语/西方媒体 | 多语言源、按语种/国家统计覆盖度，UI 显示“覆盖缺口” |
| **运维** | 个人机器长期跑 | 单进程、日志轮转、自动重启、备份脚本 |
| **安全** | 公网暴露、SSRF | 默认 127.0.0.1、认证、URL 白名单、参数化 SQL |

---

## 12. 需要确认的三个决策

1. **代码落点**：扩展 `global-news-timeline`（推荐），还是新建独立项目？
2. **首批领域**：五类全做，还是先做“战争 + 物流”（公开数据最全、最容易验证），再扩犯罪/组织犯罪/装备？
3. **使用场景**：个人本机研究、局域网小团队、还是要公网/多用户？这决定要不要上 Postgres/容器/认证。

确认后，从 P0 的 schema + GDELT/PortWatch/RSS 三个连接器开始实现。
