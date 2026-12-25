# -*- coding: utf-8 -*-
"""Small HTTP client with gzip, conditional GET and proxy support."""
from __future__ import annotations

import gzip
import io
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass

from . import config


class FetchError(Exception):
    def __init__(self, message: str, status: int | None = None, retry_after: int = 0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


@dataclass
class FetchResult:
    status: int
    body: bytes
    headers: dict
    url: str
    not_modified: bool = False


# GDELT redirects HTTP to HTTPS on a host whose certificate revocation check
# fails behind the local VPN proxy. It is reachable directly.
BYPASS_PROXY_HOSTS = {"data.gdeltproject.org"}


# Verified public RSS/Atom publishers. Only a transport reset on one of these
# exact URLs may use the direct route during an existing retry. HTTP responses,
# certificate failures, redirects and other feeds keep their ordinary policy.
_DIRECT_RETRY_FEEDS = frozenset({
    'https://www.gov.uk/search/news-and-communications.atom?organisations%5B%5D=serious-fraud-office',
    'https://www.police.govt.nz/rss/news',
})


def _transient_connection(exc: Exception) -> bool:
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return False
    return isinstance(reason, (ssl.SSLEOFError, ConnectionResetError, ConnectionAbortedError)) or (
        isinstance(reason, ssl.SSLError) and getattr(reason, "reason", None) in {
            "UNEXPECTED_EOF_WHILE_READING", "TLSV1_ALERT_INTERNAL_ERROR",
        }
    )


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect target before urllib follows it."""

    def __init__(self, validator):
        self.validator = validator

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        self.validator(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(url: str = "", redirect_validator=None, *, direct: bool = False) -> urllib.request.OpenerDirector:
    # ProxyHandler() with no args uses urllib.request.getproxies(), which reads
    # environment variables and (on Windows) the registry proxy settings.
    host = urllib.parse.urlsplit(url).hostname or ""
    proxy = urllib.request.ProxyHandler({}) if direct or host in BYPASS_PROXY_HOSTS \
        else urllib.request.ProxyHandler()
    handlers = [
        proxy,
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    ]
    if redirect_validator is not None:
        handlers.append(_SafeRedirectHandler(redirect_validator))
    return urllib.request.build_opener(*handlers)


def http_get(url: str, timeout: int | None = None, headers: dict | None = None,
             etag: str | None = None, last_modified: str | None = None,
             redirect_validator=None) -> FetchResult:
    settings = config.settings()
    timeout = int(timeout or settings.get("timeout_seconds", 25))
    hdrs = {
        "User-Agent": settings.get("user_agent", "EventTracker/0.1"),
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "en,zh;q=0.8,ru;q=0.6,es;q=0.5,ar;q=0.4",
    }
    if headers:
        hdrs.update(headers)
    if etag:
        hdrs["If-None-Match"] = etag
    if last_modified:
        hdrs["If-Modified-Since"] = last_modified
    # TLS resets and 502/503/504 are common behind flaky proxies and CDNs.
    # Retry only those; 403/404/429 are deliberate responses and must not be
    # hammered.
    attempts = 3
    direct_retry = False
    for attempt in range(attempts):
        try:
            opener = _opener(url, redirect_validator, direct=True) if direct_retry else _opener(url, redirect_validator)
            direct_retry = False
            # ProxyHandler mutates Request.host and adds tunnel state in place.
            # A retry must start with the original URL and validators.
            req = urllib.request.Request(url, headers=hdrs)
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                encoding = (resp.headers.get("Content-Encoding") or "").lower()
                if encoding == "gzip":
                    raw = gzip.decompress(raw)
                elif encoding == "deflate":
                    try:
                        raw = zlib.decompress(raw)
                    except zlib.error:
                        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                return FetchResult(
                    status=resp.status,
                    body=raw,
                    headers={k.lower(): v for k, v in resp.headers.items()},
                    url=resp.geturl(),
                )
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return FetchResult(304, b"", {k.lower(): v for k, v in exc.headers.items()}, url, True)
            retry_after = 0
            try:
                retry_after = max(0, int(exc.headers.get("Retry-After") or 0))
            except (TypeError, ValueError):
                from email.utils import parsedate_to_datetime
                import math
                try:
                    when = parsedate_to_datetime(exc.headers["Retry-After"])
                    retry_after = max(0, math.ceil(when.timestamp() - time.time()))
                except (TypeError, ValueError, OverflowError, OSError, IndexError):
                    pass
            if not retry_after and exc.code in (502, 503, 504) and attempt < attempts - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"HTTP {exc.code} for {url}", exc.code, retry_after) from exc
        except (urllib.error.URLError, TimeoutError, ssl.SSLError, OSError) as exc:
            if attempt == 0 and url in _DIRECT_RETRY_FEEDS and _transient_connection(exc):
                direct_retry = True
            if attempt < attempts - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc
    raise FetchError(f"request failed for {url}")


def fetch_text(url: str, **kwargs) -> str:
    return decode_text(http_get(url, **kwargs))


def decode_text(result: FetchResult) -> str:
    # Prefer strict UTF-8: most feeds/APIs are UTF-8 even when they declare a
    # legacy charset, and decoding UTF-8 as Latin-1 produces "ï¿½" mojibake.
    try:
        return result.body.decode("utf-8")
    except UnicodeDecodeError:
        pass
    charset = "utf-8"
    ctype = result.headers.get("content-type", "")
    if "charset=" in ctype:
        charset = ctype.split("charset=", 1)[1].split(";", 1)[0].strip()
    try:
        return result.body.decode(charset, "replace")
    except LookupError:
        return result.body.decode("utf-8", "replace")


def fetch_json(url: str, **kwargs):
    return json.loads(fetch_text(url, **kwargs))


def fetch_bytes(url: str, **kwargs) -> bytes:
    return http_get(url, **kwargs).body


def open_zip_member(data: bytes, suffix: str = ".csv") -> tuple[str, bytes]:
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(suffix)]
        if not names:
            names = zf.namelist()
        name = names[0]
        return name, zf.read(name)
