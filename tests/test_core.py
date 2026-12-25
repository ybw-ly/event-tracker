# -*- coding: utf-8 -*-
"""Offline unit tests for Event Tracker (stdlib unittest)."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

from server import config

_TMP = Path(tempfile.mkdtemp(prefix="event_tracker_test_"))
config.DB_PATH = _TMP / "test.db"
config.DATA_DIR = _TMP
config.RAW_DIR = _TMP / "raw"

from server import article, db, events, search, taxonomy, textutil, translate  # noqa: E402
from server.connectors import fxtwitter, gdelt, mastodon, portwatch, rss, telegram, ukpolice  # noqa: E402
from server.connectors.base import RawItem  # noqa: E402


def setUpModule():
    db.reset_connection()
    db.init_db()


def source_dict(**kw):
    base = {
        "id": "test-source", "name": "Test Source", "publisher": "Test Source",
        "domain": "war", "kind": "rss", "url": "https://example.com/rss",
        "license": "test", "tier": "major_media", "country": "US",
        "language": "en", "enabled": True, "refresh_minutes": 60,
        "config": {},
    }
    base.update(kw)
    return base


class TextUtilTests(unittest.TestCase):
    def test_tokens_and_jaccard(self):
        a = textutil.tokens("Airstrike hits Kyiv killing three civilians")
        b = textutil.tokens("Airstrike on Kyiv kills three civilians")
        self.assertGreater(textutil.jaccard(a, b), 0.4)

    def test_phrase_boundary(self):
        self.assertTrue(textutil.phrase_in("russian forces shelled kharkiv", "shelled"))
        self.assertFalse(textutil.phrase_in("shelledvehicle", "shelled"))

    def test_parse_dates(self):
        self.assertTrue(textutil.parse_datetime("2026-10-23T02:45:00Z").startswith("2026-10-23T02:45"))
        self.assertTrue(textutil.parse_datetime("Thu, 23 Oct 2026 02:45:00 GMT").startswith("2026-10-23"))
        self.assertEqual(textutil.parse_datetime("20261023024500"), "2026-10-23T02:45:00+00:00")

    def test_clean_url(self):
        u = textutil.clean_url("https://example.com/a?utm_source=x&id=1")
        self.assertEqual(u, "https://example.com/a?id=1")

    def test_signal_id_stable_for_undated(self):
        a = textutil.signal_id("s", "ext", "https://e.com/a", "nodate:abc")
        b = textutil.signal_id("s", "ext", "https://e.com/a", "nodate:abc")
        self.assertEqual(a, b)


class ClassifierTests(unittest.TestCase):
    def test_war_strike(self):
        r = taxonomy.classify("Russian forces shelled Kharkiv, killing three civilians")
        self.assertIsNotNone(r)
        self.assertEqual(r["domain"], "war")
        self.assertIn(r["event_type"], ("strike", "casualty"))

    def test_crime_seizure(self):
        r = taxonomy.classify("Police seized 1.2 tons of cocaine in a raid on a warehouse")
        self.assertIsNotNone(r)
        self.assertIn(r["domain"], ("crime", "organized_crime"))
        self.assertIn(r["event_type"], ("seizure", "trafficking", "market_activity"))

    def test_arrests_plural_with_laundering_context(self):
        r = taxonomy.classify(
            "Ecuador arrests a presidential candidate on money laundering allegations.", ""
        )
        self.assertIsNotNone(r)
        self.assertIn(r["domain"], ("crime", "organized_crime"))

    def test_organized_crime(self):
        r = taxonomy.classify("Cartel gunmen shootout leaves six dead in Culiacan")
        self.assertIsNotNone(r)
        self.assertEqual(r["event_type"], "cartel_clash")

    def test_logistics_chokepoint(self):
        r = taxonomy.classify("Suez Canal transit calls drop 35% as Red Sea attacks continue")
        self.assertIsNotNone(r)
        self.assertEqual(r["domain"], "logistics")

    def test_equipment_contract(self):
        r = taxonomy.classify("Pentagon awards Raytheon a $2 billion contract for hypersonic missile prototype")
        self.assertIsNotNone(r)
        self.assertEqual(r["domain"], "equipment")

    def test_false_positives_dropped(self):
        bad = [
            "Sell or put up with it: Changed regulations have redrawn housing battle lines",
            "Thousands protest across Poland for access to free and legal abortions",
            "В Тибете произошло землетрясение, погибли 16 человек",
            "Ilhan Omar plans to move out after federal raid",
            "Israel's far-right Ben Gvir seeks new ground in election",
            "NCA bomber threatened to cough blood onto doctors",
            "IEA chief warns energy is becoming a geopolitical weapon",
            "A farsa na ONU: um ataque à dignidade de Cuba",
            "UK to draft in military aircraft to fight wildfires",
        ]
        for text in bad:
            self.assertIsNone(taxonomy.classify(text, text), text)

    def test_sanctioned_state_story(self):
        r = taxonomy.classify("US-sanctioned ICC wins Sakharov Prize")
        self.assertIsNotNone(r)
        self.assertEqual(r["domain"], "war")


class EntityTests(unittest.TestCase):
    def test_extract_country_place_actor_equipment(self):
        text = "Russian forces shelled Kharkiv. Putin ordered T-90M tanks to attack Kyiv."
        ents = taxonomy.extract_entities(text)
        ids = {e["id"] for e in ents}
        self.assertIn("country:RU", ids)
        self.assertIn("actor:PUTIN", ids)
        self.assertTrue(any(x.startswith("equipment:T-90") for x in ids))
        loc = taxonomy.best_location(ents)
        self.assertIsNotNone(loc)
        self.assertEqual(loc["country"], "UA")
        self.assertIsNotNone(loc["lat"])

    def test_vessel_and_imo(self):
        ents = taxonomy.extract_entities("The MV Sea Breeze (IMO 9123456) left the port.")
        ids = {e["id"] for e in ents}
        self.assertTrue(any(x.startswith("vessel:") for x in ids))


class RssTests(unittest.TestCase):
    def test_rss2(self):
        xml = """<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
        <item><title>Airstrike hits Kyiv</title><link>https://e.com/a?utm_source=x</link>
        <description>&lt;p&gt;Three killed.&lt;/p&gt;</description>
        <pubDate>Thu, 23 Oct 2026 02:45:00 GMT</pubDate><guid>a1</guid></item>
        </channel></rss>"""
        items = rss.parse_feed(xml, source_dict())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].external_id, "a1")
        self.assertEqual(items[0].url, "https://e.com/a")
        self.assertIn("Three killed", items[0].body)

    def test_atom(self):
        xml = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
        <entry><title>Missile strike on Kyiv</title>
        <link rel="alternate" href="https://e.com/b"/>
        <summary>Two injured</summary><updated>2026-10-23T02:45:00Z</updated>
        <id>tag:e.com,2026:b</id></entry></feed>"""
        items = rss.parse_feed(xml, source_dict())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].url, "https://e.com/b")
        self.assertEqual(items[0].published_at, "2026-10-23T02:45:00+00:00")


