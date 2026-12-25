# -*- coding: utf-8 -*-
"""2026-11-26：Event Tracker 增加「大选 + 活跃冲突」追踪能力。

改动（全部结构化 load/dump，改前自动冷备份到 config/backups/20261126-elections/）：
1. config/domains.json      新增第六域 elections（选举与政治进程），8 事件类型，多语言关键词。
2. config/watchboards.json  原 9 板补 category；新增 12 冲突/对峙板 + 16 大选板。
3. config/feeds.json        新增约 28 条 Google News 聚合源（冲突专业媒体 + 各国选举媒体）。
4. config/keywords_i18n.json 为 elections 域补 10 种语言词典。
5. config/sources.json      GDELT focus_countries += RW/BI/OM/GY/TT。

日期依据（2026-11-26 查证）：
- 法国总统选举 2027-04-18 / 05-02（法国内政部官方通告）。
- 尼日利亚 2027-01-16 总统/国会、02-06 州长/州议会（INEC 官方，2026-02-13 发布）。
- 芬兰议会 2027-04-18（Vaalit.fi 官方日程）；肯尼亚 2027-08-10（IEBC）。
- 墨西哥众议院 2027-06-06；危地马拉 2027-06-27；蒙古总统 2027-06；安哥拉议会 2027-08-24；
  斯洛伐克 2027-09-28；阿根廷 2027-10-24（PASO 08-01）；瑞士联邦议会 2027-10-24；
  波兰议会最迟 2027-11；斯洛文尼亚总统 2027 秋；印度间接/邦选举 2027（日期滚动公布）；
  厄瓜多尔地方选举 2026-11-29（CNE 官方）。
- 冲突清单依据 2026-11-25 多源冲突追踪快照（Argus / globalnewsmap / Marshall Delpé）。
"""
from __future__ import annotations

import json
import shutil
import sys
import urllib.parse
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path("<WORKSPACE>/agentworkplace3/event-tracker")
CONFIG = ROOT / "config"
BACKUP = CONFIG / "backups" / "20261126-elections"


def load(name: str):
    return json.loads((CONFIG / name).read_text(encoding="utf-8"))


def save(name: str, data) -> None:
    path = CONFIG / name
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    print(f"saved {name}")


def backup(names: list[str]) -> None:
    BACKUP.mkdir(parents=True, exist_ok=True)
    for n in names:
        shutil.copy2(CONFIG / n, BACKUP / n)
    print("backed up:", ", ".join(names))


def gnews(q: str, hl: str, gl: str, ceid: str) -> str:
    return ("https://news.google.com/rss/search?q=" + urllib.parse.quote_plus(q)
            + f"&hl={hl}&gl={gl}&ceid={ceid}")


ELECTION_COLOR = "#ff9ecb"

WAR_TYPES = ["strike", "armed_clash", "territorial_change", "ceasefire", "mobilization",
             "arms_transfer", "equipment_loss", "casualty", "displacement",
             "infrastructure_damage", "mass_violence", "coercion", "other"]
CRIME_TYPES = ["assault", "homicide", "kidnapping", "cartel_clash", "other"]


