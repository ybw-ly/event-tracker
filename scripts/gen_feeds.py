# -*- coding: utf-8 -*-
"""Generate config/feeds.json — specialist media only.

Policy: no general international outlets (BBC World, NYT World, Guardian,
CNN, Al Jazeera, France 24, DW, etc.). Every entry is a defence/security,
logistics/trade, investigative/organised-crime, or equipment/technology
specialist. Regional outlets are included only when they are the local
specialist for that beat.

Direct RSS is used where it has been tested. Outlets without stable RSS are
read through Google News `site:` queries; the feed still contains only that
outlet's articles and the aggregator's <source> is used as the publisher.
"""
from __future__ import annotations

import json
import os
from urllib.parse import quote

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# id, name, site, rss, country, language, domain, ownership, max_items, refresh
DIRECT = [
    # ---- war / defence / security ----
    ("defense-news", "Defense News", "https://www.defensenews.com", "https://www.defensenews.com/arc/outboundfeeds/rss/", "US", "en", "war", "private", 25, 45),
    ("defense-one", "Defense One", "https://www.defenseone.com", "https://www.defenseone.com/rss/all/", "US", "en", "war", "private", 25, 45),
    ("breaking-defense", "Breaking Defense", "https://breakingdefense.com", "https://breakingdefense.com/feed/", "US", "en", "war", "private", 25, 45),
    ("war-on-the-rocks", "War on the Rocks", "https://warontherocks.com", "https://warontherocks.com/feed/", "US", "en", "war", "nonprofit", 20, 90),
    ("twz", "The War Zone", "https://www.twz.com", "https://www.twz.com/feed", "US", "en", "war", "private", 25, 45),
    ("naval-news", "Naval News", "https://www.navalnews.com", "https://www.navalnews.com/feed/", "FR", "en", "war", "private", 20, 60),
    ("defense-scoop", "DefenseScoop", "https://defensescoop.com", "https://defensescoop.com/feed/", "US", "en", "war", "private", 20, 60),
    ("c4isrnet", "C4ISRNET", "https://www.c4isrnet.com", "https://www.c4isrnet.com/arc/outboundfeeds/rss/", "US", "en", "war", "private", 20, 60),
    ("military-times", "Military Times", "https://www.militarytimes.com", "https://www.militarytimes.com/arc/outboundfeeds/rss/", "US", "en", "war", "private", 20, 60),
    ("task-purpose", "Task & Purpose", "https://taskandpurpose.com", "https://taskandpurpose.com/feed/", "US", "en", "war", "private", 20, 60),
    ("long-war-journal", "Long War Journal", "https://www.longwarjournal.org", "https://www.longwarjournal.org/feed", "US", "en", "war", "nonprofit", 20, 90),
    ("al-monitor", "Al-Monitor", "https://www.al-monitor.com", "https://www.al-monitor.com/rss", "US", "en", "war", "private", 20, 60),
    ("jpost", "Jerusalem Post", "https://www.jpost.com", "https://www.jpost.com/rss/rssfeedsfrontpage.aspx", "IL", "en", "war", "private", 20, 45),
    ("bellingcat", "Bellingcat", "https://www.bellingcat.com", "https://www.bellingcat.com/feed/", "NL", "en", "war", "nonprofit", 15, 120),
    ("reliefweb", "ReliefWeb (OCHA)", "https://reliefweb.int", "https://reliefweb.int/updates/rss.xml", "CH", "en", "war", "public", 20, 120),
    ("amani-africa", "Amani Africa", "https://amaniafrica-et.org", "https://amaniafrica-et.org/feed/", "ET", "en", "war", "nonprofit", 10, 120),
    ("radio-dabanga", "Radio Dabanga", "https://www.dabangasudan.org", "https://www.dabangasudan.org/en/feed", "SD", "en", "war", "nonprofit", 15, 90),

    # ---- organised crime / investigative ----
    ("occrp", "OCCRP", "https://www.occrp.org", "https://www.occrp.org/en/feed", "NL", "en", "organized_crime", "nonprofit", 30, 90),
    ("global-initiative", "GI-TOC", "https://globalinitiative.net", "https://globalinitiative.net/feed/", "CH", "en", "organized_crime", "nonprofit", 15, 120),
    ("c4ads", "C4ADS", "https://c4ads.org", "https://c4ads.org/feed/", "US", "en", "organized_crime", "nonprofit", 10, 180),

    # ---- logistics / trade ----
    ("gcaptain", "gCaptain", "https://gcaptain.com", "https://gcaptain.com/feed/", "US", "en", "logistics", "private", 20, 60),
    ("splash247", "Splash 247", "https://splash247.com", "https://splash247.com/feed/", "SG", "en", "logistics", "private", 20, 60),
    ("loadstar", "The Loadstar", "https://theloadstar.com", "https://theloadstar.com/feed/", "GB", "en", "logistics", "private", 15, 90),
    ("freightwaves", "FreightWaves", "https://www.freightwaves.com", "https://www.freightwaves.com/feed", "US", "en", "logistics", "private", 25, 60),
    ("hellenic-shipping", "Hellenic Shipping News", "https://www.hellenicshippingnews.com", "https://www.hellenicshippingnews.com/feed/", "GR", "en", "logistics", "private", 20, 60),
    ("railfreight", "RailFreight.com", "https://www.railfreight.com", "https://www.railfreight.com/feed/", "NL", "en", "logistics", "private", 15, 90),
    ("air-cargo-news", "Air Cargo News", "https://www.aircargonews.net", "https://www.aircargonews.net/feed/", "GB", "en", "logistics", "private", 15, 90),
    ("oilprice", "OilPrice", "https://oilprice.com", "https://oilprice.com/rss/main", "US", "en", "logistics", "private", 20, 60),

    # ---- equipment / technology ----
    ("ieee-spectrum", "IEEE Spectrum", "https://spectrum.ieee.org", "https://spectrum.ieee.org/feeds/feed.rss", "US", "en", "equipment", "nonprofit", 15, 120),
    ("eetimes", "EE Times", "https://www.eetimes.com", "https://www.eetimes.com/feed/", "US", "en", "equipment", "private", 15, 90),
    ("trendforce", "TrendForce", "https://www.trendforce.com", "https://www.trendforce.com/news/feed/", "TW", "en", "equipment", "private", 15, 120),
    ("flightglobal", "FlightGlobal", "https://www.flightglobal.com", "https://www.flightglobal.com/rss", "GB", "en", "equipment", "private", 15, 90),
    ("semiengineering", "Semiconductor Engineering", "https://semiengineering.com", "https://semiengineering.com/feed/", "US", "en", "equipment", "private", 15, 120),
]