class FxTwitterTests(unittest.TestCase):
    def test_parse_statuses(self):
        data = {
            "code": 200,
            "results": [
                {
                    "id": "123", "url": "https://x.com/Polymarket/status/123",
                    "text": "JUST IN: Ecuador arrests a former presidential candidate.",
                    "author": {"screen_name": "Polymarket", "name": "Polymarket"},
                    "created_at": "Sat Oct 24 10:12:00 +0000 2026",
                    "lang": "en", "likes": 153, "reposts": 16,
                    "replies": 20, "quotes": 1, "views": 14520,
                    "replying_to": None, "reposted_by": None,
                },
                {
                    "id": "124", "text": "reply should be skipped",
                    "replying_to": "someone",
                },
                {
                    "id": "125", "text": "RT @someone retweet should be skipped",
                    "replying_to": None, "reposted_by": None,
                },
            ],
        }
        source = source_dict(
            id="x-polymarket", name="X · Polymarket", kind="fxtwitter",
            tier="social", country="US", config={"handle": "Polymarket"},
        )
        items = fxtwitter.parse_statuses(data, source)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].external_id, "123")
        self.assertEqual(items[0].publisher, "Polymarket")
        self.assertEqual(items[0].source_tier, "social")
        self.assertEqual(items[0].published_at, "2026-10-24T10:12:00+00:00")
        self.assertIn("Ecuador", items[0].title)
        self.assertEqual(items[0].payload["views"], 14520)


class TelegramTests(unittest.TestCase):
    def test_parse(self):
        html = """
        <div class="tgme_widget_message_wrap js-widget_message_wrap">
          <div class="tgme_widget_message" data-post="rybar/84089">
            <div class="tgme_widget_message_bubble">
              <div class="tgme_widget_message_text js-message_text" dir="auto">
                <b>Удар</b> по объекту в Киеве<br/><br/>Подробности позже.
              </div>
              <a class="tgme_widget_message_date" href="https://t.me/rybar/84089">
                <time datetime="2026-10-22T07:20:07+00:00">07:20</time>
              </a>
            </div>
          </div>
        </div>"""
        src = source_dict(id="tg", kind="telegram", name="TG", tier="social",
                          language="ru", domain="war",
                          config={"min_chars": 10, "max_items": 10})
        items = telegram.parse_channel(html, src)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].external_id, "rybar/84089")
        self.assertIn("Киев", items[0].body)
        self.assertEqual(items[0].source_tier, "social")


class MastodonTests(unittest.TestCase):
    def test_parse(self):
        statuses = [{
            "id": "123", "created_at": "2026-10-23T02:30:04.000Z",
            "content": "<p>Airstrike reported in Kyiv</p>", "url": "https://m.social/@a/123",
            "language": "en", "account": {"acct": "analyst"}, "reblogs_count": 2,
            "favourites_count": 5, "tags": [{"name": "osint"}],
        }]
        src = source_dict(id="m", kind="mastodon", tier="social", language="en",
                          config={"min_chars": 10, "max_items": 10})
        items = mastodon.parse_statuses(statuses, src)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].publisher, "analyst")
        self.assertEqual(items[0].body, "Airstrike reported in Kyiv")


