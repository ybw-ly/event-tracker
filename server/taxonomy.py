# -*- coding: utf-8 -*-
"""Five-domain taxonomy, text classification and entity extraction."""
from __future__ import annotations

import re
from functools import lru_cache

from . import config
from .textutil import (
    normalize_text, phrase_in, detect_language, safe_float, tokens,
)

DOMAIN_ORDER = ["war", "crime", "organized_crime", "logistics", "equipment"]

DOMAIN_KEYWORDS = {
    "war": ["war", "conflict", "military", "troops", "army", "forces", "airstrike", "ceasefire",
            "战争", "冲突", "军事", "军队", "空袭", "停火", "война", "конфликт", "армия",
            "guerra", "conflicto", "ejército", "حرب", "صراع", "جيش",
            "guerre", "conflit", "armée", "guerra", "conflito", "exército",
            "війна", "конфлікт", "армія", "戦争", "紛争", "軍"],
    "crime": ["crime", "criminal", "police", "murder", "arrest", "court",
              "犯罪", "刑事", "警察", "谋杀", "逮捕", "法院",
              "преступление", "полиция", "убийство", "арест", "суд",
              "crimen", "policía", "asesinato", "arresto", "tribunal",
              "جريمة", "شرطة", "قتل", "اعتقال", "محكمة",
              "crime", "police", "meurtre", "arrestation", "tribunal",
              "crime", "polícia", "assassinato", "prisão", "tribunal",
              "злочин", "поліція", "вбивство", "арешт", "суд",
              "犯罪", "警察", "殺人", "逮捕", "裁判"],
    "organized_crime": ["organized crime", "cartel", "mafia", "gang", "smuggling",
                        "trafficking", "money laundering", "sanctions",
                        "组织犯罪", "有组织犯罪", "卡特尔", "黑手党", "黑帮", "走私",
                        "贩运", "洗钱", "制裁",
                        "организованная преступность", "картель", "мафия", "банда",
                        "контрабанда", "отмывание денег", "санкции",
                        "crimen organizado", "cártel", "mafia", "pandilla",
                        "contrabando", "lavado de dinero", "sanciones",
                        "جريمة منظمة", "كارتل", "مافيا", "عصابة", "تهريب",
                        "غسيل الأموال", "عقوبات",
                        "crime organisé", "cartel", "mafia", "gang", "contrebande",
                        "blanchiment", "sanctions",
                        "crime organizado", "cartel", "máfia", "gangue", "contrabando",
                        "lavagem de dinheiro", "sanções",
                        "організована злочинність", "картель", "мафія", "банда",
                        "контрабанда", "відмивання грошей", "санкції",
                        "組織犯罪", "カルテル", "マフィア", "密輸", "資金洗浄"],
    "logistics": ["port", "shipping", "vessel", "cargo", "container", "trade",
                  "supply chain", "chokepoint", "port congestion",
                  "港口", "航运", "船舶", "货物", "集装箱", "贸易", "供应链",
                  "咽喉要道", "港口拥堵",
                  "порт", "судоходство", "судно", "груз", "контейнер", "торговля",
                  "цепочка поставок", "пробка в порту",
                  "puerto", "envío", "buque", "carga", "contenedor", "comercio",
                  "cadena de suministro", "congestión portuaria",
                  "ميناء", "شحن", "سفينة", "بضائع", "حاوية", "تجارة",
                  "سلسلة التوريد", "ازدحام الميناء",
                  "port", "expédition", "navire", "cargaison", "conteneur", "commerce",
                  "chaîne d'approvisionnement", "congestion portuaire",
                  "porto", "navio", "carga", "contêiner", "comércio",
                  "cadeia de suprimentos", "congestionamento portuário",
                  "порт", "судно", "вантаж", "контейнер", "торгівля",
                  "ланцюг поставок", "затор у порту",
                  "港湾", "海運", "船舶", "貨物", "コンテナ", "貿易", "サプライチェーン"],
    "equipment": ["weapon", "missile", "drone", "fighter jet", "tank", "radar",
                  "patent", "contract", "tender", "production line", "chip",
                  "武器", "导弹", "无人机", "战斗机", "坦克", "雷达",
                  "专利", "合同", "招标", "生产线", "芯片",
                  "оружие", "ракета", "беспилотник", "истребитель", "танк", "радар",
                  "патент", "контракт", "тендер", "производственная линия", "чип",
                  "arma", "misil", "dron", "caza", "tanque", "radar",
                  "patente", "contrato", "licitación", "línea de producción", "chip",
                  "سلاح", "صاروخ", "طائرة بدون طيار", "مقاتلة", "دبابة", "رادار",
                  "براءة اختراع", "عقد", "مناقصة", "خط إنتاج", "رقاقة",
                  "arme", "missile", "drone", "chasseur", "char", "radar",
                  "brevet", "contrat", "appel d'offres", "ligne de production", "puce",
                  "arma", "míssil", "drone", "caça", "tanque", "radar",
                  "patente", "contrato", "licitação", "linha de produção", "chip",
                  "зброя", "ракета", "безпілотник", "винищувач", "танк", "радар",
                  "патент", "контракт", "тендер", "виробнича лінія", "чіп",
                  "武器", "ミサイル", "ドローン", "戦闘機", "戦車", "レーダー",
                  "特許", "契約", "入札", "生産ライン", "半導体"],
}