def election_types() -> list[dict]:
    """六个域级 elections 事件类型（多语言关键词）"""
    return [
        {
            "id": "campaign", "label": "竞选活动", "label_en": "Campaign",
            "keywords": [
                "campaign rally", "campaign event", "campaign trail", "primary election",
                "party primary", "presidential primary", "caucus", "stump speech",
                "竞选活动", "竞选集会", "初选", "党团会议", "造势",
                "предвыборный митинг", "предвыборная кампания", "праймериз",
                "campagne électorale", "réunion de campagne", "primaire",
                "campaña electoral", "mitin electoral", "elecciones internas",
                "campanha eleitoral", "comício", "prévia",
                "اجتماع انتخابي", "حملة انتخابية",
                "選挙運動", "予備選挙",
            ],
        },
        {
            "id": "poll", "label": "民调", "label_en": "Poll",
            "keywords": [
                "opinion poll", "exit poll", "polling average", "survey released",
                "poll released", "poll finds", "likely voters", "polling firm",
                "民调", "出口民调", "支持率", "盖洛普",
                "опрос", "экзитпол", "exit poll",
                "sondage", "enquête électorale",
                "encuesta", "salida de urnas",
                "pesquisa eleitoral", "boca de urna",
                "استطلاع", "استطلاع الرأي",
                "世論調査", "出口調査",
            ],
        },
        {
            "id": "registration", "label": "登记/候选提名", "label_en": "Registration & rules",
            "keywords": [
                "candidate registration", "file candidacy", "nomination papers",
                "candidate list", "electoral commission", "electoral body",
                "ballot access", "voter registration", "candidate announces",
                "候选人", "候选人登记", "候选人名单", "选举委员会", "提名", "报名",
                "кандидат", "избирком", "избирательная комиссия",
                "регистрация кандидатов",
                "candidat", "liste électorale", "candidature", "parrainage",
                "candidato", "candidatura", "lista electoral",
                "candidaturas", "chapa",
                "ترشيح", "لائحة المرشحين", "اللجنة الانتخابية",
                "候補者", "立候補", "選挙管理委員会",
            ],
        },
        {
            "id": "vote", "label": "投票/开票", "label_en": "Voting day",
            "keywords": [
                "election day", "polls opened", "polls closed", "polling station",
                "polling place", "ballot boxes", "turnout", "vote counting",
                "runoff", "second round", "referendum", "voters queue",
                "投票站", "投票率", "开票", "第二轮投票", "决选", "公投", "投票日",
                "явка", "избирательные участки", "подсчет голосов", "второй тур",
                "референдум",
                "bureaux de vote", "deuxième tour", "référendum", "participation électorale",
                "centros de votación", "segunda vuelta", "referéndum", "jornada electoral",
                "urnas", "segundo turno", "referendo",
                "صناديق الاقتراع", "نسبة المشاركة", "استفتاء", "فرز الأصوات",
                "投票所", "投票率", "開票", "決選投票",
            ],
        },
        {
            "id": "result", "label": "结果/认证", "label_en": "Results & inauguration",
            "keywords": [
                "election results", "declared winner", "wins the election",
                "elected president", "sworn in", "inauguration", "certified results",
                "concedes defeat", "projected winner", "election winner",
                "胜选", "当选", "赢得选举", "选举结果", "就职", "宣誓就任", "认证结果",
                "победил на выборах", "избран", "результаты выборов", "итоги выборов",
                "вступил в должность", "инаугурация",
                "résultats de l'élection", "élu président", "investiture",
                "prestation de serment",
                "resultados electorales", "elegido", "toma de posesión",
                "resultados de la elección",
                "resultados eleitorais", "eleito", "posse",
                "نتائج الانتخابات", "أدى اليمين",
                "開票結果", "当選", "就任",
            ],
        },
        {
            "id": "election_violence", "label": "选举暴力", "label_en": "Election violence",
            "keywords": [
                "election violence", "electoral violence", "attack on polling station",
                "clashes at polling", "burned ballot", "shooting at rally", "bomb at rally",
                "选举暴力", "投票站袭击", "竞选活动遇袭",
                "насилие на выборах", "нападение на участок",
                "violence électorale", "attaque contre un bureau de vote",
                "violencia electoral", "ataque a un centro de votación",
                "violência eleitoral",
                "عنف انتخابي",
                "選挙暴力",
            ],
        },
        {
            "id": "fraud_claim", "label": "舞弊/干预指控", "label_en": "Fraud & interference",
            "keywords": [
                "electoral fraud", "voting irregularities", "election interference",
                "vote rigging", "ballot stuffing", "meddling in election",
                "fraud allegations",
                "选举舞弊", "干预选举", "选票造假", "废票争议",
                "фальсификация выборов", "вмешательство в выборы", "нарушения на выборах",
                "fraude électorale", "ingérence électorale", "irrégularités",
                "fraude electoral", "ingerencia electoral", "irregularidades",
                "fraude eleitoral",
                "تزوير الانتخابات", "دخول الانتخابات",
                "選挙不正", "選挙違反",
            ],
        },
        {
            "id": "other", "label": "其他选举动态", "label_en": "Other electoral",
            "keywords": [
                "referendum result", "transitional government", "transitional council",
                "election observation", "dispute over the vote",
                "公投", "过渡政府", "选举监督",
                "референдум", "переходное правительство",
                "référendum", "gouvernement transitoire",
                "referéndum", "gobierno de transición",
                "referendo", "governo transitório",
                "استفتاء", "حكومة انتقالية",
                "移行政府", "選挙監視",
            ],
        },
    ]


