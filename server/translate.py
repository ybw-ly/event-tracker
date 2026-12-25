# -*- coding: utf-8 -*-
"""Translation provider chain.

Order (2026-11-26 起，与新闻脉冲共用一套翻译中枢):
1. 新闻脉冲 /api/translate 代理（8765）：用户在新闻页面配置的接口链
   (Libre/Ollama/MyMemory/DeepL/Google/Azure/OpenAI兼容/百度/有道/自定义)，
   并复用新闻侧 SQLite 缓存 —— 同一段文本两个工具只翻一次。
2. Google 网页翻译（免 Key，非正式公开 API）—— 新闻脉冲没在跑时的云端兜底。
3. Apertium public API（免 Key，仅支持部分欧洲语言对）。
4. Local Ollama（private，文本不出机器）。
5. MyMemory public API (no key; final fallback).

环境变量：
- TRANSLATE_PROVIDER=auto（默认，news→google_web→apertium→ollama→mymemory）
- TRANSLATE_PROVIDER=ollama 强制仅本地；=mymemory 仅 MyMemory；=google_web 仅 Google 网页翻译
- NEWS_TRANSLATE_URL 覆盖新闻脉冲地址；NEWS_TRANSLATE_TIMEOUT 改代理超时
- TRANSLATE_FALLBACK=0 关闭 MyMemory 兜底；NEWS_TRANSLATE_ENABLED=0 禁用代理
- GOOGLE_WEB_TRANSLATE_ENABLED=0 禁用 Google；APERTIUM_TRANSLATE_ENABLED=0 禁用 Apertium
"""
from __future__ import annotations

import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from hashlib import sha1

from . import db
from .textutil import detect_language, now_iso

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:14b")
OLLAMA_FALLBACK_MODEL = os.environ.get("OLLAMA_FALLBACK_MODEL", "")
TRANSLATE_PROVIDER = os.environ.get("TRANSLATE_PROVIDER", "auto").lower()
TRANSLATE_FALLBACK = os.environ.get("TRANSLATE_FALLBACK", "0").lower() not in (
    "0", "false", "off", "no",
)
TRANSLATE_LOCAL_ONLY = os.environ.get("TRANSLATE_LOCAL_ONLY", "1").lower() not in (
    "0", "false", "off", "no",
)
MAX_CHARS = 2000
MYMEMORY_MAX = 600
OLLAMA_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "90"))
MYMEMORY_TIMEOUT = float(os.environ.get("MYMEMORY_TIMEOUT", "12"))
GOOGLE_WEB_URL = os.environ.get(
    "GOOGLE_WEB_TRANSLATE_ENDPOINT", "https://translate.googleapis.com/translate_a/single"
)
GOOGLE_WEB_TIMEOUT = float(os.environ.get("GOOGLE_WEB_TRANSLATE_TIMEOUT", "10"))
GOOGLE_WEB_ENABLED = os.environ.get("GOOGLE_WEB_TRANSLATE_ENABLED", "1").lower() not in (
    "0", "false", "off", "no",
)
APERTIUM_URL = os.environ.get("APERTIUM_TRANSLATE_ENDPOINT", "https://apertium.org/apy").rstrip("/")
APERTIUM_TIMEOUT = float(os.environ.get("APERTIUM_TRANSLATE_TIMEOUT", "10"))
APERTIUM_ENABLED = os.environ.get("APERTIUM_TRANSLATE_ENABLED", "1").lower() not in (
    "0", "false", "off", "no",
)
OLLAMA_COOLDOWN = int(os.environ.get("OLLAMA_COOLDOWN", "600"))
_ollama_down_until = 0.0

# --- 新闻脉冲翻译中枢代理（共用自动翻译） ---
NEWS_URL = os.environ.get("NEWS_TRANSLATE_URL", "http://127.0.0.1:8765").rstrip("/")
NEWS_TIMEOUT = float(os.environ.get("NEWS_TRANSLATE_TIMEOUT", "95"))
NEWS_ENABLED = os.environ.get("NEWS_TRANSLATE_ENABLED", "1").lower() not in (
    "0", "false", "off", "no",
)
NEWS_COOLDOWN = int(os.environ.get("NEWS_TRANSLATE_COOLDOWN", "300"))
_news_down_until = 0.0

PROVIDER_LABELS = {
    "news": "新闻脉冲接口",
    "google_web": "Google 网页翻译（免 Key）",
    "apertium": "Apertium 免费接口",
    "ollama": "本地 Ollama",
    "mymemory": "MyMemory 云端",
}