# Context words that must be present before an ambiguous event type is accepted.
# This is the main precision guard against "battle lines", "abortion protest",
# "federal raid" and similar headline false positives.
CONTEXT_KEYWORDS = {
    "war": [
        "war", "conflict", "military", "troops", "army", "armed forces", "airstrike",
        "air strike", "missile", "drone", "drones", "rocket attack", "rocket attacks",
        "rockets", "shelling", "shelled", "bombardment",
        "ceasefire", "frontline", "front line", "militia", "rebel",
        "insurgent", "paramilitary", "houthi", "hezbollah", "hamas", "taliban", "isis",
        "wagner", "ansar allah", "sanctions", "sanction", "sanctioned",
        "armed forces", "forces",
        "战争", "冲突", "军事", "军队", "武装", "空袭", "导弹", "无人机", "炮击", "轰炸",
        "停火", "战斗", "交火", "前线", "民兵", "叛军", "胡塞", "真主党", "哈马斯",
        "塔利班", "制裁",
        "война", "конфликт", "армия", "военные", "ракета", "беспилотник", "обстрел",
        "бомбардировка", "перемирие", "наступление", "бой", "ополчение", "повстанцы",
        "хуситы", "хезболла", "хамас", "талибан", "санкции",
        "guerra", "conflicto", "ejército", "fuerzas armadas", "misil", "dron",
        "bombardeo", "alto el fuego", "milicia", "rebelde",
        "hutí", "hezbolá", "hamás", "sanciones",
        "guerra", "conflito", "exército", "forças armadas", "míssil", "drone",
        "bombardeio", "cessar-fogo", "milícia", "rebelde",
        "sanções",
        "حرب", "صراع", "جيش", "قوات مسلحة", "صاروخ", "طائرة بدون طيار", "قصف",
        "وقف إطلاق النار", "هجوم", "معركة", "ميليشيا", "متمرد", "حوثي", "حزب الله",
        "حماس", "طالبان", "عقوبات",
        "guerre", "conflit", "armée", "forces armées", "missile", "drone",
        "bombardement", "cessez-le-feu", "milice", "rebelle",
        "houthi", "hezbollah", "hamas", "taliban", "sanctions",
        "війна", "конфлікт", "армія", "збройні сили", "ракета", "безпілотник",
        "обстріл", "бомбардування", "перемир'я", "наступ", "бій", "ополчення",
        "повстанці", "хусити", "хезболла", "хамас", "талібан", "санкції",
        "戦争", "紛争", "軍", "軍隊", "ミサイル", "ドローン", "空爆", "停戦", "戦闘",
        "民兵", "反乱軍", "制裁",
    ],
    "crime": [
        "police", "crime", "criminal", "murder", "homicide", "arrest", "arrests",
        "arrested", "charged", "court",
        "prosecutor", "judge", "investigation", "suspect", "drug", "kidnapping",
        "robbery", "fraud", "corruption", "bribery", "prison", "sentence",
        "警察", "犯罪", "刑事", "谋杀", "凶杀", "逮捕", "法院", "检察官", "调查",
        "嫌疑人", "毒品", "绑架", "抢劫", "诈骗", "腐败", "贿赂", "监狱", "判刑",
        "полиция", "преступление", "убийство", "арест", "суд", "прокурор",
        "расследование", "подозреваемый", "наркотики", "похищение", "ограбление",
        "мошенничество", "коррупция", "взятка", "тюрьма", "приговор",
        "policía", "crimen", "asesinato", "arresto", "tribunal", "fiscal",
        "investigación", "sospechoso", "droga", "secuestro", "robo", "fraude",
        "corrupción", "soborno", "prisión", "sentencia",
        "شرطة", "جريمة", "قتل", "اعتقال", "محكمة", "تحقيق", "مشتبه به", "مخدرات",
        "اختطاف", "سرقة", "احتيال", "فساد", "رشوة", "سجن", "حكم",
        "police", "crime", "meurtre", "arrestation", "tribunal", "enquête", "suspect",
        "drogue", "enlèvement", "vol", "fraude", "corruption", "prison", "peine",
        "polícia", "crime", "assassinato", "prisão", "tribunal", "investigação",
        "suspeito", "droga", "sequestro", "roubo", "fraude", "corrupção", "prisão",
        "sentença",
        "поліція", "злочин", "вбивство", "арешт", "суд", "прокурор", "розслідування",
        "підозрюваний", "наркотики", "викрадення", "пограбування", "шахрайство",
        "корупція", "хабар", "в'язниця", "вирок",
        "警察", "犯罪", "殺人", "逮捕", "裁判", "捜査", "容疑者", "麻薬", "誘拐",
        "強盗", "詐欺", "汚職", "賄賂", "刑務所",
    ],
    "organized_crime": [
        "cartel", "mafia", "gang", "organized crime", "syndicate", "smuggling",
        "trafficking", "money laundering", "kingpin", "narcotics", "drug cartel",
        "crime network", "cocaine", "heroin", "fentanyl", "methamphetamine",
        "黑帮", "卡特尔", "黑手党", "有组织犯罪", "走私", "贩运",
        "洗钱", "毒枭", "犯罪集团", "蛇头",
        "картель", "мафия", "банда", "организованная преступность", "контрабанда",
        "отмывание денег", "наркокартель",
        "cártel", "mafia", "pandilla", "crimen organizado", "contrabando",
        "lavado de dinero", "narcotráfico",
        "كارتل", "مافيا", "عصابة", "جريمة منظمة", "تهريب", "غسيل الأموال",
        "تجارة المخدرات",
        "cartel", "mafia", "gang", "crime organisé", "contrebande", "blanchiment",
        "trafic de drogue",
        "cartel", "máfia", "gangue", "crime organizado", "contrabando",
        "lavagem de dinheiro", "narcotráfico",
        "картель", "мафія", "банда", "організована злочинність", "контрабанда",
        "відмивання грошей", "наркокартель",
        "組織犯罪", "カルテル", "マフィア", "密輸", "資金洗浄",
    ],
    "logistics": [
        "port", "shipping", "vessel", "cargo", "container", "trade", "supply chain",
        "chokepoint", "congestion", "freight", "pipeline", "railway", "rail",
        "warehouse", "trucking", "fuel", "gasoline", "diesel", "refinery",
        "港口", "航运", "船舶", "货物", "集装箱", "贸易", "供应链", "咽喉", "拥堵",
        "运价", "铁路", "仓库", "货运", "燃油", "汽油", "柴油", "炼油厂",
        "порт", "судоходство", "судно", "груз", "контейнер", "торговля",
        "цепочка поставок", "фрахт", "железная дорога", "склад", "топливо",
        "бензин", "дизель", "нефтеперерабатывающий",
        "puerto", "envío", "buque", "carga", "contenedor", "comercio",
        "cadena de suministro", "flete", "ferrocarril", "almacén", "combustible",
        "gasolina", "diésel", "refinería",
        "ميناء", "شحن", "سفينة", "بضائع", "حاوية", "تجارة", "سلسلة التوريد",
        "سكة حديد", "مستودع", "وقود", "بنزين", "ديزل", "مصفاة",
        "port", "expédition", "navire", "cargaison", "conteneur", "commerce",
        "chaîne d'approvisionnement", "fret", "chemin de fer", "entrepôt",
        "carburant", "essence", "diesel", "raffinerie",
        "porto", "navio", "carga", "contêiner", "comércio", "cadeia de suprimentos",
        "frete", "ferrovia", "armazém", "combustível", "gasolina", "diesel",
        "refinaria",
        "порт", "судно", "вантаж", "контейнер", "торгівля", "ланцюг поставок",
        "фрахт", "залізниця", "склад", "паливо", "бензин", "дизель",
        "нафтопереробний",
        "港湾", "海運", "船舶", "貨物", "コンテナ", "貿易", "サプライチェーン",
        "運賃", "鉄道", "倉庫", "燃料", "ガソリン", "軽油", "製油所",
    ],
    "equipment": [
        "missile", "drone", "fighter jet", "bomber aircraft", "strategic bomber",
        "tank", "radar", "patent", "patent application", "contract award",
        "defense contract", "tender", "procurement", "production line",
        "serial production", "mass production", "semiconductor", "chip",
        "hypersonic", "weapon system", "prototype", "test flight", "missile test",
        "entered service", "deployment", "shipyard", "shipbuilding",
        "导弹", "无人机", "战斗机", "轰炸机", "坦克", "雷达", "专利", "合同", "招标",
        "采购", "生产线", "量产", "芯片", "半导体", "高超音速", "武器系统", "原型",
        "试飞", "试射", "服役", "部署", "船厂", "造船",
        "ракета", "беспилотник", "истребитель", "бомбардировщик", "танк", "радар",
        "патент", "контракт", "тендер", "закупка", "производственная линия",
        "серийное производство", "полупроводник", "чип", "гиперзвуковой", "прототип",
        "испытательный полет", "испытание ракеты", "принят на вооружение", "верфь",
        "судостроение",
        "misil", "dron", "caza", "bombardero", "tanque", "radar", "patente",
        "contrato", "licitación", "adquisición", "línea de producción",
        "producción en serie", "semiconductor", "chip", "hipersónico", "prototipo",
        "vuelo de prueba", "prueba de misiles", "entró en servicio", "astillero",
        "construcción naval",
        "صاروخ", "طائرة بدون طيار", "مقاتلة", "قاذفة", "دبابة", "رادار",
        "براءة اختراع", "عقد", "مناقصة", "شراء", "خط إنتاج", "إنتاج ضخم",
        "أشباه الموصلات", "رقاقة", "فرط صوتي", "نموذج أولي", "اختبار طيران",
        "تجربة صاروخ", "دخل الخدمة", "حوض بناء سفن",
        "missile", "drone", "chasseur", "bombardier", "char", "radar", "brevet",
        "contrat", "appel d'offres", "achat", "ligne de production",
        "production en série", "semi-conducteur", "puce", "hypersonique",
        "prototype", "vol d'essai", "essai de missile", "entré en service",
        "chantier naval", "construction navale",
        "míssil", "drone", "caça", "bombardeiro", "tanque", "radar", "patente",
        "contrato", "licitação", "aquisição", "linha de produção",
        "produção em série", "semicondutor", "chip", "hipersônico", "protótipo",
        "teste de voo", "teste de míssil", "entrou em serviço", "estaleiro",
        "construção naval",
        "ракета", "безпілотник", "винищувач", "бомбардувальник", "танк", "радар",
        "патент", "контракт", "тендер", "закупівля", "виробнича лінія",
        "серійне виробництво", "напівпровідник", "чіп", "гіперзвуковий", "прототип",
        "випробувальний політ", "випробування ракети", "прийнятий на озброєння",
        "верф", "суднобудування",
        "ミサイル", "ドローン", "戦闘機", "爆撃機", "戦車", "レーダー", "特許",
        "契約", "入札", "調達", "生産ライン", "量産", "半導体", "チップ",
        "極超音速", "試作機", "試験飛行", "ミサイル試射", "就役", "造船所",
    ],
}