ELECTION_DOMAIN = {
    "label": "选举与政治进程",
    "label_en": "Elections & politics",
    "color": ELECTION_COLOR,
    "description": "各国大选与公投：竞选、登记、投票、计票认证、选举暴力与舞弊指控、过渡安排。",
    "event_types": election_types(),
}

ALL_ELECTION_TYPES = [t["id"] for t in ELECTION_DOMAIN["event_types"]]


# ---------------------------------------------------------------- 看板
CONFLICT_BOARDS = [
    {
        "id": "sudan-war", "name": "苏丹内战", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["SD"], "event_types": WAR_TYPES,
            "keywords": ["sudan", "sudanese", "rsf", "saf", "darfur", "khartoum",
                         "rapid support forces", "sudanese armed forces", "el fasher",
                         "苏丹", "喀土穆", "达尔富尔", "快速支援部队",
                         "السودان", "الدعم السريع"],
            "min_confidence": 0,
        },
    },
    {
        "id": "myanmar-civil-war", "name": "缅甸内战", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["MM"], "event_types": WAR_TYPES,
            "keywords": ["myanmar", "burma", "junta", "arakan army", "rakhine", "kachin",
                         "shan", "mndaa", "mandalay", "naypyidaw", "sagaing",
                         "缅甸", "军政府", "若开军", "克钦", "曼德勒",
                         "мьянма", "хунта"],
            "min_confidence": 0,
        },
    },
    {
        "id": "drc-m23", "name": "刚果（金）东部 · M23", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["CD", "RW", "BI", "UG"], "event_types": WAR_TYPES,
            "keywords": ["m23", "congo", "goma", "bukavu", "kivu", "kinshasa", "rwanda",
                         "rwandan", "ituri", "bunia", "adf", "codeco",
                         "刚果", "北基伍", "南基伍", "戈马", "卢旺达", "布隆迪",
                         "конго", "руанда", "м23"],
            "min_confidence": 0,
        },
    },
    {
        "id": "haiti-gangs", "name": "海地帮派战争", "domain": "crime", "category": "conflict",
        "definition": {
            "countries": ["HT"], "event_types": CRIME_TYPES,
            "keywords": ["haiti", "haitian", "port-au-prince", "gang", "viv ansanm",
                         "gang suppression force", "artibonite", "martissant",
                         "海地", "太子港", "帮派",
                         "haïti", "gangs"],
            "min_confidence": 0,
        },
    },
    {
        "id": "sahel-jihadist", "name": "萨赫勒圣战暴乱", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["ML", "BF", "NE", "MR"], "event_types": WAR_TYPES,
            "keywords": ["sahel", "mali", "burkina faso", "burkinabe", "niger army", "jnim",
                         "katiba", "ouagadougou", "bamako", "niamey", "sahara",
                         "萨赫勒", "马里", "布基纳法索", "尼日尔",
                         "сахель", "мали", "буркина"],
            "min_confidence": 0,
        },
    },
    {
        "id": "iran-us-israel-war", "name": "美伊以战争 · 霍尔木兹", "domain": "war",
        "category": "conflict",
        "definition": {
            "countries": ["IR", "OM", "AE"], "event_types": WAR_TYPES,
            "keywords": ["hormuz", "strait of hormuz", "tanker", "irgc", "iran", "iranian",
                         "tehran", "naval mine", "us navy", "oil tanker", "escorted tanker",
                         "muscat",
                         "美伊", "油轮", "霍尔木兹", "伊朗",
                         "ормузский", "танкер", "иран",
                         "هرمز", "ناقلة", "إيران"],
            "min_confidence": 0,
        },
    },
    {
        "id": "ethiopia-tigray", "name": "埃塞俄比亚战争", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["ET", "ER"], "event_types": WAR_TYPES,
            "keywords": ["ethiopia", "ethiopian", "tigray", "tplf", "pfdj", "eritrea",
                         "asmara", "addis", "amhara", "mekelle",
                         "埃塞俄比亚", "提格雷", "厄立特里亚", "阿姆哈拉",
                         "эфиопия", "тыграй"],
            "min_confidence": 0,
        },
    },
    {
        "id": "somalia-alshabaab", "name": "索马里 · 青年党", "domain": "war",
        "category": "conflict",
        "definition": {
            "countries": ["SO"], "event_types": WAR_TYPES,
            "keywords": ["somalia", "somali", "al-shabaab", "al shabaab", "mogadishu",
                         "shabelle", "au mission", "banooda", "puntland",
                         "索马里", "青年党", "摩加迪沙",
                         "الصومال", "الشباب", "مقديشو"],
            "min_confidence": 0,
        },
    },
    {
        "id": "afpakistan-border", "name": "阿巴边境冲突", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["AF", "PK"], "event_types": WAR_TYPES,
            "keywords": ["afghanistan", "afghan", "pakistan", "pakistani", "ttp", "durand",
                         "torkham", "khyber", "kurram",
                         "阿富汗", "巴基斯坦", "边境",
                         "афганистан", "пакистан"],
            "min_confidence": 0,
        },
    },
    {
        "id": "taiwan-strait", "name": "台海对峙", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["TW", "CN"], "event_types": WAR_TYPES,
            "keywords": ["taiwan", "taiwanese", "taipei", "pla", "adiz", "kinmen", "matsu",
                         "military exercise", "incursion", "strait",
                         "台海", "台湾", "解放军", "军演", "海峡",
                         "тайвань", "китай"],
            "min_confidence": 0,
        },
    },
    {
        "id": "south-china-sea", "name": "南海对峙", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["PH", "CN", "VN", "MY", "TW"], "event_types": WAR_TYPES,
            "keywords": ["south china sea", "second thomas", "sabina", "scarborough",
                         "philippine", "philippines", "manila", "vietnam", "hanoi",
                         "coast guard", "reef", "mischief",
                         "南海", "菲律宾", "越南", "海警", "仁爱礁", "黄岩岛",
                         "южно-китайское море", "филиппины"],
            "min_confidence": 0,
        },
    },
    {
        "id": "venezuela-standoff", "name": "委内瑞拉对峙", "domain": "war", "category": "conflict",
        "definition": {
            "countries": ["VE", "GY", "TT"], "event_types": WAR_TYPES,
            "keywords": ["venezuela", "venezuelan", "maduro", "caracas", "essequibo",
                         "guyana", "trinidad", "caribbean", "drug boat", "maritime strike",
                         "委内瑞拉", "马杜罗", "加拉加斯", "加勒比",
                         "венесуэла", "каракас"],
            "min_confidence": 0,
        },
    },
]