class GdeltTests(unittest.TestCase):
    def _row(self, **kw):
        row = [""] * 61
        row[0] = "123456"
        row[1] = "20261023"
        row[6] = "RUSSIAN FORCES"
        row[16] = "UKRAINIAN ARMY"
        row[25] = "1"
        row[26] = "195"
        row[27] = "195"
        row[28] = "19"
        row[29] = "4"
        row[31] = "10"
        row[32] = "3"
        row[33] = "10"
        row[52] = "Kyiv, Kyyiv, Ukraine"
        row[53] = "UP"
        row[56] = "50.45"
        row[57] = "30.52"
        row[59] = "20261023024500"
        row[60] = "https://example.com/strike"
        for k, v in kw.items():
            row[int(k[1:])] = v
        return row

    def test_parse_export(self):
        row = self._row()
        tsv = "\t".join(row) + "\n"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("20261023024500.export.CSV", tsv)
        src = source_dict(id="gdelt", kind="gdelt", config={
            "include_roots": ["18", "19", "20"], "include_quad4": True,
            "min_mentions": 1, "max_events": 10, "focus_countries": ["UA"],
        })
        items = gdelt.parse_export(buf.getvalue(), src)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].event_hint["domain"], "war")
        self.assertEqual(items[0].event_hint["event_type"], "strike")
        self.assertEqual(items[0].event_hint["country"], "UA")
        self.assertEqual(items[0].event_hint["lat"], 50.45)

    def test_empty_second_actor_skipped(self):
        row = self._row()
        row[16] = ""
        tsv = "\t".join(row) + "\n"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("x.export.CSV", tsv)
        src = source_dict(id="gdelt", kind="gdelt", config={
            "include_roots": ["18", "19", "20"], "min_mentions": 1,
            "focus_countries": ["UA"],
        })
        self.assertEqual(gdelt.parse_export(buf.getvalue(), src), [])

    def test_focus_country_filters(self):
        row = self._row()
        row[52] = "Columbus, Ohio, United States"
        row[53] = "US"
        tsv = "\t".join(row) + "\n"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("x.export.CSV", tsv)
        src = source_dict(id="gdelt", kind="gdelt", config={
            "include_roots": ["18", "19", "20"], "min_mentions": 1,
            "focus_countries": ["UA"],
        })
        self.assertEqual(gdelt.parse_export(buf.getvalue(), src), [])

    def test_previous_export_url(self):
        latest = "http://data.gdeltproject.org/gdeltv2/20261205043000.export.CSV.zip"
        self.assertEqual(
            gdelt._previous_export_url(latest, 2),
            "http://data.gdeltproject.org/gdeltv2/20261205040000.export.CSV.zip",
        )

    def test_fetch_falls_back_to_available_slice(self):
        latest = "http://data.gdeltproject.org/gdeltv2/20261205043000.export.CSV.zip"
        previous = "http://data.gdeltproject.org/gdeltv2/20261205041500.export.CSV.zip"
        source = source_dict(id="gdelt", kind="gdelt", url="https://example.com/lastupdate.txt")
        with mock.patch.object(gdelt.fetch, "fetch_text", return_value=f"123 {latest}\n"), \
             mock.patch.object(gdelt.fetch, "fetch_bytes",
                               side_effect=[gdelt.fetch.FetchError("HTTP 404", 404), b"zip-data"]), \
             mock.patch.object(gdelt, "parse_export", return_value=[]) as parse:
            items, state = gdelt.fetch_events(source)
        self.assertEqual(items, [])
        self.assertEqual(state["dataset_version"], "20261205041500.export.CSV.zip")
        parse.assert_called_once()


class SourceHealthTests(unittest.TestCase):
    def test_failure_streak_and_success_recovery(self):
        db.upsert_source(source_dict(id="health-source"))
        db.set_source_status("health-source", "error", "HTTP 403", synced=True)
        source = db.get_source("health-source")
        self.assertEqual(source["consecutive_failures"], 1)
        db.set_source_status("health-source", "ok", synced=True, item_count=7)
        source = db.get_source("health-source")
        self.assertEqual(source["consecutive_failures"], 0)
        self.assertEqual(source["last_item_count"], 7)
        self.assertTrue(source["last_success_at"])


class PortWatchTests(unittest.TestCase):
    def _features(self, latest_value=50):
        rows = []
        for i in range(35):
            date = f"2026-09-{i+1:02d}" if i < 30 else f"2026-10-{i-29:02d}"
            value = 100 if i < 28 else latest_value
            rows.append({"attributes": {
                "date": date, "portid": "chokepoint1", "portname": "Suez Canal",
                "n_total": value, "capacity": value * 100000,
            }})
        return rows

    def test_drop_event(self):
        src = source_dict(id="pw", kind="portwatch", domain="logistics", config={
            "window": 7, "baseline": 28, "threshold_pct": 25, "min_baseline": 10,
            "min_baseline_capacity": 10000,
        })
        items = portwatch.parse_records(self._features(50), src)
        self.assertTrue(any(i.event_hint["event_type"] == "chokepoint_disruption" for i in items))
        hit = [i for i in items if i.event_hint["event_type"] == "chokepoint_disruption"][0]
        self.assertLess(hit.event_hint["magnitude"]["change_pct"], -40)

    def test_zero_latest_is_not_event(self):
        src = source_dict(id="pw", kind="portwatch", domain="logistics", config={
            "window": 7, "baseline": 28, "threshold_pct": 25, "min_baseline": 10,
            "min_baseline_capacity": 10000,
        })
        self.assertEqual(portwatch.parse_records(self._features(0), src), [])