PROMPT = """You are a professional news translator. Translate the following news headline and snippet into {language}.
Rules:
- Output only the translation, no explanations or quotation marks.
- Preserve proper nouns, numbers and place names; use the standard Chinese name when one exists.
- Keep it concise and natural, suitable for a news timeline.

Text:
{text}"""

SOURCE_CODES = {
    "zh": "zh-CN", "zh-Hant": "zh-TW", "en": "en", "ja": "ja", "ko": "ko",
    "ru": "ru", "es": "es", "fr": "fr", "de": "de", "ar": "ar", "pt": "pt",
    "tr": "tr", "hi": "hi", "id": "id", "vi": "vi", "th": "th", "it": "it",
    "fa": "fa", "he": "he", "uk": "uk", "nl": "nl", "pl": "pl", "sv": "sv",
}
TARGET_CODES = {"zh": "zh-CN", "zh-Hant": "zh-TW"}
APERTIUM_CODES = {
    "en": "eng", "es": "spa", "fr": "fra", "pt": "por", "it": "ita",
    "ru": "rus", "uk": "ukr",
}
APERTIUM_PAIRS = {
    ("en", "es"), ("es", "en"), ("es", "fr"), ("fr", "es"),
    ("es", "pt"), ("pt", "es"), ("es", "it"), ("it", "es"),
    ("ru", "uk"), ("uk", "ru"),
}


class TranslationError(RuntimeError):
    pass


def _digest(source: str, target: str, text: str) -> str:
    return sha1((source + "\0" + target + "\0" + text).encode("utf-8")).hexdigest()


def _cache_get(digest: str, target: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT translated_text, source_text, model FROM translations "
            "WHERE text_hash=? AND target=?",
            (digest, target),
        ).fetchone()
    if not row:
        return None
    # Ignore legacy cache rows where the provider returned the source unchanged.
    if (row["translated_text"] or "").strip() == (row["source_text"] or "").strip():
        return None
    stored = row["model"] or ""
    provider = stored.split(":", 1)[0] if stored else "cache"
    return {
        "translation": row["translated_text"],
        "model": stored,
        "provider": provider,
        "provider_label": PROVIDER_LABELS.get(provider, provider),
        "cached": True,
    }