ELECTION_BOARDS = [
    {
        "id": "elections-dashboard", "name": "大选季总览（2026-12 → 2027-11）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["election", "electoral", "presidential election",
                         "parliamentary election", "ballot", "referendum", "primary",
                         "选举", "大选", "公投", "初选", "峰运",  # placeholder removed below
                         "выборы", "референдум", "избирательный",
                         "élection", "électoral", "présidentielle", "législatives",
                         "elecciones", "electoral", "referéndum",
                         "eleção", "eleições", "eleitoral", "referendo",
                         "انتخابات", "استفتاء",
                         "選挙", "wahl", "elezione", "wybory", "seçim", "בחירות",
                         "선거"],
            "min_confidence": 0,
        },
    },
    {
        "id": "ecuador-elections", "name": "厄瓜多尔 · 地方选举（2026-11-29）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["ecuador", "ecuadorian", "noboa", "cne", "quito", "guayaquil",
                         "seccionales", "prefecto", "alcalde", "cpccs",
                         "厄瓜多尔", "基多", "地方选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "nigeria-election", "name": "尼日利亚 · 大选（2027-01-16 总统 / 02-06 州）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["nigeria", "nigerian", "inec", "tinubu", "atiku", "obi",
                         "kwankwaso", "abuja", "lagos", "apc", "pdp",
                         "presidential primary",
                         "尼日利亚", "大选",
                         "انتخابات نيجيريا"],
            "min_confidence": 0,
        },
    },
    {
        "id": "france-presidentielle", "name": "法国 · 总统选举（2027-04-18 / 05-02）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["france", "french", "française", "présidentielle",
                         "élection présidentielle", "primaires", "rassemblement national",
                         "renaissance", "le pen", "macron",
                         "法国", "总统选举", "爱丽舍宫"],
            "min_confidence": 0,
        },
    },
    {
        "id": "finland-parliament", "name": "芬兰 · 议会选举（2027-04-18）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["finland", "finnish", "eduskunta", "helsinki", "kokoomus",
                         "parlamenttivaalit", "vaalit", "ehdokas",
                         "芬兰", "议会选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "mexico-midterms", "name": "墨西哥 · 中期选举（2027-06-06）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["mexico", "mexican", "sheinbaum", "morena", "diputados",
                         "congreso", "elecciones intermedias",
                         "墨西哥", "中期选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "guatemala-election", "name": "危地马拉 · 大选（2027-06-27）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["guatemala", "guatemalan", "ciudad de guatemala",
                         "elecciones generales",
                         "危地马拉", "大选"],
            "min_confidence": 0,
        },
    },
    {
        "id": "mongolia-president", "name": "蒙古 · 总统选举（2027 年年中，日期未定）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["mongolia", "mongolian", "ulaanbaatar", "khurelsukh",
                         "蒙古", "总统选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "kenya-election", "name": "肯尼亚 · 大选（2027-08-10）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["kenya", "kenyan", "iebc", "nairobi", "azimio", "uda", "ruto",
                         "odinga",
                         "肯尼亚", "大选"],
            "min_confidence": 0,
        },
    },
    {
        "id": "angola-election", "name": "安哥拉 · 议会选举（2027-08-24）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["angola", "angolan", "mpla", "unita", "luanda",
                         "安哥拉", "议会选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "slovakia-election", "name": "斯洛伐克 · 议会选举（2027-09-28）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["slovakia", "slovak", "bratislava", "fico", "smer",
                         "parlamentné voľby",
                         "斯洛伐克", "议会选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "argentina-election", "name": "阿根廷 · 大选（2027-10-24，PASO 08-01）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["argentina", "argentine", "milei", "kirchner", "peronist",
                         "paso", "buenos aires", "cámara de diputados",
                         "阿根廷", "大选", "初选"],
            "min_confidence": 0,
        },
    },
    {
        "id": "switzerland-election", "name": "瑞士 · 联邦选举（2027-10-24）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["switzerland", "swiss", "bern", "nationalrat", "ständerat",
                         "wahlen", "bundesversammlung", "suisse", "élections fédérales",
                         "瑞士", "联邦选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "slovenia-election", "name": "斯洛文尼亚 · 总统选举（2027 秋，日期未定）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["slovenia", "slovenian", "ljubljana", "predsedniške", "volitve",
                         "斯洛文尼亚", "总统选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "poland-election", "name": "波兰 · 议会选举（2027，最迟 11 月）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["poland", "polish", "warsaw", "sejm", "tusk", "law and justice",
                         "civic platform", "wybory", "parlamentarne",
                         "波兰", "议会选举"],
            "min_confidence": 0,
        },
    },
    {
        "id": "india-elections", "name": "印度 · 邦议会与间接选举（2027，日期滚动公布）",
        "domain": "elections", "category": "election",
        "definition": {
            "event_types": ALL_ELECTION_TYPES,
            "keywords": ["india", "indian", "bjp", "modi", "assembly elections",
                         "election commission",
                         "印度", "邦议会", "选举"],
            "min_confidence": 0,
        },
    },
]