class UkPoliceTests(unittest.TestCase):
    def test_parse_crime(self):
        crimes = [{
            "id": 123, "category": "violent-crime", "month": "2026-08",
            "location": {"latitude": "51.5074", "longitude": "-0.1278",
                         "street": {"name": "On or near Test Street"}},
            "outcome_status": None,
        }]
        src = source_dict(id="uk", kind="ukpolice", domain="crime",
                          config={"max_per_city": 10,
                                  "categories": ["violent-crime", "robbery"]})
        items = ukpolice.parse_crimes(
            crimes, {"name": "London", "lat": 51.5074, "lon": -0.1278}, "2026-08", src)
        self.assertEqual(len(items), 1)
        hint = items[0].event_hint
        self.assertEqual(hint["domain"], "crime")
        self.assertEqual(hint["event_type"], "assault")
        self.assertEqual(hint["country"], "GB")
        self.assertEqual(hint["time_precision"], "month")
        self.assertAlmostEqual(hint["lat"], 51.5074)


class CorroborationTests(unittest.TestCase):
    def _event(self):
        return {"geo_precision": "city", "time_precision": "day", "signals": []}

    def _sig(self, publisher, tier="major_media", title="Airstrike on Kyiv",
             country="US", lang="en"):
        return {"publisher": publisher, "source_tier": tier, "title": title,
                "publisher_country": country, "language": lang, "source_id": publisher}

    def test_social_only(self):
        sigs = [self._sig("tg1", "social"), self._sig("tg2", "social")]
        c = events.corroborate(self._event(), sigs)
        self.assertTrue(c["social_only"])
        self.assertEqual(c["level"], "social_only")
        self.assertEqual(c["independent_sources"], 0)

    def test_single(self):
        c = events.corroborate(self._event(), [self._sig("BBC")])
        self.assertEqual(c["level"], "single")
        self.assertEqual(c["independent_sources"], 1)

    def test_medium(self):
        sigs = [self._sig("BBC", title="Airstrike on Kyiv"),
                self._sig("Reuters", title="Missile hits Kyiv")]
        c = events.corroborate(self._event(), sigs)
        self.assertEqual(c["level"], "medium")
        self.assertEqual(c["independent_sources"], 2)

    def test_strong(self):
        sigs = [self._sig("BBC", title="Airstrike on Kyiv", country="GB"),
                self._sig("Reuters", title="Missile hits Kyiv", country="US"),
                self._sig("Kyiv Post", title="Explosions in Kyiv", country="UA", lang="uk")]
        c = events.corroborate(self._event(), sigs)
        self.assertEqual(c["level"], "strong")
        self.assertEqual(c["independent_sources"], 3)
        self.assertGreaterEqual(len(c["countries"]), 2)

    def test_strong_same_country(self):
        sigs = [self._sig("BBC", title="Airstrike on Kyiv", country="GB"),
                self._sig("Sky News", title="Missile hits Kyiv", country="GB"),
                self._sig("ITV", title="Explosions in Kyiv", country="GB")]
        c = events.corroborate(self._event(), sigs)
        self.assertEqual(c["level"], "strong")
        self.assertFalse(c["cross_border"])
        self.assertTrue(any("同一国家" in n for n in c["notes"]))

    def test_syndication_collapsed(self):
        sigs = [self._sig("BBC", title="Airstrike on Kyiv"),
                self._sig("Reuters", title="Airstrike on Kyiv"),
                self._sig("AP", title="Airstrike on Kyiv")]
        c = events.corroborate(self._event(), sigs)
        self.assertEqual(c["independent_sources"], 1)
        self.assertGreaterEqual(c["syndication_collapsed"], 2)

    def test_dataset_is_not_human_confirmation(self):
        sigs = [self._sig("GDELT", tier="dataset", title="RUSSIA -> UKRAINE")]
        c = events.corroborate(self._event(), sigs)
        self.assertEqual(c["level"], "dataset")
        self.assertEqual(c["countries"], [])
        self.assertTrue(any("数据集" in n for n in c["notes"]))


class ArticleTests(unittest.TestCase):
    def test_extract_title_and_excerpt(self):
        html = """<html><head><title>Test Article Title</title>
        <meta name="description" content="This is a test description long enough to be used as an excerpt.">
        </head><body><p>First paragraph that is definitely long enough to be an excerpt fallback.</p></body></html>"""
        data = article.extract(html)
        self.assertEqual(data["title"], "Test Article Title")
        self.assertIn("test description", data["excerpt"])

    def test_extract_first_paragraph_fallback(self):
        html = "<html><head><title>T</title></head><body><p>This is the first paragraph and it is long enough to be extracted as an excerpt.</p></body></html>"
        data = article.extract(html)
        self.assertIn("first paragraph", data["excerpt"])

    def test_safe_url_rejects_private_and_file(self):
        for url in ("file:///etc/passwd", "http://localhost/x", "http://127.0.0.1/x"):
            with self.assertRaises(ValueError):
                article._safe_url(url)

    def test_fetch_and_cache(self):
        from unittest.mock import patch
        url = "https://example.com/article-cache-test"
        html = "<html><head><title>Cached Title</title></head><body><p>This is a cached article paragraph long enough to pass the threshold.</p></body></html>"
        with patch.object(article, "_safe_url", return_value=url), \
                patch.object(article.fetch, "fetch_text", return_value=html):
            first = article.fetch_article(url)
            self.assertTrue(first["ok"], first)
            self.assertEqual(first["title"], "Cached Title")
            second = article.fetch_article(url)
            self.assertTrue(second["cached"])
            self.assertEqual(second["title"], "Cached Title")