# id, name, site, country, language, domain, ownership, max_items, refresh
GNEWS = [
    # ---- global specialists without stable RSS ----
    ("janes", "Janes", "janes.com", "GB", "en", "equipment", "private", 15, 120),
    ("shephard", "Shephard Media", "shephardmedia.com", "GB", "en", "equipment", "private", 15, 120),
    ("army-recognition", "Army Recognition", "armyrecognition.com", "FR", "en", "equipment", "private", 20, 90),
    ("csis", "CSIS", "csis.org", "US", "en", "war", "nonprofit", 15, 120),
    ("rusi", "RUSI", "rusi.org", "GB", "en", "war", "nonprofit", 15, 180),
    ("sipri", "SIPRI", "sipri.org", "SE", "en", "war", "nonprofit", 10, 180),
    ("isw", "Institute for the Study of War", "understandingwar.org", "US", "en", "war", "nonprofit", 15, 120),
    ("mee", "Middle East Eye", "middleeasteye.net", "GB", "en", "war", "private", 20, 60),
    ("arab-news", "Arab News", "arabnews.com", "SA", "en", "war", "private", 20, 60),
    ("gulf-news", "Gulf News", "gulfnews.com", "AE", "en", "war", "private", 20, 60),
    ("the-national", "The National", "thenationalnews.com", "AE", "en", "war", "private", 20, 60),
    ("haaretz", "Haaretz", "haaretz.com", "IL", "en", "war", "private", 15, 60),
    ("times-of-israel", "Times of Israel", "timesofisrael.com", "IL", "en", "war", "private", 20, 60),
    ("iran-intl", "Iran International", "iranintl.com", "US", "en", "war", "private", 20, 60),
    ("new-humanitarian", "The New Humanitarian", "thenewhumanitarian.org", "CH", "en", "war", "nonprofit", 15, 120),
    ("sudan-tribune", "Sudan Tribune", "sudantribune.com", "SD", "en", "war", "nonprofit", 15, 90),
    ("iss-africa", "ISS Africa", "issafrica.org", "ZA", "en", "organized_crime", "nonprofit", 10, 180),
    ("insight-crime", "InSight Crime", "insightcrime.org", "US", "en", "organized_crime", "nonprofit", 20, 120),
    ("global-witness", "Global Witness", "globalwitness.org", "GB", "en", "organized_crime", "nonprofit", 10, 180),
    ("transparency", "Transparency International", "transparency.org", "GB", "en", "organized_crime", "nonprofit", 10, 180),
    ("seatrade", "Seatrade Maritime", "seatrade-maritime.com", "GB", "en", "logistics", "private", 15, 90),
    ("port-technology", "Port Technology", "porttechnology.org", "GB", "en", "logistics", "private", 15, 90),
    ("maritime-executive", "The Maritime Executive", "maritime-executive.com", "US", "en", "logistics", "private", 15, 90),
    ("lloyds-list", "Lloyd's List", "lloydslist.com", "GB", "en", "logistics", "private", 15, 120),
    ("tradewinds", "TradeWinds", "tradewindsnews.com", "NO", "en", "logistics", "private", 15, 120),
    ("joc", "Journal of Commerce", "joc.com", "US", "en", "logistics", "private", 15, 120),
    ("aviation-week", "Aviation Week", "aviationweek.com", "US", "en", "equipment", "private", 15, 120),
    ("digitimes", "DigiTimes", "digitimes.com", "TW", "en", "equipment", "private", 15, 120),
    ("semi", "SEMI", "semi.org", "US", "en", "equipment", "nonprofit", 10, 180),
    ("sia", "Semiconductor Industry Association", "semiconductors.org", "US", "en", "equipment", "nonprofit", 10, 180),
    ("spacewatch", "SpaceWatch Global", "spacewatch.global", "US", "en", "equipment", "private", 10, 120),
    ("nasaspaceflight", "NASASpaceflight", "nasaspaceflight.com", "US", "en", "equipment", "private", 15, 90),
    ("toms-hardware", "Tom's Hardware", "tomshardware.com", "US", "en", "equipment", "private", 15, 90),
    ("spacenews", "SpaceNews", "spacenews.com", "US", "en", "equipment", "private", 20, 90),
    ("semianalysis", "SemiAnalysis", "semianalysis.com", "US", "en", "equipment", "private", 10, 180),

    # ---- official / intergovernmental ----
    ("us-dod", "U.S. Department of Defense", "defense.gov", "US", "en", "war", "official", 15, 120),
    ("nato", "NATO", "nato.int", "BE", "en", "war", "official", 10, 180),
    ("un-news", "UN News", "news.un.org", "US", "en", "war", "official", 15, 90),
    ("osce", "OSCE", "osce.org", "AT", "en", "war", "official", 10, 180),
    ("fbi", "FBI", "fbi.gov", "US", "en", "crime", "official", 10, 180),
    ("europol", "Europol", "europol.europa.eu", "NL", "en", "crime", "official", 10, 180),
    ("nca", "UK National Crime Agency", "nationalcrimeagency.gov.uk", "GB", "en", "crime", "official", 10, 180),
    ("doj", "U.S. Department of Justice", "justice.gov", "US", "en", "crime", "official", 15, 120),
    ("unodc", "UNODC", "unodc.org", "AT", "en", "crime", "official", 10, 180),
    ("interpol", "INTERPOL", "interpol.int", "FR", "en", "crime", "official", 10, 180),

    # ---- Ukraine ----
    ("kyiv-independent", "Kyiv Independent", "kyivindependent.com", "UA", "en", "war", "private", 20, 45),
    ("kyiv-post", "Kyiv Post", "kyivpost.com", "UA", "en", "war", "private", 20, 60),
    ("ukrinform", "Ukrinform", "ukrinform.net", "UA", "en", "war", "public", 20, 60),
    ("armyinform", "ArmyInform", "armyinform.com.ua", "UA", "uk", "war", "public", 15, 60),

    # ---- Russia ----
    ("topwar", "Voennoye Obozreniye", "topwar.ru", "RU", "ru", "war", "private", 20, 60),
    ("nvo", "Nezavisimoye Voyennoye Obozreniye", "nvo.ng.ru", "RU", "ru", "war", "private", 15, 90),
    ("mil-press", "Mil.Press", "mil.press", "RU", "ru", "war", "private", 15, 90),

    # ---- Middle East (Arabic) ----
    ("al-arabiya", "Al Arabiya", "alarabiya.net", "AE", "ar", "war", "private", 20, 45),
    ("asharq-al-awsat", "Asharq Al-Awsat", "aawsat.com", "SA", "ar", "war", "private", 20, 60),
    ("al-manar", "Al-Manar", "almanar.com.lb", "LB", "ar", "war", "private", 15, 90),
    ("al-mayadeen", "Al-Mayadeen", "almayadeen.net", "LB", "ar", "war", "private", 15, 90),
    ("sana", "SANA", "sana.sy", "SY", "ar", "war", "public", 15, 90),
    ("ypa-en", "Yemen Press Agency (YPA)", "en.ypagency.net", "YE", "en", "war", "state", 30, 60),
    ("ypa-ar", "وكالة الصحافة اليمنية", "ypagency.net", "YE", "ar", "war", "state", 30, 60),
    ("al-sumaria", "Al-Sumaria", "alsumaria.tv", "IQ", "ar", "war", "private", 15, 90),
    ("saba", "Yemen News Agency (SABA)", "saba.ye", "YE", "ar", "war", "public", 15, 90),
    ("al-masirah", "Al-Masirah", "almasirah.net", "YE", "ar", "war", "private", 15, 90),

    # ---- Iran (Persian) ----
    ("irna", "IRNA", "irna.ir", "IR", "fa", "war", "public", 20, 60),
    ("fars", "Fars News", "farsnews.ir", "IR", "fa", "war", "private", 15, 60),

    # ---- Turkey ----
    ("anadolu", "Anadolu Agency", "aa.com.tr", "TR", "tr", "war", "public", 20, 60),
    ("daily-sabah", "Daily Sabah", "dailysabah.com", "TR", "en", "war", "private", 15, 60),

    # ---- Europe ----
    ("opex360", "Opex360", "opex360.com", "FR", "fr", "war", "private", 15, 90),
    ("augen-geradeaus", "Augen geradeaus!", "augengeradeaus.net", "DE", "de", "war", "private", 15, 120),
    ("hartpunkt", "Hartpunkt", "hartpunkt.de", "DE", "de", "war", "private", 15, 120),
    ("rid", "Rivista Italiana Difesa", "rid.it", "IT", "it", "war", "private", 10, 120),
    ("defence24", "Defence24", "defence24.pl", "PL", "pl", "war", "private", 15, 90),
    ("israel-defense", "Israel Defense", "israeldefense.co.il", "IL", "he", "war", "private", 15, 90),
    ("ynet", "Ynet", "ynet.co.il", "IL", "he", "war", "private", 15, 90),
    ("savunma-sanayi", "Savunma Sanayi ST", "savunmasanayist.com", "TR", "tr", "war", "private", 10, 120),
    ("defapress", "Defa Press", "defapress.ir", "IR", "fa", "war", "public", 10, 120),

    # ---- Asia defence ----
    ("asagumo", "Asagumo Shimbun", "asagumo-news.com", "JP", "ja", "war", "private", 10, 120),
    ("kookbang", "Kookbang Ilbo", "kookbang.dema.mil.kr", "KR", "ko", "war", "public", 10, 120),
    ("idrw", "Indian Defence Research Wing", "idrw.org", "IN", "en", "war", "private", 15, 90),
    ("defence-connect", "Defence Connect", "defenceconnect.com.au", "AU", "en", "war", "private", 15, 90),
    ("infodefensa", "Infodefensa", "infodefensa.com", "ES", "es", "war", "private", 15, 90),
    ("defence-web", "DefenceWeb", "defenceweb.co.za", "ZA", "en", "war", "private", 15, 90),

    # ---- organised crime / investigative (regional) ----
    ("elfaro", "El Faro", "elfaro.net", "SV", "es", "organized_crime", "nonprofit", 10, 180),
    ("plaza-publica", "Plaza Pública", "plazapublica.com.gt", "GT", "es", "organized_crime", "nonprofit", 10, 180),
    ("runrunes", "Runrun.es", "runrun.es", "VE", "es", "organized_crime", "nonprofit", 10, 180),
    ("armando-info", "Armando.info", "armando.info", "VE", "es", "organized_crime", "nonprofit", 10, 180),
    ("la-silla-vacia", "La Silla Vacía", "lasillavacia.com", "CO", "es", "organized_crime", "nonprofit", 10, 180),
    ("ojo-publico", "Ojo Público", "ojo-publico.com", "PE", "es", "organized_crime", "nonprofit", 10, 180),
    ("ciper-chile", "CIPER Chile", "ciperchile.cl", "CL", "es", "organized_crime", "nonprofit", 10, 180),
    ("brecha", "Brecha", "brecha.com.uy", "UY", "es", "organized_crime", "nonprofit", 10, 180),
    ("intercept-brasil", "Intercept Brasil", "intercept.com.br", "BR", "pt", "organized_crime", "nonprofit", 10, 180),
    ("sumauma", "Sumaúma", "sumauma.com", "BR", "pt", "organized_crime", "nonprofit", 10, 180),
    ("premium-times", "Premium Times", "premiumtimesng.com", "NG", "en", "organized_crime", "private", 15, 90),
    ("humangle", "HumAngle", "humanglemedia.com", "NG", "en", "organized_crime", "nonprofit", 15, 90),
    ("mail-guardian", "Mail & Guardian", "mg.co.za", "ZA", "en", "organized_crime", "private", 15, 90),
    ("rappler", "Rappler", "rappler.com", "PH", "en", "organized_crime", "nonprofit", 15, 90),
    ("irrawaddy", "The Irrawaddy", "irrawaddy.com", "MM", "en", "organized_crime", "private", 15, 90),
    ("frontier-myanmar", "Frontier Myanmar", "frontiermyanmar.net", "MM", "en", "organized_crime", "nonprofit", 10, 180),
    ("mizzima", "Mizzima", "mizzima.com", "MM", "en", "organized_crime", "private", 15, 90),
    ("tolo-news", "TOLOnews", "tolonews.com", "AF", "en", "organized_crime", "private", 15, 90),
    ("kabul-now", "Kabul Now", "kabulnow.com", "AF", "en", "organized_crime", "private", 10, 180),

    # ---- Portuguese-language specialists ----
    ("tecnodefesa", "Tecnologia & Defesa", "tecnodefesa.com.br", "BR", "pt", "equipment", "private", 15, 90),
    ("portos-e-navios", "Portos e Navios", "portosenavios.com.br", "BR", "pt", "logistics", "private", 15, 90),
    ("revista-portuaria", "Revista Portuária", "revistaportuaria.com.br", "BR", "pt", "logistics", "private", 10, 120),

    # ---- equipment / technology (regional) ----
    ("china-mil", "中国军网", "81.cn", "CN", "zh", "equipment", "public", 15, 90),
    ("china-mod", "中国国防部", "mod.gov.cn", "CN", "zh", "equipment", "public", 10, 120),
    ("globaltimes", "环球时报", "globaltimes.cn", "CN", "zh", "equipment", "state", 15, 90),
    ("guancha", "观察者网", "guancha.cn", "CN", "zh", "equipment", "private", 15, 90),
    ("caixin", "财新", "caixin.com", "CN", "zh", "equipment", "private", 15, 90),
    ("cna-taiwan", "中央社", "cna.com.tw", "TW", "zh-Hant", "equipment", "public", 15, 90),
    ("ltn", "自由时报", "ltn.com.tw", "TW", "zh-Hant", "equipment", "private", 15, 90),
    ("nhk", "NHK", "nhk.or.jp", "JP", "ja", "equipment", "public", 15, 90),
    ("sankei", "产经新闻", "sankei.com", "JP", "ja", "equipment", "private", 15, 90),
    ("yonhap", "Yonhap", "yna.co.kr", "KR", "ko", "equipment", "public", 15, 90),
    ("hankyoreh", "Hankyoreh", "hani.co.kr", "KR", "ko", "equipment", "private", 15, 90),
    ("benarnews", "BenarNews", "benarnews.org", "TH", "en", "equipment", "nonprofit", 15, 90),
    ("cna-sg", "CNA", "channelnewsasia.com", "SG", "en", "equipment", "public", 15, 90),
]