def _clean(kws: list[str]) -> list[str]:
    out = []
    seen = set()
    for k in kws:
        k = str(k).strip()
        if not k or k.lower() in seen:
            continue
        if "?" in k:  # 残留占位
            continue
        seen.add(k.lower())
        out.append(k)
    return out


for b in CONFLICT_BOARDS + ELECTION_BOARDS:
    b["definition"]["keywords"] = _clean(b["definition"]["keywords"])


def feat(fid, name, publisher, q, homepage, country, language, ownership,
         domain_hint, hl="en-US", gl="US", ceid="US:en"):
    return {
        "id": fid, "name": name, "publisher": publisher,
        "url": gnews(q, hl, gl, ceid), "homepage": homepage,
        "country": country, "language": language, "ownership": ownership,
        "kind": "aggregator", "category_hint": None, "domain_hint": domain_hint,
        "refresh_minutes": 90, "max_items": 30, "enabled": True,
    }


NEW_FEEDS = [
    # --- 冲突/对峙专业源 ---
    feat("sudantribune", "Sudan Tribune", "Sudan Tribune", "site:sudantribune.com",
         "https://www.sudantribune.com/", "SD", "en", "private", "war"),
    feat("irrawaddy", "The Irrawaddy", "The Irrawaddy", "site:irrawaddy.com",
         "https://www.irrawaddy.com/", "MM", "en", "private", "war"),
    feat("radiookapi", "Radio Okapi", "Radio Okapi", "site:radiookapi.net",
         "https://www.radiookapi.net/", "CD", "fr", "private", "war"),
    feat("newtimes-rwanda", "The New Times (RW)", "The New Times", "site:newtimes.co.rw",
         "https://www.newtimes.co.rw/", "RW", "en", "private", "war"),
    feat("haitilibre", "HaitiLibre", "HaitiLibre", "site:haitilibre.com",
         "https://www.haitilibre.com/", "HT", "fr", "private", "crime"),
    feat("rfi-sahel", "RFI · Sahel", "RFI", "(sahel) site:rfi.fr",
         "https://www.rfi.fr/", "ML", "fr", "private", "war"),
    feat("irna-en", "IRNA (EN)", "Islamic Republic News Agency", "site:irna.ir",
         "https://en.irna.ir/", "IR", "en", "official", "war"),
    feat("tehrantimes", "Tehran Times", "Tehran Times", "site:tehrantimes.com",
         "https://www.tehrantimes.com/", "IR", "en", "official", "war"),
    feat("dawn-pakistan", "Dawn", "Dawn", "site:dawn.com",
         "https://www.dawn.com/", "PK", "en", "private", "war"),
    feat("tolonews", "TOLOnews", "TOLOnews", "site:tolonews.com",
         "https://www.tolonews.com/", "AF", "en", "private", "war"),
    feat("sonna", "SONNA", "Somali National News Agency", "site:sonna.so",
         "https://sonna.so/en/", "SO", "en", "official", "war"),
    feat("addisstandard", "Addis Standard", "Addis Standard", "site:addisstandard.com",
         "https://addisstandard.com/", "ET", "en", "private", "war"),
    feat("venezuela-eluniversal", "El Universal (VE)", "El Universal", "site:eluniversal.com",
         "https://www.eluniversal.com/", "VE", "es", "private", "war"),
    feat("focustaiwan", "Focus Taiwan (CNA EN)", "Focus Taiwan", "site:focustaiwan.tw",
         "https://focustaiwan.tw/", "TW", "en", "private", "war"),
    feat("philstar", "Philstar", "Philstar", "site:philstar.com",
         "https://www.philstar.com/", "PH", "en", "private", "war"),
    # --- 各国选举源（未来 12 个月有全国性投票的国家）---
    feat("inec-official", "INEC Nigeria", "Independent National Electoral Commission",
         "site:inecnigeria.org", "https://www.inecnigeria.org/", "NG", "en", "official",
         "elections", hl="en-NG", gl="NG", ceid="NG:en"),
    feat("thecable-ng", "TheCable", "TheCable", "site:thecable.ng",
         "https://www.thecable.ng/", "NG", "en", "private", "elections",
         hl="en-NG", gl="NG", ceid="NG:en"),
    feat("primicias-ec", "Primicias", "Primicias", "site:primicias.ec",
         "https://www.primicias.ec/", "EC", "es", "private", "elections",
         hl="es-EC", gl="EC", ceid="EC:es"),
    feat("lemonde-elex", "Le Monde", "Le Monde",
         "(élection présidentielle) site:lemonde.fr", "https://www.lemonde.fr/",
         "FR", "fr", "private", "elections", hl="fr-FR", gl="FR", ceid="FR:fr"),
    feat("yle-fi", "YLE", "Finnish Broadcasting Company", "site:yle.fi",
         "https://yle.fi/", "FI", "fi", "public", "elections",
         hl="fi-FI", gl="FI", ceid="FI:fi"),
    feat("eluniversal-mx", "El Universal (MX)", "El Universal", "site:eluniversal.com.mx",
         "https://www.eluniversal.com.mx/", "MX", "es", "private", "elections",
         hl="es-MX", gl="MX", ceid="MX:es"),
    feat("milenio-mx", "Milenio", "Milenio", "site:milenio.com",
         "https://www.milenio.com/", "MX", "es", "private", "elections",
         hl="es-MX", gl="MX", ceid="MX:es"),
    feat("prensalibre-gt", "Prensa Libre", "Prensa Libre", "site:prensalibre.com",
         "https://www.prensa.com/", "GT", "es", "private", "elections",
         hl="es-GT", gl="GT", ceid="GT:es"),
    feat("montsame-mn", "Montsame", "MONTSAME News Agency", "site:montsame.mn",
         "https://montsame.mn/en", "MN", "en", "official", "elections",
         hl="en-US", gl="MN", ceid="US:en"),
    feat("nation-ke", "Nation Africa", "Nation Media Group", "site:nation.africa",
         "https://nation.africa/", "KE", "en", "private", "elections",
         hl="en-KE", gl="KE", ceid="KE:en"),
    feat("standard-ke", "The Standard (KE)", "The Standard", "site:standardmedia.co.ke",
         "https://www.standardmedia.co.ke/", "KE", "en", "private", "elections",
         hl="en-KE", gl="KE", ceid="KE:en"),
    feat("verangola-ao", "VERAngola", "VERAngola", "site:verangola.net",
         "https://verangola.net/", "AO", "pt", "private", "elections",
         hl="pt-AO", gl="AO", ceid="AO:pt"),
    feat("angop-ao", "ANGOP", "Angola Press Agency", "site:angop.ao",
         "https://www.angop.ao/", "AO", "pt", "official", "elections",
         hl="pt-AO", gl="AO", ceid="AO:pt"),
    feat("sme-sk", "SME.sk", "SME", "site:sme.sk", "https://domov.sme.sk/",
         "SK", "sk", "private", "elections", hl="sk-SK", gl="SK", ceid="SK:sk"),
    feat("tvn24-pl", "TVN24", "TVN24", "site:tvn24.pl", "https://tvn24.pl/",
         "PL", "pl", "private", "elections", hl="pl-PL", gl="PL", ceid="PL:pl"),
    feat("onet-pl", "Onet Wiadomości", "Onet", "site:onet.pl",
         "https://wiadomosci.onet.pl/", "PL", "pl", "private", "elections",
         hl="pl-PL", gl="PL", ceid="PL:pl"),
    feat("clarin-ar", "Clarín", "Clarín", "site:clarin.com",
         "https://www.clarin.com/", "AR", "es", "private", "elections",
         hl="es-AR", gl="AR", ceid="AR:es"),
    feat("infobae-elections", "Infobae", "Infobae", "(elecciones) site:infobae.com",
         "https://www.infobae.com/", "AR", "es", "private", "elections",
         hl="es-AR", gl="AR", ceid="AR:es"),
    feat("srf-ch", "SRF", "Schweizer Radio und Fernsehen", "site:srf.ch",
         "https://www.srf.ch/", "CH", "de", "public", "elections",
         hl="de-CH", gl="CH", ceid="CH:de"),
    feat("rtvslo-si", "RTV Slovenija", "Radiotelevizija Slovenija", "site:rtvslo.si",
         "https://www.rtvslo.si/", "SI", "sl", "public", "elections",
         hl="sl-SI", gl="SI", ceid="SI:sl"),
    feat("sta-si", "STA", "Slovenian Press Agency", "site:sta.si",
         "https://www.sta.si/", "SI", "sl", "private", "elections",
         hl="sl-SI", gl="SI", ceid="SI:sl"),
    feat("thehindu-in", "The Hindu", "The Hindu", "(election) site:thehindu.com",
         "https://www.thehindu.com/", "IN", "en", "private", "elections",
         hl="en-IN", gl="IN", ceid="IN:en"),
    feat("indianexpress-in", "Indian Express", "Indian Express",
         "(election) site:indianexpress.com", "https://indianexpress.com/",
         "IN", "en", "private", "elections", hl="en-IN", gl="IN", ceid="IN:en"),
]


