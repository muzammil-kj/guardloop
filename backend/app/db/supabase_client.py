"""
Supabase client with one safe retry for dropped connections.

Supabase closes idle connections. The client is cached for the life of the process,
so the first request after an idle period can reuse a connection the server has
already closed. httpx then raises "Server disconnected without sending a response".
The next request on the same client succeeds, so one retry recovers.

Only idempotent methods are retried (GET, PATCH, DELETE, HEAD). POST is never
retried, because an insert or RPC may already have been applied before the
connection dropped, and retrying could duplicate a row or a usage count. Those
failures reach the caller, and ingest callers can retry safely with an Idempotency-Key.
"""
import logging
import time
from functools import lru_cache

import httpx
from supabase import Client, create_client

from app.config import settings

logger = logging.getLogger("guardloop.db")

RETRYABLE_METHODS = frozenset({"GET", "PATCH", "DELETE", "HEAD"})
MAX_ATTEMPTS = 2
RETRY_DELAY_SECONDS = 0.2


def _path_only(url) -> str:
    """The URL without its query string, so keys or personal data in parameters never reach the logs."""
    return str(url).split("?", 1)[0]


def harden_session(session: httpx.Client) -> httpx.Client:
    """Wraps session.request so a dropped idempotent request is retried once.
    httpx's get(), patch() and delete() all go through request(), so they are covered too."""
    original = session.request

    def request_with_retry(method, url, *args, **kwargs):
        attempts = MAX_ATTEMPTS if method.upper() in RETRYABLE_METHODS else 1
        for attempt in range(1, attempts + 1):
            try:
                return original(method, url, *args, **kwargs)
            except httpx.RemoteProtocolError:
                if attempt >= attempts:
                    raise
                logger.warning(
                    "Database connection dropped on %s %s; retrying once.",
                    method.upper(), _path_only(url),
                )
                time.sleep(RETRY_DELAY_SECONDS)

    session.request = request_with_retry
    return session


@lru_cache
def get_supabase() -> Client:
    """
    Lazily creates and caches the Supabase client on first use, rather than at import time.
    The PostgREST session is hardened so dropped idempotent requests recover (see module note).
    """
    client = create_client(settings.supabase_url, settings.supabase_secret_key)
    harden_session(client.postgrest.session)
    return client