LOCALE = {
    "en": ("en-US", "US", "US:en"),
    "zh": ("zh-CN", "CN", "CN:zh-Hans"),
    "zh-Hant": ("zh-TW", "TW", "TW:zh-Hant"),
    "ja": ("ja", "JP", "JP:ja"),
    "ko": ("ko", "KR", "KR:ko"),
    "ru": ("ru", "RU", "RU:ru"),
    "uk": ("uk", "UA", "UA:uk"),
    "ar": ("ar", "AE", "AE:ar"),
    "fa": ("fa", "IR", "IR:fa"),
    "he": ("he", "IL", "IL:he"),
    "tr": ("tr", "TR", "TR:tr"),
    "es": ("es-419", "MX", "MX:es-419"),
    "pt": ("pt-BR", "BR", "BR:pt-419"),
    "fr": ("fr", "FR", "FR:fr"),
    "de": ("de", "DE", "DE:de"),
    "it": ("it", "IT", "IT:it"),
    "pl": ("pl", "PL", "PL:pl"),
    "hi": ("hi", "IN", "IN:hi"),
    "id": ("id", "ID", "ID:id"),
    "vi": ("vi", "VN", "VN:vi"),
    "th": ("th", "TH", "TH:th"),
}



# General national outlets are kept only for their security/defence/tech beat.
# Google News supports a keyword after the site: operator, which turns the
# feed into a section feed instead of a whole-newspaper feed.
QUERY_OVERRIDES = {
    "globaltimes": "军事",
    "guancha": "军事",
    "caixin": "芯片",
    "cna-taiwan": "國防",
    "ltn": "國防",
    "nhk": "防衛",
    "sankei": "防衛",
    "yonhap": "국방",
    "hankyoreh": "국방",
    "cna-sg": "defence",
    "benarnews": "military",
    "arab-news": "defense",
    "gulf-news": "defense",
    "the-national": "defense",
    "haaretz": "defense",
    "daily-sabah": "defense",
    "anadolu": "savunma",
    "al-arabiya": "دفاع",
    "asharq-al-awsat": "دفاع",
    "kyiv-independent": "war",
    "kyiv-post": "war",
    "ukrinform": "defense",
    "mail-guardian": "crime",
    "premium-times": "crime",
    "rappler": "crime",
    "mizzima": "military",
    "tolo-news": "security",
    "kabul-now": "security",
    "fars": "دفاع",
    "irna": "دفاع",
    "defapress": "دفاع",
    "ynet": "ביטחון",
    "israel-defense": "צבא",
    "kookbang": "국방",
    "savunma-sanayi": "savunma",
}