AMBIGUOUS_TYPES = {
    "strike", "armed_clash", "casualty", "protest", "diplomatic_pressure", "coercion", "other",
    "territorial_change", "mass_violence", "infrastructure_damage",
    "assault", "flight_anomaly", "vessel_anomaly",
    "indictment", "arrest", "seizure", "corruption", "fraud", "robbery", "cartel_clash",
    "network_change", "sanction", "corruption_link",
    "supply_shortage", "strike_action", "infrastructure_disruption",
    "facility", "deployment", "test", "prototype", "research_output",
    "contract_award", "tender", "production", "port_anomaly", "trade_flow_shift",
    # elections 域的易混类型：需要选举语境词（见 keywords_i18n.json extra_domains），
    # 避免把议会表决、战争之类的军事行动误计成选举事件。
    "campaign", "poll", "registration", "vote", "result",
}


@lru_cache(maxsize=1)
def _i18n_extra() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Merge optional keyword packs for languages underrepresented in domains.json."""
    raw = (config.keywords_i18n() or {}).get("languages", {})
    types: dict[str, list[str]] = {}
    domains: dict[str, list[str]] = {}
    for data in raw.values():
        for tid, words in (data.get("types") or {}).items():
            types.setdefault(tid, []).extend(w for w in words if w)
        for domain, words in (data.get("domain") or {}).items():
            domains.setdefault(domain, []).extend(w for w in words if w)
    return types, domains


def _has_context(text_lower: str, domain: str) -> bool:
    if any(phrase_in(text_lower, kw) for kw in CONTEXT_KEYWORDS.get(domain, [])):
        return True
    _, extra_domains = _i18n_extra()
    return any(phrase_in(text_lower, kw) for kw in extra_domains.get(domain, []))


@lru_cache(maxsize=1)
def taxonomy() -> dict:
    raw = config.domains()
    extra_types, _ = _i18n_extra()
    out = {}
    for domain, d in raw.items():
        types = {}
        for t in d.get("event_types", []):
            item = dict(t)
            item["domain"] = domain
            item["keywords"] = [k for k in item.get("keywords", []) if k]
            item["keywords"] += extra_types.get(t["id"], [])
            types[t["id"]] = item
        out[domain] = {
            "id": domain,
            "label": d.get("label", domain),
            "label_en": d.get("label_en", domain),
            "color": d.get("color", "#888"),
            "description": d.get("description", ""),
            "event_types": types,
        }
    return out


@lru_cache(maxsize=1)
def event_type_index() -> list[dict]:
    out = []
    for domain, d in taxonomy().items():
        for tid, t in d["event_types"].items():
            out.append({
                "domain": domain,
                "id": tid,
                "label": t["label"],
                "label_en": t.get("label_en", tid),
                "keywords": t["keywords"],
            })
    return out


def domain_label(domain: str | None) -> str:
    return taxonomy().get(domain or "", {}).get("label", domain or "其他")


def type_label(domain: str | None, event_type: str | None) -> str:
    t = taxonomy().get(domain or "", {}).get("event_types", {}).get(event_type or "")
    return t["label"] if t else (event_type or "其他")


def type_meta(domain: str, event_type: str) -> dict:
    return taxonomy().get(domain, {}).get("event_types", {}).get(event_type, {})


def _keyword_weight(kw: str) -> float:
    words = kw.split()
    weight = 1.0
    if len(words) > 1:
        weight += min(0.4 * (len(words) - 1), 1.2)
    # Short-word penalty only makes sense for Latin scripts; a 5-character
    # Cyrillic/CJK/Arabic word can be highly specific.
    if re.search(r"[a-z]", kw):
        if len(kw) <= 3:
            weight *= 0.55
        elif len(kw) <= 5 and " " not in kw:
            weight *= 0.8
    return weight


def classify(title: str | None, body: str | None = None, domain_hint: str | None = None) -> dict | None:
    """Return {domain, event_type, score, terms} or None when below threshold."""
    t = normalize_text(title)
    b = normalize_text(body)
    if not t and not b:
        return None
    best = {"score": 0.0, "domain": None, "event_type": None, "terms": []}
    domain_scores: dict[str, float] = {d: 0.0 for d in taxonomy()}
    for meta in event_type_index():
        score = 0.0
        terms: list[str] = []
        for kw in meta["keywords"]:
            nk = normalize_text(kw)
            if not nk:
                continue
            w = _keyword_weight(nk)
            if t and phrase_in(t, nk):
                score += 2.2 * w
                terms.append(kw)
            elif b and phrase_in(b, nk):
                score += 1.0 * w
                terms.append(kw)
        if domain_hint and meta["domain"] == domain_hint:
            score += 0.6
        if meta["id"] == "other" and score > 0:
            score *= 0.65
        domain_scores[meta["domain"]] = max(domain_scores[meta["domain"]], score)
        if score > best["score"]:
            best = {"score": score, "domain": meta["domain"], "event_type": meta["id"], "terms": terms}
    # Domain-level keywords only break ties / lift weak matches.
    _, extra_domains = _i18n_extra()
    for domain, kws in DOMAIN_KEYWORDS.items():
        hits = 0
        for kw in list(kws) + extra_domains.get(domain, []):
            nk = normalize_text(kw)
            if (t and phrase_in(t, nk)) or (b and phrase_in(b, nk)):
                hits += 1
        domain_scores[domain] += min(hits, 4) * 0.35
    if domain_hint:
        domain_scores[domain_hint] = domain_scores.get(domain_hint, 0) + 1.2
    if best["score"] < 2.0:
        # A domain-hint source with a clear domain keyword can still yield an "other" event.
        if domain_hint and domain_scores.get(domain_hint, 0) >= 2.0:
            return {
                "domain": domain_hint,
                "event_type": "other",
                "score": domain_scores[domain_hint],
                "terms": [],
                "low_confidence": True,
            }
        return None
    domain = best["domain"]
    event_type = best["event_type"]
    combined = (t + " " + b).strip()
    # Organized crime is a high-precision domain: require an explicit OC context
    # unless the source itself is an OC specialist.
    if domain == "organized_crime" and domain_hint != "organized_crime" \
            and not _has_context(combined, "organized_crime"):
        return None
    # Ambiguous event types (protest, arrest, other, ...) need their domain's
    # context words; otherwise "housing battle lines" becomes a war event.
    # A domain hint lowers the bar but cannot replace context entirely.
    if event_type in AMBIGUOUS_TYPES:
        ok = _has_context(combined, domain)
        if not ok and event_type == "cartel_clash":
            ok = _has_context(combined, "organized_crime")
        if not ok and domain_hint == domain and domain == "logistics":
            # Specialist logistics feeds may use unusual wording; allow a weak
            # match only when the type itself scored strongly. War/defence
            # feeds get no such bypass: they routinely publish analysis pieces.
            ok = best["score"] >= 4.0
        if not ok:
            return None
    # If the text is clearly about organized crime but the best type landed in
    # the generic crime domain, promote it to the organized-crime taxonomy.
    if domain != "organized_crime" and _has_context(combined, "organized_crime"):
        mapped = {
            "arrest": "network_change", "seizure": "market_activity",
            "sanction": "sanction", "indictment": "indictment",
            "corruption": "corruption_link", "other": "other",
        }.get(event_type)
        if mapped:
            return {
                "domain": "organized_crime", "event_type": mapped,
                "score": round(best["score"], 2), "terms": best["terms"][:8],
                "domain_scores": {k: round(v, 2) for k, v in domain_scores.items() if v > 0},
            }
    return {
        "domain": domain,
        "event_type": event_type,
        "score": round(best["score"], 2),
        "terms": best["terms"][:8],
        "domain_scores": {k: round(v, 2) for k, v in domain_scores.items() if v > 0},
    }


AMBIGUOUS_ALIASES = {
    "who", "us", "uk", "eu", "un", "imf", "ecb", "fed", "nato",
    "is", "it", "am", "are", "was", "war", "army", "police", "media",
    "state", "states", "government", "ministry", "party", "bank", "court",
    "judge", "king", "queen", "prince", "turkey", "america",
}

EXTRA_ALIASES = {
    "country:US": ["us"], "country:GB": ["uk"], "country:TR": ["turkey"],
    "actor:UN": ["un"], "actor:EU": ["eu"], "actor:NATO": ["nato"],
    "actor:IMF": ["imf"], "actor:ECB": ["ecb"], "actor:FED": ["fed"],
    "actor:WHO": ["who"],
}


@lru_cache(maxsize=1)
def entity_index() -> list[dict]:
    g = config.gazetteer() or {}
    extra = config.gazetteer_extra() or {}
    out: list[dict] = []

    for code, c in (g.get("countries") or {}).items():
        eid = f"country:{code}"
        aliases = list(c.get("aliases") or [])
        if c.get("label_zh"):
            aliases.append(c["label_zh"])
        aliases += EXTRA_ALIASES.get(eid, [])
        amb = list(c.get("ambiguous_aliases") or [])
        amb += EXTRA_ALIASES.get(eid, [])
        amb += [a for a in aliases if a.lower() in AMBIGUOUS_ALIASES and a.lower() not in amb]
        out.append({
            "id": eid, "type": "country", "name": c.get("label_zh") or code,
            "name_en": c.get("name_en") or code, "country": code,
            "aliases": _dedupe(aliases), "weak": c.get("weak_aliases") or [],
            "ambiguous": _dedupe(amb),
        })
    for p in g.get("places") or []:
        aliases = list(p.get("aliases") or [])
        if p.get("label_zh"):
            aliases.append(p["label_zh"])
        out.append({
            "id": f"place:{p.get('id')}", "type": "place", "name": p.get("label_zh") or p.get("id"),
            "name_en": p.get("id"), "country": p.get("country"),
            "aliases": _dedupe(aliases), "weak": [],
            "ambiguous": [a for a in aliases if a.lower() in AMBIGUOUS_ALIASES],
        })
    for a in g.get("actors") or []:
        eid = f"actor:{a.get('id')}"
        aliases = list(a.get("aliases") or [])
        if a.get("label_zh"):
            aliases.append(a["label_zh"])
        aliases += EXTRA_ALIASES.get(eid, [])
        out.append({
            "id": eid, "type": "actor", "name": a.get("label_zh") or a.get("id"),
            "name_en": a.get("id"), "country": a.get("country"),
            "kind": a.get("kind"), "aliases": _dedupe(aliases), "weak": [],
            "ambiguous": _dedupe([x for x in aliases if x.lower() in AMBIGUOUS_ALIASES]
                                 + EXTRA_ALIASES.get(eid, [])),
        })
    for e in extra.get("equipment") or []:
        aliases = list(e.get("aliases") or []) + [e.get("name", "")]
        out.append({
            "id": f"equipment:{e.get('id')}", "type": "equipment", "name": e.get("name") or e.get("id"),
            "name_en": e.get("name") or e.get("id"), "country": e.get("country"),
            "category": e.get("category"), "aliases": _dedupe(aliases), "weak": [],
            "ambiguous": [x for x in aliases if x.lower() in AMBIGUOUS_ALIASES],
        })
    return out


def _dedupe(items) -> list[str]:
    seen, out = set(), []
    for x in items:
        x = (x or "").strip()
        if len(x) < 2:
            continue
        k = x.lower()
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def _alias_hit(original: str, lower: str, alias: str, ambiguous: list[str]) -> bool:
    if alias.lower() in {a.lower() for a in ambiguous}:
        # Ambiguous aliases must be capitalised: "WHO" not "who", "US" not "us",
        # "Turkey" not "turkey". Short aliases require all-caps.
        if not re.search(r"[A-Za-z]", alias):
            return alias in original
        acronyms = {"who", "us", "uk", "eu", "un", "imf", "ecb", "fed", "nato"}
        if alias.lower() in acronyms or len(alias) <= 3:
            cap = alias.upper()
        else:
            cap = alias[:1].upper() + alias[1:]
        pattern = r"(?<![A-Za-z])" + re.escape(cap) + r"(?![A-Za-z])"
        return re.search(pattern, original) is not None
    return phrase_in(lower, alias)


def extract_entities(text: str | None, limit: int = 40) -> list[dict]:
    """Dictionary-based entity extraction. Returns entity dicts with mention counts."""
    original = str(text or "")
    lower = normalize_text(original)
    if not lower:
        return []
    found: dict[str, dict] = {}
    for ent in entity_index():
        count = 0
        hit_alias = None
        for alias in ent["aliases"]:
            if _alias_hit(original, lower, alias, ent.get("ambiguous") or []):
                count += 1
                hit_alias = hit_alias or alias
        if not count:
            for alias in ent.get("weak") or []:
                if phrase_in(lower, alias):
                    count += 1
                    hit_alias = hit_alias or alias
                    break
        if count:
            item = dict(ent)
            item.pop("aliases", None)
            item.pop("weak", None)
            item.pop("ambiguous", None)
            item["mentions"] = count
            item["matched_alias"] = hit_alias
            found[item["id"]] = item
    # Vessels: MV/SS/USS/HMS/INS + name, and IMO/MMSI.
    for m in re.finditer(r"\b(?:MV|M/V|SS|USS|HMS|INS|JS|FS|RV)\s+([A-Z][A-Za-z0-9'\- ]{2,40})", original):
        name = m.group(1).strip()
        eid = "vessel:" + re.sub(r"\W+", "_", name.upper())[:40]
        found[eid] = {"id": eid, "type": "vessel", "name": name, "mentions": 1}
    for m in re.finditer(r"\bIMO\s*[:\-]?\s*(\d{7})\b", original):
        eid = f"vessel:IMO{m.group(1)}"
        found[eid] = {"id": eid, "type": "vessel", "name": f"IMO {m.group(1)}", "mentions": 1}
    for m in re.finditer(r"\bMMSI\s*[:\-]?\s*(\d{9})\b", original):
        eid = f"vessel:MMSI{m.group(1)}"
        found[eid] = {"id": eid, "type": "vessel", "name": f"MMSI {m.group(1)}", "mentions": 1}
    ranked = sorted(found.values(), key=lambda x: (-x.get("mentions", 0), x.get("type") != "place"))
    return ranked[:limit]


def best_location(entities: list[dict]) -> dict | None:
    """Pick the most specific location with coordinates."""
    extra = config.gazetteer_extra() or {}
    coords = extra.get("place_coords") or {}
    countries = config.country_meta() or {}
    places = [e for e in entities if e.get("type") == "place"]
    for e in places:
        key = e["id"].split(":", 1)[-1]
        if key in coords:
            lat, lon = coords[key]
            return {"kind": "place", "id": key, "name": e["name"], "country": e.get("country"),
                    "lat": lat, "lon": lon, "precision": "city"}
    country = next((e for e in entities if e.get("type") == "country"), None)
    if country:
        code = country.get("country")
        c = countries.get(code, {})
        if c.get("lat") is not None:
            return {"kind": "country", "id": code, "name": country["name"], "country": code,
                    "lat": c.get("lat"), "lon": c.get("lon"), "precision": "country"}
    if places:
        e = places[0]
        return {"kind": "place", "id": e["id"].split(":", 1)[-1], "name": e["name"],
                "country": e.get("country"), "lat": None, "lon": None, "precision": "unknown"}
    return None


def summarize_entities(entities: list[dict]) -> tuple[list[dict], list[dict]]:
    actors = [e for e in entities if e.get("type") in ("actor", "equipment", "vessel")]
    places = [e for e in entities if e.get("type") in ("place", "country")]
    return actors, places


def keywords_for_domain(domain: str, limit: int = 20) -> list[str]:
    return DOMAIN_KEYWORDS.get(domain, [])[:limit]


def text_tokens(text: str) -> set[str]:
    return tokens(text)


def score_details(text: str | None) -> dict:
    """Diagnostics for the classifier (used by tests / debug API)."""
    res = classify(text, text)
    return res or {"score": 0, "domain": None, "event_type": None, "terms": []}


def language_of(text: str | None) -> str:
    return detect_language(text)


def clamp_score(value) -> float:
    return max(0.0, min(1.0, safe_float(value)))