class TranslationTests(unittest.TestCase):
    def setUp(self):
        translate._ollama_down_until = 0.0
        translate._news_down_until = 0.0

    def tearDown(self):
        translate._ollama_down_until = 0.0
        translate._news_down_until = 0.0

    def test_ollama_timeout_marks_cooldown(self):
        from unittest.mock import patch
        with patch.object(translate, "_ollama_one", side_effect=TimeoutError("slow")):
            with self.assertRaises(translate.TranslationError):
                translate._ollama("text", "zh", "en")
        self.assertFalse(translate.ollama_ready())

    def test_probe_failure_marks_down(self):
        from unittest.mock import patch
        with patch("urllib.request.OpenerDirector.open", side_effect=TimeoutError("slow")):
            self.assertFalse(translate.probe_ollama(timeout=0.1))
        self.assertFalse(translate.ollama_ready())

    def test_chain_skips_ollama_during_cooldown(self):
        import time as _time
        translate._ollama_down_until = _time.monotonic() + 60
        names = [name for name, _fn in translate._chain()]
        self.assertNotIn("ollama", names)
        self.assertTrue(set(names).issubset({"news", "ollama"}))

    def test_local_chain_only_local_providers(self):
        names = [name for name, _fn in translate._chain()]
        self.assertTrue(set(names).issubset({"news", "ollama"}))
        self.assertNotIn("google_web", names)
        self.assertNotIn("apertium", names)
        self.assertNotIn("mymemory", names)

    def test_google_web_response(self):
        from unittest.mock import patch
        raw = b'[[["\\u4f60\\u597d\\uff0c\\u4e16\\u754c", "Hello world"]], null, "en"]'
        with patch.object(translate.urllib.request, "urlopen", return_value=io.BytesIO(raw)) as mocked:
            text, model = translate._google_web("Hello world", "zh", "en")
        self.assertEqual(text, "你好，世界")
        self.assertEqual(model, "google_web")
        self.assertIn("tl=zh-CN", mocked.call_args[0][0].full_url)

    def test_apertium_response_and_supported_pairs(self):
        from unittest.mock import patch
        raw = b'{"responseStatus":200,"responseData":{"translatedText":"Hola mundo"}}'
        with patch.object(translate.urllib.request, "urlopen", return_value=io.BytesIO(raw)) as mocked:
            text, model = translate._apertium("Hello world", "es", "en")
        self.assertEqual(text, "Hola mundo")
        self.assertEqual(model, "apertium")
        self.assertIn("langpair=eng%7Cspa", mocked.call_args[0][0].full_url)
        with self.assertRaises(translate.TranslationError):
            translate._apertium("Hello world", "zh", "en")

    def test_fallback_and_cache(self):
        from unittest.mock import patch
        text = "Unique translation test sentence 2026-10-23"
        with patch.object(translate, "_news",
                          side_effect=translate.TranslationError("proxy offline")), \
                patch.object(translate, "_google_web",
                             side_effect=AssertionError("cloud provider must not be called")), \
                patch.object(translate, "_apertium",
                             side_effect=AssertionError("cloud provider must not be called")), \
                patch.object(translate, "_mymemory",
                             side_effect=AssertionError("cloud provider must not be called")), \
                patch.object(translate, "_ollama",
                             return_value=("测试译文", "ollama:qwen3:14b")):
            first = translate.translate(text, "zh")
            self.assertTrue(first["ok"], first)
            self.assertEqual(first["translation"], "测试译文")
            self.assertEqual(first["provider"], "ollama")
            second = translate.translate(text, "zh")
            self.assertTrue(second["cached"])
            self.assertEqual(second["translation"], "测试译文")

    def test_unchanged_translation_is_rejected(self):
        from unittest.mock import patch
        text = "Unique unchanged translation test 2026-10-23"
        with patch.object(translate, "_news",
                          side_effect=translate.TranslationError("proxy offline")), \
                patch.object(translate, "_google_web",
                             side_effect=translate.TranslationError("offline")), \
                patch.object(translate, "_apertium",
                             side_effect=translate.TranslationError("unsupported")), \
                patch.object(translate, "_ollama",
                             side_effect=translate.TranslationError("offline")), \
                patch.object(translate, "_mymemory",
                             return_value=(text, "mymemory:test")):
            r = translate.translate(text, "zh")
            self.assertFalse(r["ok"])
            self.assertTrue(r["providers"])

    def test_chinese_is_passthrough(self):
        r = translate.translate("俄罗斯军队炮击哈尔科夫", "zh")
        self.assertTrue(r["ok"])
        self.assertEqual(r["provider"], "none")
        self.assertEqual(r["translation"], "俄罗斯军队炮击哈尔科夫")


class StorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.reset_connection()
        db.init_db()
        db.upsert_source(source_dict(id="rss-a", name="RSS A"))

    def test_insert_and_query(self):
        src = source_dict(id="rss-a", name="RSS A")
        item = RawItem(
            external_id="a1", url="https://e.com/a",
            title="Airstrike hits Kyiv, killing three civilians",
            body="Airstrike hits Kyiv, killing three civilians. Russia said...",
            published_at="2026-10-23T02:45:00+00:00",
            publisher="RSS A", publisher_country="US", source_tier="major_media",
            domain_hint="war", language="en",
        )
        eid = events.handle_item(src, item)
        self.assertIsNotNone(eid)
        rows, total = db.query_events(hours=24 * 365, limit=20)
        self.assertGreaterEqual(total, 1)
        ev = db.get_event(eid)
        self.assertEqual(ev["domain"], "war")
        self.assertGreaterEqual(ev["signal_count"], 1)
        # Idempotent re-ingest
        events.handle_item(src, item)
        rows2, _ = db.query_events(hours=24 * 365, limit=20)
        self.assertEqual(len(rows), len(rows2))

    def test_cluster_and_corroboration(self):
        src_a = source_dict(id="rss-b", name="RSS B")
        src_b = source_dict(id="rss-c", name="RSS C")
        item_a = RawItem(
            external_id="b1", url="https://e.com/b",
            title="Airstrike on Kyiv kills three civilians",
            body="Airstrike on Kyiv kills three civilians",
            published_at="2026-10-23T03:00:00+00:00",
            publisher="RSS B", publisher_country="GB", source_tier="major_media",
            domain_hint="war", language="en",
        )
        events.handle_item(src_a, item_a)
        item_b = RawItem(
            external_id="c1", url="https://e.com/c",
            title="Airstrike on Kyiv kills three civilians",
            body="Airstrike on Kyiv kills three civilians",
            published_at="2026-10-23T03:05:00+00:00",
            publisher="RSS C", publisher_country="DE", source_tier="major_media",
            domain_hint="war", language="de",
        )
        events.handle_item(src_b, item_b)
        rows, _ = db.query_events(hours=24 * 365, q="Kyiv", limit=50)
        self.assertTrue(rows)
        lead = max(rows, key=lambda x: x["signal_count"])
        self.assertGreaterEqual(lead["corroboration"]["independent_sources"], 1)
        self.assertGreaterEqual(lead["signal_count"], 1)

    def test_analysis_title_dropped(self):
        src = source_dict(id="rss-analysis", name="RSS Analysis")
        item = RawItem(
            external_id="an1", url="https://e.com/an",
            title="How are Ukraine strikes driving US fuel prices?",
            body="Analysis of the oil market.",
            published_at="2026-10-23T02:30:00+00:00",
            publisher="RSS Analysis", publisher_country="US", source_tier="major_media",
            domain_hint="war", language="en",
        )
        self.assertIsNone(events.handle_item(src, item))

    def test_title_location_preferred_over_body(self):
        src = source_dict(id="rss-loc", name="RSS Loc")
        item = RawItem(
            external_id="loc1", url="https://e.com/loc",
            title="Houthi strike on Saudi airport kills 2",
            body="Iran condemned the attack and warned of consequences.",
            published_at="2026-10-22T18:00:00+00:00",
            publisher="RSS Loc", publisher_country="US", source_tier="major_media",
            domain_hint="war", language="en",
        )
        eid = events.handle_item(src, item)
        ev = db.get_event(eid)
        self.assertEqual(ev["country"], "SA")

    def test_watchboard(self):
        wb = {"id": "wb-ua", "name": "Ukraine", "domain": "war",
              "definition": {"countries": ["UA"], "event_types": ["strike", "armed_clash"]}}
        db.upsert_watchboard(wb)
        rows, total = db.query_events(hours=24 * 365, watchboard=wb, limit=20)
        self.assertGreaterEqual(total, 1)
        self.assertTrue(all(r["country"] == "UA" for r in rows))

    def test_watchboard_owner_isolation(self):
        wb = {"id": "wb-owner-a", "name": "Owner A", "domain": "war",
              "definition": {}}
        self.assertTrue(db.upsert_watchboard(wb, "<EMAIL>"))
        self.assertIn("wb-owner-a", [x["id"] for x in db.list_watchboards("<EMAIL>")])
        self.assertNotIn("wb-owner-a", [x["id"] for x in db.list_watchboards("<EMAIL>")])
        self.assertIsNone(db.get_watchboard("wb-owner-a", "<EMAIL>"))
        # 另一个邮箱不能覆盖同 ID 的看板。
        self.assertFalse(db.upsert_watchboard(
            {"id": "wb-owner-a", "name": "Hijack", "definition": {}}, "<EMAIL>"))
        self.assertEqual(db.get_watchboard("wb-owner-a")["name"], "Owner A")

    def test_source_type_media_filter_is_applied_after_counts(self):
        rows, total = db.query_events(hours=24 * 365, source_type="media", limit=10)
        self.assertGreater(total, 0)
        self.assertTrue(all((e.get("media_count") or 0) > 0 for e in rows))

    def test_compact_counts_from_corroboration(self):
        rows = [{"id": "no-signals", "corroboration": {"media_signals": 2, "social_signals": 1}}]
        db._attach_counts(rows)
        self.assertEqual(rows[0]["media_count"], 2)
        self.assertEqual(rows[0]["social_count"], 1)
        self.assertFalse(rows[0]["is_gdelt"])

    def test_digest(self):
        wb = {"id": "wb-digest", "name": "Digest Test", "domain": "war",
              "definition": {"countries": ["UA"], "event_types": []}}
        db.upsert_watchboard(wb)
        d = db.digest(hours=24 * 365, per_topic=1, watchboard_id="wb-digest")
        self.assertEqual(len(d["topics"]), 1)
        t = d["topics"][0]
        self.assertEqual(t["id"], "wb-digest")
        self.assertGreaterEqual(t["total"], 1)
        self.assertTrue(t["latest"])
        self.assertIn("rest_count", t)
        self.assertIn("importance", t["latest"][0])

    def test_digest_latest_prefers_media_over_social(self):
        media = {"id": "ev-media", "summary": "media report", "occurred_at": "2026-10-20T00:00:00+00:00",
                 "media_count": 1, "social_count": 0, "confidence": 0.5, "event_type": "strike",
                 "corroboration": {"independent_sources": 1}}
        social = {"id": "ev-social", "summary": "social post", "occurred_at": "2026-10-23T00:00:00+00:00",
                  "media_count": 0, "social_count": 1, "confidence": 0.3, "event_type": "strike",
                  "corroboration": {"independent_sources": 0, "social_only": True}}
        part = db._split_digest([social, media], per_topic=1)
        self.assertEqual([e["id"] for e in part["latest"]], ["ev-media"])

    def test_digest_latest_prefers_human_media_over_gdelt(self):
        human = {"id": "ev-human", "summary": "reported", "occurred_at": "2026-10-20T00:00:00+00:00",
                 "media_count": 1, "social_count": 0, "confidence": 0.5, "event_type": "strike",
                 "is_gdelt": False, "corroboration": {"independent_sources": 1}}
        gdelt = {"id": "ev-gdelt", "summary": "coded", "occurred_at": "2026-10-23T00:00:00+00:00",
                 "media_count": 1, "social_count": 0, "confidence": 0.5, "event_type": "strike",
                 "is_gdelt": True, "corroboration": {"independent_sources": 1, "dataset": True}}
        part = db._split_digest([gdelt, human], per_topic=1)
        self.assertEqual([e["id"] for e in part["latest"]], ["ev-human"])

    def test_importance_prefers_stronger_event(self):
        weak = {"confidence": 0.3, "event_type": "other", "occurred_at": "2026-10-01T00:00:00+00:00",
                "corroboration": {"independent_sources": 1}}
        strong = {"confidence": 0.9, "event_type": "mass_violence", "occurred_at": "2026-10-23T00:00:00+00:00",
                  "corroboration": {"independent_sources": 4, "official": True}}
        self.assertGreater(db.event_importance(strong), db.event_importance(weak))


