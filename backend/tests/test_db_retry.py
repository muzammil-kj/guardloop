from unittest.mock import patch

import httpx
import jwt
import pytest

from app.db import supabase_client
from app.db.supabase_client import harden_session

URL = "https://example.supabase.co"
OK = httpx.Response(200, json=[])


def dropped():
    return httpx.RemoteProtocolError("Server disconnected without sending a response.")


def client_with(handler):
    return harden_session(httpx.Client(transport=httpx.MockTransport(handler), base_url=URL))


def test_a_dropped_read_is_retried_and_succeeds():
    calls = []

    def handler(request):
        calls.append(request.method)
        if len(calls) == 1:
            raise dropped()
        return OK

    with patch.object(supabase_client, "RETRY_DELAY_SECONDS", 0):
        response = client_with(handler).get("/rest/v1/escalations")
    assert response.status_code == 200
    assert calls == ["GET", "GET"]


def test_a_dropped_update_is_retried_and_succeeds():
    calls = []

    def handler(request):
        calls.append(request.method)
        if len(calls) == 1:
            raise dropped()
        return OK

    with patch.object(supabase_client, "RETRY_DELAY_SECONDS", 0):
        response = client_with(handler).patch("/rest/v1/escalations?id=eq.1", json={"status": "approved"})
    assert response.status_code == 200
    assert calls == ["PATCH", "PATCH"]


def test_a_dropped_insert_is_never_retried():
    """An insert may already have been applied. Retrying it could create a duplicate row."""
    calls = []

    def handler(request):
        calls.append(request.method)
        raise dropped()

    with pytest.raises(httpx.RemoteProtocolError):
        client_with(handler).post("/rest/v1/agent_events", json={"x": 1})
    assert calls == ["POST"]


def test_a_read_that_keeps_failing_gives_up_after_two_attempts():
    calls = []

    def handler(request):
        calls.append(request.method)
        raise dropped()

    with patch.object(supabase_client, "RETRY_DELAY_SECONDS", 0):
        with pytest.raises(httpx.RemoteProtocolError):
            client_with(handler).get("/rest/v1/escalations")
    assert len(calls) == supabase_client.MAX_ATTEMPTS


def test_other_network_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(request.method)
        raise httpx.ConnectError("no route to host")

    with pytest.raises(httpx.ConnectError):
        client_with(handler).get("/rest/v1/escalations")
    assert calls == ["GET"]


def test_the_log_never_contains_the_query_string(caplog):
    calls = []

    def handler(request):
        calls.append(request.method)
        if len(calls) == 1:
            raise dropped()
        return OK

    with patch.object(supabase_client, "RETRY_DELAY_SECONDS", 0), caplog.at_level("WARNING"):
        client_with(handler).get("/rest/v1/api_keys?key_hash=eq.secret-value&select=*")
    assert "secret-value" not in caplog.text
    assert "/rest/v1/api_keys" in caplog.text


def test_the_real_supabase_client_recovers_from_a_dropped_read():
    """End to end through the real library: a real PostgREST query, with the first connection dropped."""
    from supabase import create_client

    key = jwt.encode({"role": "service_role", "iss": "supabase"}, "x" * 32, algorithm="HS256")
    calls = []

    def handler(request):
        calls.append(request.method)
        if len(calls) == 1:
            raise dropped()
        return OK

    with patch.object(supabase_client, "RETRY_DELAY_SECONDS", 0):
        client = create_client(URL, key)
        client.postgrest.session = harden_session(
            httpx.Client(transport=httpx.MockTransport(handler), base_url=f"{URL}/rest/v1")
        )
        result = client.table("escalations").select("*").execute()
    assert result.data == []
    assert calls == ["GET", "GET"]


def test_get_supabase_wraps_the_session_it_creates():
    fake_client = type("C", (), {})()
    fake_client.postgrest = type("P", (), {})()
    fake_client.postgrest.session = httpx.Client()
    with patch.object(supabase_client, "create_client", return_value=fake_client):
        supabase_client.get_supabase.cache_clear()
        try:
            client = supabase_client.get_supabase()
        finally:
            supabase_client.get_supabase.cache_clear()
    assert client.postgrest.session.request.__name__ == "request_with_retry"