ELECTIONS_I18N = {
    "en": {
        "domain": {"elections": ["election", "electoral", "ballot", "polling",
                                 "electoral commission", "vote counting",
                                 "election day", "campaign trail"]},
        "types": {},
    },
    "zh": {
        "domain": {"elections": ["选举", "大选", "投票", "竞选", "公投",
                                 "选举委员会", "开票", "选情"]},
        "types": {},
    },
    "ru": {
        "domain": {"elections": ["выборы", "избирательный", "избирком", "голосование",
                                 "плебисцит"]},
        "types": {},
    },
    "fr": {
        "domain": {"elections": ["élection", "électoral", "bureau de vote", "campagne",
                                 "référendum", "candidat", "investiture"]},
        "types": {},
    },
    "es": {
        "domain": {"elections": ["elecciones", "electoral", "votación", "campaña",
                                 "referéndum", "candidato"]},
        "types": {},
    },
    "pt": {
        "domain": {"elections": ["eleições", "eleitoral", "votação", "campanha",
                                 "referendo", "candidato"]},
        "types": {},
    },
    "ar": {
        "domain": {"elections": ["انتخابات", "اقتراع", "ملتقى", "تصويت",
                                 "اللجنة الانتخابية"]},
        "types": {},
    },
    "ja": {
        "domain": {"elections": ["選挙", "投票", "開票", "選挙区", "候補者"]},
        "types": {},
    },
}