class MultilingualTests(unittest.TestCase):
    """The specialist catalog spans languages absent from the original taxonomy."""

    def test_german_strike(self):
        r = taxonomy.classify("Russischer Luftangriff auf Kiew: Mehrere Verletzte", None, "war")
        self.assertEqual(r["domain"], "war")
        self.assertIn(r["event_type"], ("strike", "casualty"))

    def test_polish_casualty(self):
        r = taxonomy.classify("Nalot na Kijów, są zabici i ranni", None, "war")
        self.assertEqual(r["domain"], "war")
        self.assertIn(r["event_type"], ("strike", "casualty"))

    def test_turkish_strike(self):
        r = taxonomy.classify("Kiev'e füze saldırısı: yaralılar var", None, "war")
        self.assertEqual(r["domain"], "war")
        self.assertEqual(r["event_type"], "strike")

    def test_hebrew_port(self):
        r = taxonomy.classify("נמל חיפה: עומס מכולות", None, "logistics")
        self.assertEqual(r["domain"], "logistics")
        self.assertEqual(r["event_type"], "port_anomaly")

    def test_korean_prototype(self):
        r = taxonomy.classify("조선소에서 새 구축함 시제품 공개", None, "equipment")
        self.assertEqual(r["domain"], "equipment")
        self.assertEqual(r["event_type"], "prototype")

    def test_italian_contract(self):
        r = taxonomy.classify("Nuovo contratto per il caccia, produzione in serie", None, "equipment")
        self.assertEqual(r["domain"], "equipment")
        self.assertIn(r["event_type"], ("contract_award", "production"))

    def test_japanese_deployment(self):
        r = taxonomy.classify("防衛省、新型ミサイルの配備を決定", None, "equipment")
        self.assertEqual(r["domain"], "equipment")
        self.assertEqual(r["event_type"], "deployment")

    def test_pack_is_loaded(self):
        self.assertIn("luftangriff", taxonomy.taxonomy()["war"]["event_types"]["strike"]["keywords"])
        self.assertIn("רכש", taxonomy.taxonomy()["equipment"]["event_types"]["contract_award"]["keywords"])


class CorroborationLevelTests(unittest.TestCase):
    def _sig(self, publisher, country, language, tier="major_media", title=None):
        return {"publisher": publisher, "publisher_country": country,
                "language": language, "source_tier": tier,
                "title": title or f"Headline from {publisher}",
                "url": "https://example.com/" + publisher}

    def test_two_cross_border_sources_are_strong(self):
        c = events.corroborate({}, [
            self._sig("A", "GB", "en"), self._sig("B", "DE", "de"),
        ])
        self.assertEqual(c["level"], "strong")
        self.assertTrue(c["cross_border"])

    def test_two_same_country_sources_are_medium(self):
        c = events.corroborate({}, [
            self._sig("A", "US", "en"), self._sig("B", "US", "en"),
        ])
        self.assertEqual(c["level"], "medium")

    def test_two_sources_with_official_are_strong(self):
        c = events.corroborate({}, [
            self._sig("A", "US", "en"),
            self._sig("B", "US", "en", tier="official"),
        ])
        self.assertEqual(c["level"], "strong")
        self.assertTrue(c["official"])