EN_LOCALE = {
    "US": ("en-US", "US", "US:en"),
    "GB": ("en-GB", "GB", "GB:en"),
    "IE": ("en-GB", "GB", "GB:en"),
    "AU": ("en-AU", "AU", "AU:en"),
    "IN": ("en-IN", "IN", "IN:en"),
    "ZA": ("en-ZA", "ZA", "ZA:en"),
    "SG": ("en-SG", "SG", "SG:en"),
    "NG": ("en-NG", "NG", "NG:en"),
    "KE": ("en-KE", "KE", "KE:en"),
}


def _gnews_url(site: str, language: str, country: str, query: str | None = None) -> str:
    if language == "en":
        hl, gl, ceid = EN_LOCALE.get(country, EN_LOCALE["US"])
    else:
        hl, gl, ceid = LOCALE.get(language, LOCALE["en"])
    q = f"site:{site}" + (f" {query}" if query else "")
    return (
        "https://news.google.com/rss/search?q=" + quote(q)
        + f"&hl={hl}&gl={gl}&ceid={ceid}"
    )


def _entry(fid, name, site, rss, country, language, domain, ownership,
           max_items, refresh, kind):
    return {
        "id": fid,
        "name": name,
        "publisher": name,
        "url": rss or _gnews_url(site, language, country, QUERY_OVERRIDES.get(fid)),
        "homepage": site if site.startswith("http") else "https://" + site,
        "country": country,
        "language": language,
        "ownership": ownership,
        "kind": kind,
        "category_hint": "military" if domain in ("war", "equipment")
                          else ("economy" if domain == "logistics" else None),
        "domain_hint": domain,
        "refresh_minutes": refresh,
        "max_items": max_items,
        "enabled": True,
    }


def main():
    feeds = []
    for row in DIRECT:
        feeds.append(_entry(*row, kind="direct"))
    for row in GNEWS:
        feeds.append(_entry(
            row[0], row[1], row[2], None, row[3], row[4], row[5], row[6],
            row[7], row[8], kind="aggregator",
        ))
    feeds.sort(key=lambda x: (x["domain_hint"], x["language"], x["name"]))
    payload = {
        "version": 2,
        "policy": "specialist-media-only",
        "settings": {
            "default_refresh_minutes": 60,
            "aggregator_refresh_minutes": 90,
            "timeout_seconds": 25,
            "max_items_per_feed": 30,
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 EventTracker/0.2",
        },
        "feeds": feeds,
    }
    path = os.path.join(HERE, "config", "feeds.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"wrote {path}: {len(feeds)} feeds (direct={len(DIRECT)}, gnews={len(GNEWS)})")


if __name__ == "__main__":
    main()