def _cache_put(digest: str, target: str, source_text: str, translated: str, model: str) -> None:
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO translations
               (text_hash,target,source_text,translated_text,model,created_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(text_hash,target) DO UPDATE SET
                 translated_text=excluded.translated_text, model=excluded.model,
                 created_at=excluded.created_at""",
            (digest, target, source_text, translated, model, now_iso()),
        )
        conn.commit()


def _log(message: str) -> None:
    print(f"[translate] {message}", flush=True)


def ollama_ready() -> bool:
    return time.monotonic() >= _ollama_down_until


def _mark_ollama_down(reason: str) -> None:
    global _ollama_down_until
    _ollama_down_until = time.monotonic() + max(0, OLLAMA_COOLDOWN)
    _log(f"ollama cooldown {OLLAMA_COOLDOWN}s: {reason}")


def _ollama_one(text: str, target: str, model: str) -> tuple[str, str]:
    language = "Traditional Chinese" if target == "zh-Hant" else "Simplified Chinese"
    payload = {
        "model": model,
        "prompt": PROMPT.format(language=language, text=text),
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0.1, "num_predict": 420},
    }
    request = urllib.request.Request(
        OLLAMA_URL + "/api/generate",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=OLLAMA_TIMEOUT) as response:
        body = json.loads(response.read().decode("utf-8"))
    translated = (body.get("response") or "").strip()
    if translated.startswith("<think>"):
        end = translated.find("</think>")
        if end >= 0:
            translated = translated[end + len("</think>"):].strip()
    if not translated:
        raise TranslationError("Ollama 返回空译文")
    return translated, f"ollama:{model}"


def probe_ollama(timeout: float = 25.0) -> bool:
    """Cheap startup probe so the first user click does not wait for model loading.

    A hung model still answers /api/tags, so we try a 2-token generation.
    If it does not answer within `timeout`, mark Ollama down and retry later.
    """
    if not ollama_ready():
        return False
    for model in [m for m in (OLLAMA_MODEL, OLLAMA_FALLBACK_MODEL) if m]:
        payload = {
            "model": model,
            "prompt": "Reply with OK",
            "stream": False,
            "think": False,
            "keep_alive": "5m",
            "options": {"temperature": 0, "num_predict": 2},
        }
        request = urllib.request.Request(
            OLLAMA_URL + "/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=timeout) as response:
                json.loads(response.read().decode("utf-8"))
            _log(f"ollama probe ok ({model})")
            return True
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            _mark_ollama_down(f"probe {model}: HTTP {exc.code}")
            return False
        except Exception as exc:
            _mark_ollama_down(f"probe {model}: {type(exc).__name__}: {str(exc)[:80]}")
            return False
    _mark_ollama_down("probe: no model available")
    return False


def _ollama(text: str, target: str, source: str) -> tuple[str, str]:
    global _ollama_down_until
    if not ollama_ready():
        raise TranslationError("Ollama 最近响应超时，正在冷却，已跳过")
    models = [m for m in (OLLAMA_MODEL, OLLAMA_FALLBACK_MODEL) if m]
    last_error = ""
    for model in models:
        try:
            result = _ollama_one(text, target, model)
            _ollama_down_until = 0.0
            return result
        except urllib.error.HTTPError as exc:
            last_error = f"{model}: HTTP {exc.code}"
            if exc.code == 404:
                continue  # model not pulled; try the fallback tag
            _mark_ollama_down(last_error)
            raise TranslationError(last_error) from exc
        except Exception as exc:
            last_error = f"{model}: {type(exc).__name__}: {str(exc)[:120]}"
            _mark_ollama_down(last_error)
            raise TranslationError(last_error) from exc
    raise TranslationError("Ollama 模型未安装（" + last_error + "）")


def _google_web(text: str, target: str, source: str) -> tuple[str, str]:
    params = {
        "client": "gtx",
        "sl": SOURCE_CODES.get(source, source or "auto"),
        "tl": TARGET_CODES.get(target, target),
        "dt": "t",
        "q": text[:1500],
    }
    url = GOOGLE_WEB_URL + ("&" if "?" in GOOGLE_WEB_URL else "?") + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "EventTracker/0.1"}
    )
    try:
        with urllib.request.urlopen(request, timeout=GOOGLE_WEB_TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
        segments = body[0] if isinstance(body, list) and body else []
        translated = "".join(
            str(segment[0]) for segment in segments
            if isinstance(segment, list) and segment and segment[0]
        ).strip()
    except Exception as exc:
        raise TranslationError(f"Google 网页翻译请求失败：{str(exc)[:120]}") from exc
    if not translated:
        raise TranslationError("Google 网页翻译返回空译文")
    return html.unescape(translated), "google_web"


def _apertium(text: str, target: str, source: str) -> tuple[str, str]:
    if (source, target) not in APERTIUM_PAIRS:
        raise TranslationError(f"Apertium 不支持 {source or 'auto'} → {target}")
    params = {
        "q": text[:1500],
        "langpair": f"{APERTIUM_CODES[source]}|{APERTIUM_CODES[target]}",
    }
    request = urllib.request.Request(
        APERTIUM_URL + "/translate?" + urllib.parse.urlencode(params),
        headers={"Accept": "application/json", "User-Agent": "EventTracker/0.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=APERTIUM_TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise TranslationError(f"Apertium 请求失败：{str(exc)[:120]}") from exc
    translated = (body.get("responseData", {}).get("translatedText") or "").strip()
    if body.get("responseStatus") not in (200, "200") or not translated:
        raise TranslationError("Apertium 返回异常或空译文")
    return html.unescape(translated), "apertium"


def _news(text: str, target: str, source: str) -> tuple[str, str]:
    """代理到新闻脉冲 (global-news-timeline) 的 /api/translate。

    应用用户在新闻页面里配置的完整接口链与其 SQLite 缓存；响应结构与
    本工具一致（ok/translation/provider_label…），直接透传提供者信息。
    """
    global _news_down_until
    if not news_ready():
        raise TranslationError("新闻脉冲翻译代理冷却中（服务未响应？）")
    # 事件追踪是公开工具：即使新闻侧配置了付费接口，也只允许免费链。
    payload: dict = {"text": text, "target": target, "fast": False, "free_only": True}
    if source:
        payload["source"] = source
    request = urllib.request.Request(
        NEWS_URL + "/api/translate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=NEWS_TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8"))
            detail = str(err.get("error") or "")[:120]
        except Exception:
            detail = f"HTTP {exc.code}"
        _mark_news_down(f"{detail}")
        raise TranslationError(f"新闻脉冲翻译：{detail}") from exc
    except Exception as exc:
        _mark_news_down(f"{type(exc).__name__}: {str(exc)[:100]}")
        raise TranslationError(f"新闻脉冲翻译不可达：{str(exc)[:120]}") from exc
    translated = (body.get("translation") or "").strip()
    if not body.get("ok") or not translated:
        raise TranslationError(
            "新闻脉冲翻译未返回译文：" + str(body.get("error") or "")[:120]
        )
    _news_down_until = 0.0
    underlying = str(body.get("provider") or "auto")
    return translated, f"news:{underlying}"


def news_ready() -> bool:
    return time.monotonic() >= _news_down_until


def _mark_news_down(reason: str) -> None:
    global _news_down_until
    _news_down_until = time.monotonic() + max(0, NEWS_COOLDOWN)
    _log(f"news proxy cooldown {NEWS_COOLDOWN}s: {reason}")


def _mymemory(text: str, target: str, source: str) -> tuple[str, str]:
    src = SOURCE_CODES.get(source or "", "en")
    tgt = TARGET_CODES.get(target, target)
    query = urllib.parse.urlencode({"q": text[:MYMEMORY_MAX], "langpair": f"{src}|{tgt}"})
    request = urllib.request.Request(
        "https://api.mymemory.translated.net/get?" + query,
        headers={"User-Agent": "EventTracker/0.1 (local event research)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=MYMEMORY_TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise TranslationError(f"MyMemory 请求失败：{str(exc)[:120]}") from exc
    translated = (body.get("responseData", {}).get("translatedText") or "").strip()
    status = body.get("responseStatus")
    if not translated or status not in (200, "200") or "MYMEMORY WARNING" in translated.upper():
        raise TranslationError("MyMemory 返回异常或达到免费额度")
    return translated, "mymemory"


def _chain() -> list[tuple[str, object]]:
    forced = {
        "ollama": ("ollama", _ollama),
        "mymemory": ("mymemory", _mymemory),
        "news": ("news", _news),
        "google_web": ("google_web", _google_web),
        "apertium": ("apertium", _apertium),
    }
    if TRANSLATE_PROVIDER in forced:
        return [forced[TRANSLATE_PROVIDER]]
    if TRANSLATE_LOCAL_ONLY:
        chain: list[tuple[str, object]] = []
        if NEWS_ENABLED and news_ready():
            chain.append(("news", _news))
        if ollama_ready():
            chain.append(("ollama", _ollama))
        return chain
    chain: list[tuple[str, object]] = []
    if NEWS_ENABLED and news_ready():
        chain.append(("news", _news))
    if GOOGLE_WEB_ENABLED:
        chain.append(("google_web", _google_web))
    if APERTIUM_ENABLED:
        chain.append(("apertium", _apertium))
    if ollama_ready():
        chain.append(("ollama", _ollama))   # 冷却中静默跳过（不刷日志）
    if TRANSLATE_FALLBACK:
        chain.append(("mymemory", _mymemory))
    return chain


def cached_translation(text: str, target: str = "zh", source: str | None = None) -> dict | None:
    text = (text or "").strip()
    if not text:
        return None
    text = text[:MAX_CHARS]
    source = source or detect_language(text)
    cached = _cache_get(_digest(source, target, text), target)
    return {"ok": True, **cached} if cached else None


def translate(text: str, target: str = "zh", source: str | None = None) -> dict:
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "Empty text"}
    text = text[:MAX_CHARS]
    source = source or detect_language(text)
    if source == target or (source == "zh" and target in ("zh", "zh-Hans")):
        return {"ok": True, "translation": text, "provider": "none",
                "provider_label": "原文", "cached": True, "model": ""}
    digest = _digest(source, target, text)
    cached = _cache_get(digest, target)
    if cached:
        return {"ok": True, **cached}

    errors: list[str] = []
    for provider, function in _chain():
        try:
            translated, model = function(text, target, source)  # type: ignore[operator]
            if translated.strip() == text.strip():
                errors.append(f"{PROVIDER_LABELS.get(provider, provider)}: 未产生译文")
                continue
            _cache_put(digest, target, text, translated, model)
            return {
                "ok": True,
                "translation": translated,
                "model": model,
                "provider": provider,
                "provider_label": PROVIDER_LABELS.get(provider, provider),
                "cached": False,
            }
        except Exception as exc:
            errors.append(f"{PROVIDER_LABELS.get(provider, provider)}: {str(exc)[:180]}")
    return {
        "ok": False,
        "error": "翻译失败。可启动本地 Ollama，或检查网络/翻译额度。",
        "providers": errors,
    }