class SearchTests(unittest.TestCase):
    def test_short_alias_does_not_match_inside_word(self):
        self.assertFalse(search._contains("zzzz notfound", "un"))
        self.assertTrue(search._contains("un mission", "un"))
        terms, _ = search.expand_query("zzzz notfound")
        self.assertNotIn("united nations", terms)

    def test_arbitrary_keyword_returns_raw_signal(self):
        now = textutil.now_iso()
        db.insert_signal({
            "id": "sig_search_iphone_duo", "source_id": "search-test",
            "external_id": "iphone-duo", "url": "https://example.com/iphone-duo",
            "title": "Apple's foldable iPhone Duo launches in China",
            "body": "Apple's iPhone Duo and touchscreen MacBook could accelerate OLED adoption.",
            "language": "en", "published_at": now, "fetched_at": now,
            "content_hash": "search-test-hash", "publisher": "Test",
            "publisher_country": "US", "source_tier": "major_media",
            "domain_hint": "equipment",
        })
        res = search.search("iphone duo", hours=720, limit=20)
        self.assertGreaterEqual(len(res["signals"]), 1)
        self.assertTrue(any("iPhone Duo" in (s.get("title") or "") for s in res["signals"]))

    def test_search_source_type_filters_signals(self):
        now = textutil.now_iso()
        db.insert_signal({
            "id": "sig_search_social_lula", "source_id": "social-test",
            "external_id": "social-lula", "url": "https://example.com/social-lula",
            "title": "Lula social test post", "body": "Lula social test body.",
            "language": "pt", "published_at": now, "fetched_at": now,
            "content_hash": "social-lula-hash", "publisher": "Mastodon Test",
            "publisher_country": "BR", "source_tier": "social",
            "domain_hint": "general",
        })
        social = search.search("Lula social test", hours=720, source_type="social")
        self.assertTrue(social["signals"])
        self.assertTrue(all(s.get("source_tier") == "social" for s in social["signals"]))
        media = search.search("Lula social test", hours=720, source_type="media")
        self.assertFalse(any(s.get("source_tier") == "social" for s in media["signals"]))
        only_events = search.search("Lula social test", hours=720, events_only=True)
        self.assertEqual(only_events["signals"], [])
        self.assertEqual(only_events["counts"]["signal_matches"], 0)

    def test_saudi_query_expands_across_languages(self):
        terms, groups = search.expand_query("沙特国防部大楼被攻击 高层阵亡")
        joined = " ".join(terms)
        self.assertIn("السعودية", joined)
        self.assertIn("وزارة الدفاع", joined)
        self.assertIn("استهداف", joined)
        labels = {g["label"] for g in groups}
        self.assertIn("沙特", labels)
        self.assertIn("国防部", labels)
        self.assertIn("阵亡/死亡", labels)
        self.assertIn("高层/领导层", labels)

    def test_headline_matching_beats_long_body(self):
        _, groups = search.expand_query("沙特国防部大楼被攻击 高层阵亡")
        target = "القوات المسلحة اليمنية تعلن استهداف وزارة الدفاع السعودية ومطارَي الدمام وأبها"
        generic_title = "Saudi missile plant expansion may produce more powerful missiles, study says"
        generic_body = ("Saudi Arabia attack killed senior officials defense ministry building "
                        "casualties missiles strike")
        target_hits = search._relevance(target, "", groups, [])
        generic_hits = search._relevance(generic_title, generic_body, groups, [])
        self.assertGreaterEqual(target_hits[0], 3)
        self.assertLess(generic_hits[0], target_hits[0])


class FeedCatalogTests(unittest.TestCase):
    def setUp(self):
        self.feeds = config.feeds_config()["feeds"]

    def test_size_and_unique_ids(self):
        self.assertGreaterEqual(len(self.feeds), 130)
        ids = [f["id"] for f in self.feeds]
        ids += [f["id"] for f in config.sources_config().get("extra_feeds", [])]
        ids += [s["id"] for s in config.sources_config().get("sources", [])]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_feed_has_domain_and_url(self):
        domains = {"war", "crime", "organized_crime", "logistics", "equipment",
                   "elections"}
        for f in self.feeds:
            self.assertIn(f.get("domain_hint"), domains, f["id"])
            self.assertTrue(f.get("url", "").startswith("http"), f["id"])
            self.assertTrue(f.get("publisher"), f["id"])

    def test_general_international_outlets_removed(self):
        banned = {"bbc-world", "nyt-world", "guardian-world", "cnn-world", "aljazeera-en",
                  "france24-en", "dw-world", "reuters-world", "ap-world", "cnbc-world"}
        self.assertFalse(banned & {f["id"] for f in self.feeds})

    def test_google_news_is_site_scoped(self):
        for f in self.feeds:
            if f.get("kind") == "aggregator":
                self.assertIn("news.google.com/rss/search", f["url"])
                self.assertIn("site%3A", f["url"])

    def test_language_breadth(self):
        langs = {f.get("language") for f in self.feeds}
        self.assertGreaterEqual(len(langs), 10)
        for lang in ("en", "zh", "ar", "ru", "es", "tr", "he", "ko"):
            self.assertIn(lang, langs)

    def test_official_tier_mapping(self):
        from server.connectors.base import tier_from_ownership
        self.assertEqual(tier_from_ownership("official"), "official")
        self.assertEqual(tier_from_ownership("public"), "major_media")

    def test_signal_metadata_refresh(self):
        sig = {"id": "sig-tier-refresh", "source_id": "tier-test", "title": "x",
               "source_tier": "major_media", "fetched_at": "2026-01-01T00:00:00+00:00"}
        db.insert_signal(sig)
        sig["source_tier"] = "official"
        db.insert_signal(sig)
        self.assertEqual(db.get_signal("sig-tier-refresh")["source_tier"], "official")


if __name__ == "__main__":
    unittest.main(verbosity=2)