CATEGORY_FOR_EXISTING = {
    "ukraine-war": "conflict",
    "middle-east-conflict": "conflict",
    "global-conflict": "conflict",
    "latam-organized-crime": "crime",
    "global-crime": "crime",
    "global-organized-crime": "crime",
    "red-sea-shipping": "logistics",
    "global-logistics": "logistics",
    "advanced-equipment": "equipment",
}


def main() -> None:
    print("== Event Tracker 2026-11-26 elections & conflicts upgrade ==")
    backup(["domains.json", "watchboards.json", "feeds.json",
            "keywords_i18n.json", "sources.json"])

    # 1) domains.json
    dom = load("domains.json")
    if "elections" not in dom["domains"]:
        dom["domains"]["elections"] = ELECTION_DOMAIN
        save("domains.json", dom)
        print("domains.json: +elections domain (8 event types)")
    else:
        print("domains.json: elections already present, skip")

    # 2) watchboards.json
    wb = load("watchboards.json")
    existing_ids = {x["id"] for x in wb["watchboards"]}
    new_boards = []
    for b in wb["watchboards"]:
        b.setdefault("category", CATEGORY_FOR_EXISTING.get(b["id"], "other"))
        new_boards.append(b)
    added = 0
    for b in CONFLICT_BOARDS + ELECTION_BOARDS:
        if b["id"] in existing_ids:
            for nb in new_boards:
                if nb["id"] == b["id"]:
                    nb["category"] = b.get("category", "other")
            continue
        new_boards.append(b)
        added += 1
    wb["watchboards"] = new_boards
    save("watchboards.json", wb)
    print(f"boards: existing categorized, +{added} added, total {len(new_boards)}")

    # 3) feeds.json
    fs = load("feeds.json")
    have_ids = {f["id"] for f in fs["feeds"]}
    have_urls = {f["url"] for f in fs["feeds"]}
    to_add = [f for f in NEW_FEEDS
              if f["id"] not in have_ids and f["url"] not in have_urls]
    fs["feeds"].extend(to_add)
    save("feeds.json", fs)
    print(f"feeds: +{len(to_add)} added, total {len(fs['feeds'])}")

    # 4) keywords_i18n.json
    i18n = load("keywords_i18n.json")
    langs = i18n.setdefault("languages", {})
    for code, pack in ELECTIONS_I18N.items():
        target = langs.setdefault(code, {})
        dom_map = target.setdefault("domain", {})
        for dname, words in pack.get("domain", {}).items():
            dom_map[dname] = sorted(set(dom_map.get(dname, [])) | set(words))
        type_map = target.setdefault("types", {})
        for tname, words in pack.get("types", {}).items():
            type_map[tname] = sorted(set(type_map.get(tname, [])) | set(words))
    save("keywords_i18n.json", i18n)
    print("keywords_i18n: elections packs for", ", ".join(ELECTIONS_I18N))

    # 5) gdelt focus countries
    src = load("sources.json")
    sl = src.get("sources", src) if isinstance(src, dict) else src
    touched = False
    for s in sl:
        if s.get("kind") == "gdelt":
            fc = (s.get("config") or {}).setdefault("focus_countries", [])
            for c in ["RW", "BI", "OM", "GY", "TT"]:
                if c not in fc:
                    fc.append(c)
                    touched = True
            print("gdelt focus countries ->", len(fc))
    save("sources.json", src)
    print("dom update gdelt:", touched)
    print("done")


if __name__ == "__main__":
    raise SystemExit(main())
