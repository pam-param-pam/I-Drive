import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlparse

import httpx
from prometheus_client import Counter, Gauge, Histogram

from website.core.errors import (
    BadRequestError,
    DiscordBlockError,
    NoAvailableDiscordCredentialError,
)


class DiscordMetrics:
    """Discord API metrics; labels never contain credentials or resource IDs."""

    _http_labels = ("credential_type", "method", "route", "status")
    HTTP_REQUESTS = Counter("idrive_discord_http_requests_total", "HTTP attempts including retries.", _http_labels)
    HTTP_REQUEST_DURATION = Histogram("idrive_discord_http_request_duration_seconds", "HTTP attempt duration.", _http_labels)
    HTTP_EXCEPTIONS = Counter("idrive_discord_http_exceptions_total", "HTTP transport exceptions.", ("credential_type", "method", "route", "exception"))
    FILE_URL_CACHE = Counter("idrive_discord_file_url_cache_total", "File URL cache lookups.", ("result",))
    FILE_URL_RESOLUTION_DURATION = Histogram("idrive_discord_file_url_resolution_duration_seconds", "Complete file URL resolution duration including failures.", ("cache_result",))
    RETRIES = Counter("idrive_discord_retries_total", "Retry waits scheduled.", ("credential_type", "reason"))
    RETRY_DELAY = Histogram("idrive_discord_retry_delay_seconds", "Actual retry sleep duration.", ("credential_type", "reason"))
    RATE_LIMITS = Counter("idrive_discord_rate_limits_total", "HTTP 429 responses.", ("credential_type", "scope"))
    RATE_LIMIT_RETRY_AFTER = Histogram("idrive_discord_rate_limit_retry_after_seconds", "Reported rate limit delay.", ("credential_type", "scope"))
    CREDENTIAL_ACQUISITIONS = Counter("idrive_discord_credential_acquisitions_total", "Credential acquisition attempts.", ("credential_type", "outcome"))
    CREDENTIAL_WAIT = Histogram("idrive_discord_credential_wait_seconds", "Actual sleep due to unavailable credentials.", ("credential_type",))
    CREDENTIAL_BLOCKS = Counter("idrive_discord_credential_blocks_total", "Credential blocking events.", ("credential_type", "reason"))
    REQUESTS_IN_FLIGHT = Gauge("idrive_discord_requests_in_flight", "HTTP attempts currently executing.", ("credential_type",), multiprocess_mode="livesum")
    _cache_result = ContextVar("discord_url_cache_result", default=None)

    @staticmethod
    def route(url):
        path = urlparse(url).path
        path = re.sub(r"^/api/v[0-9]+", "", path)
        path = re.sub(r"/webhooks/[^/]+/[^/]+", "/webhooks/:id/:token", path)
        return re.sub(r"/[0-9]+(?=/|$)", "/:id", path) or "/"

    @classmethod
    def request(cls, credential_type, operation, *, method, **kwargs):
        route = cls.route(kwargs.get("url", kwargs.get("path", "")))
        started = time.perf_counter()
        status = "exception"
        gauge = cls.REQUESTS_IN_FLIGHT.labels(credential_type)
        gauge.inc()
        try:
            response = operation(method=method, **kwargs)
            status = str(response.status_code)
            if response.status_code == 429:
                try:
                    data = response.json()
                except ValueError:
                    data = {}
                if not isinstance(data, dict):
                    data = {}
                scope = "global" if data.get("global") else "route"
                cls.RATE_LIMITS.labels(credential_type, scope).inc()
                try:
                    delay = float(data.get("retry_after", response.headers.get("Retry-After", "nan")))
                    if 0 <= delay < float("inf"):
                        cls.RATE_LIMIT_RETRY_AFTER.labels(credential_type, scope).observe(delay)
                except (TypeError, ValueError):
                    pass
            return response
        except httpx.RequestError as error:
            cls.HTTP_EXCEPTIONS.labels(credential_type, method, route, type(error).__name__).inc()
            raise
        finally:
            cls.HTTP_REQUESTS.labels(credential_type, method, route, status).inc()
            cls.HTTP_REQUEST_DURATION.labels(credential_type, method, route, status).observe(time.perf_counter() - started)
            gauge.dec()

    @classmethod
    def acquire(cls, credential_type, operation, credential):
        outcome = "acquired"
        try:
            return operation(credential)
        except NoAvailableDiscordCredentialError:
            outcome = "unavailable"
            raise
        except DiscordBlockError:
            outcome = "globally_blocked"
            raise
        except BadRequestError:
            outcome = "not_found"
            raise
        except Exception:
            outcome = "error"
            raise
        finally:
            cls.CREDENTIAL_ACQUISITIONS.labels(credential_type, outcome).inc()

    @classmethod
    def sleep(cls, credential_type, reason, delay):
        cls.RETRIES.labels(credential_type, reason).inc()
        started = time.perf_counter()
        try:
            time.sleep(delay)
        finally:
            elapsed = time.perf_counter() - started
            cls.RETRY_DELAY.labels(credential_type, reason).observe(elapsed)
            if reason == "credential_unavailable":
                cls.CREDENTIAL_WAIT.labels(credential_type).observe(elapsed)

    @classmethod
    @contextmanager
    def file_url_resolution(cls):
        result = {}
        token = cls._cache_result.set(result)
        started = time.perf_counter()
        try:
            yield
        finally:
            if "result" in result:
                cls.FILE_URL_RESOLUTION_DURATION.labels(result["result"]).observe(time.perf_counter() - started)
            cls._cache_result.reset(token)
