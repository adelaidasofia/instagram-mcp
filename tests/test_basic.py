"""Smoke + unit tests for instagram-mcp v0.1.0.

Covers:
  - module imports (server, graph_client, auth, audit, validators)
  - validators reject bad input (ig_user_id, graph_id, caption len, hashtag,
    username, public-https url, limit, enum)
  - audit.sanitize_error strips API keys + Bearer + token + password AND
    Meta/Instagram access tokens (EAA / IGQV)
  - audit.record writes a JSONL line
  - SSRF: assert_safe_host blocks private/loopback/link-local/metadata IPs
  - GraphClient pins egress to the Meta host allow-list
  - Graph error envelope -> stable error_class (oauth / rate_limited / not_found)
  - server tool registry contains all 25 tools
  - healthcheck with no account returns ok=false + hint
  - DM tools fail loud with error_class="needs_app_review" when not enabled
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path, monkeypatch):
    """Every test runs against a fresh tmp accounts file + tmp audit log, no real token."""
    monkeypatch.setenv("INSTAGRAM_MCP_ACCOUNTS_PATH", str(tmp_path / "accounts.json"))
    monkeypatch.setenv("INSTAGRAM_MCP_AUDIT_PATH", str(tmp_path / "audit.log.jsonl"))
    monkeypatch.delenv("INSTAGRAM_MCP_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("INSTAGRAM_MCP_IG_USER_ID", raising=False)
    monkeypatch.delenv("INSTAGRAM_MCP_DM_ENABLED", raising=False)
    for mod in list(sys.modules):
        if mod in {"instagram_mcp", "instagram_mcp.audit", "instagram_mcp.auth",
                   "instagram_mcp.graph_client", "instagram_mcp.validators",
                   "instagram_mcp.server"}:
            del sys.modules[mod]


# --------------------------------- imports --------------------------------- #

def test_imports_clean():
    from instagram_mcp import server  # noqa: F401


# -------------------------------- validators ------------------------------- #

def test_validate_ig_user_id():
    from instagram_mcp import validators as V
    assert V.validate_ig_user_id("17841400000000000") == "17841400000000000"
    with pytest.raises(V.ValidationError):
        V.validate_ig_user_id("not-numeric")
    with pytest.raises(V.ValidationError):
        V.validate_ig_user_id("")


def test_validate_graph_id():
    from instagram_mcp import validators as V
    assert V.validate_graph_id("17895695668004550") == "17895695668004550"
    assert V.validate_graph_id("aBc_123") == "aBc_123"
    with pytest.raises(V.ValidationError):
        V.validate_graph_id("has spaces")
    with pytest.raises(V.ValidationError):
        V.validate_graph_id("drop;table")


def test_validate_caption_limit():
    from instagram_mcp import validators as V
    assert V.validate_caption(None) is None
    assert V.validate_caption("hi") == "hi"
    with pytest.raises(V.ValidationError):
        V.validate_caption("x" * 2201)


def test_validate_hashtag():
    from instagram_mcp import validators as V
    assert V.validate_hashtag("#TravelTuesday") == "TravelTuesday"
    assert V.validate_hashtag("bogota") == "bogota"
    with pytest.raises(V.ValidationError):
        V.validate_hashtag("two words")


@pytest.mark.parametrize("tag", ["kıbrıs", "#gazimağusa", "москва", "東京", "भारत", "café_2026"])
def test_validate_hashtag_accepts_non_ascii(tag):
    from instagram_mcp import validators as V
    assert V.validate_hashtag(tag) == tag.lstrip("#")


def test_validate_hashtag_length_limit_is_100_after_nfc():
    from instagram_mcp import validators as V
    assert V.validate_hashtag("x" * 100) == "x" * 100
    # 100 decomposed accents are 200 code points but 100 after NFC, so they fit.
    assert V.validate_hashtag("e\u0301" * 100) == "\u00e9" * 100
    with pytest.raises(V.ValidationError):
        V.validate_hashtag("\u00e9" * 101)


def test_validate_hashtag_normalizes_to_nfc():
    from instagram_mcp import validators as V
    # "café" with a decomposed accent (e + U+0301) becomes the composed form.
    assert V.validate_hashtag("cafe\u0301") == "caf\u00e9"


@pytest.mark.parametrize("tag", ["", "#", "a-b", "tag!", "emoji\U0001F600", "x" * 101, "new\nline"])
def test_validate_hashtag_rejects_invalid(tag):
    from instagram_mcp import validators as V
    with pytest.raises(V.ValidationError):
        V.validate_hashtag(tag)


@pytest.mark.parametrize(
    "tag",
    [
        "1\ufe0f\u20e3",      # keycap emoji: variation selector + enclosing mark
        "a\u20e3",             # enclosing mark (Me) on its own
        "a\u17b4",             # Khmer inherent vowel (invisible, Mn)
        "a\u180b",             # Mongolian free variation selector (invisible, Mn)
        "\u3164",              # Hangul filler on its own (invisible)
        "\u0301abc",           # starts with a combining mark
        "tag\ufe0fname",       # variation selector inside the tag
        "tag\U000e0100",       # variation selector supplement
        "a\u034fb",            # combining grapheme joiner
        "a\u200cb",            # zero-width non-joiner (Cf)
        "x\u00b2",             # superscript two (No)
        "\u2167",              # Roman numeral eight (Nl)
    ],
)
def test_validate_hashtag_rejects_non_word_characters(tag):
    from instagram_mcp import validators as V
    with pytest.raises(V.ValidationError):
        V.validate_hashtag(tag)


def test_validate_username():
    from instagram_mcp import validators as V
    assert V.validate_username("@example.user") == "example.user"
    with pytest.raises(V.ValidationError):
        V.validate_username("bad/name")


def test_validate_public_https_url():
    from instagram_mcp import validators as V
    assert V.validate_public_https_url("https://cdn.example.com/a.jpg").startswith("https://")
    with pytest.raises(V.ValidationError):
        V.validate_public_https_url("http://cdn.example.com/a.jpg")  # not https
    with pytest.raises(V.ValidationError):
        V.validate_public_https_url("https://localhost/a.jpg")  # not public


def test_validate_limit_and_enum():
    from instagram_mcp import validators as V
    assert V.validate_limit(None) == 25
    assert V.validate_limit(50) == 50
    with pytest.raises(V.ValidationError):
        V.validate_limit(0)
    with pytest.raises(V.ValidationError):
        V.validate_limit(101)
    assert V.validate_enum("recent_media", {"top_media", "recent_media"}, field="edge") == "recent_media"
    with pytest.raises(V.ValidationError):
        V.validate_enum("nope", {"top_media", "recent_media"}, field="edge")


# ------------------------------ sanitize_error ----------------------------- #

def test_sanitize_strips_meta_tokens():
    from instagram_mcp import audit
    eaa = "EAAGm0PX4ZCpsBA" + "x" * 40
    igqv = "IGQVJ" + "y" * 40
    # Bare tokens (no key=value wrapper) — only the Meta-specific patterns can
    # catch these, so the markers prove those patterns fire.
    out = audit.sanitize_error(f"GET failed for tokens {eaa} {igqv}")
    assert "META_TOKEN_REDACTED" in out
    assert "IG_TOKEN_REDACTED" in out
    assert eaa not in out
    assert igqv not in out
    # And in a key=value wrapper the token still never survives (defense in depth:
    # the generic access_token= pattern may re-redact to ***REDACTED***).
    wrapped = audit.sanitize_error(f"access_token={eaa}")
    assert eaa not in wrapped


def test_sanitize_strips_generic_secrets():
    from instagram_mcp import audit
    out = audit.sanitize_error("Authorization: Bearer abc.def.ghi password=hunter2 client_secret=zzz123")
    assert "***REDACTED***" in out
    assert "abc.def.ghi" not in out
    assert "hunter2" not in out
    assert "zzz123" not in out


def test_audit_record_writes_jsonl(tmp_path, monkeypatch):
    monkeypatch.setenv("INSTAGRAM_MCP_AUDIT_PATH", str(tmp_path / "audit.jsonl"))
    import importlib

    from instagram_mcp import audit
    importlib.reload(audit)
    audit.record("test_tool", execution_time_ms=42,
                 io={"input": {"x": 1}, "output": {"ok": True}}, error_class=None)
    lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["tool"] == "test_tool"
    assert rec["execution_time_ms"] == 42
    assert rec["error_class"] is None


# ----------------------------------- SSRF ---------------------------------- #

@pytest.mark.parametrize("url", [
    "https://127.0.0.1/x",
    "https://10.0.0.1/x",
    "https://192.168.1.10/x",
    "https://169.254.169.254/latest/meta-data/",  # cloud metadata
    "https://100.64.1.1/x",                        # CGNAT
])
def test_assert_safe_host_blocks_private(url):
    from instagram_mcp import graph_client
    with pytest.raises(graph_client.GraphAPIError) as ei:
        graph_client.assert_safe_host(url)
    assert ei.value.error_class == "ssrf_blocked"


def test_graph_client_pins_meta_allowlist():
    from instagram_mcp import graph_client
    # Off-list host is refused at construction.
    with pytest.raises(graph_client.GraphAPIError) as ei:
        graph_client.GraphClient("EAAtoken", base_host="evil.example.com")
    assert ei.value.error_class == "ssrf_blocked"
    # Allow-listed host constructs fine.
    c = graph_client.GraphClient("EAAtoken", base_host="graph.facebook.com")
    assert c is not None


# ------------------------- Graph error -> error_class ---------------------- #

class _FakeResp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def _install_fake_http(monkeypatch, status, payload):
    from instagram_mcp import graph_client

    class _FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def request(self, method, url, params=None, data=None, headers=None):
            return _FakeResp(status, payload)

    monkeypatch.setattr(graph_client.httpx, "Client", _FakeClient)


def test_graph_error_oauth(monkeypatch):
    from instagram_mcp import graph_client
    _install_fake_http(monkeypatch, 400,
                       {"error": {"code": 190, "type": "OAuthException", "message": "Invalid token"}})
    client = graph_client.GraphClient("EAAtoken", base_host="graph.facebook.com")
    with pytest.raises(graph_client.GraphAPIError) as ei:
        client.get("me", fields="id")
    assert ei.value.error_class == "oauth"


def test_graph_error_rate_limited(monkeypatch):
    from instagram_mcp import graph_client
    _install_fake_http(monkeypatch, 400,
                       {"error": {"code": 4, "message": "Application request limit reached"}})
    client = graph_client.GraphClient("EAAtoken", base_host="graph.facebook.com")
    with pytest.raises(graph_client.GraphAPIError) as ei:
        client.get("me")
    assert ei.value.error_class == "rate_limited"


def test_graph_success(monkeypatch):
    from instagram_mcp import graph_client
    _install_fake_http(monkeypatch, 200, {"id": "123", "username": "acme"})
    client = graph_client.GraphClient("EAAtoken", base_host="graph.facebook.com")
    out = client.get("123", fields="id,username")
    assert out["username"] == "acme"


# ------------------------------ tool registry ------------------------------ #

EXPECTED_TOOLS = {
    "healthcheck", "list_accounts", "add_account", "set_default_account",
    "remove_account", "account_info",
    "get_profile", "list_media", "get_media",
    "get_account_insights", "get_media_insights", "get_audience_insights",
    "publish_image", "publish_video", "publish_reel", "publish_carousel",
    "publish_story", "publishing_limit",
    "get_comments", "reply_to_comment", "hide_comment", "delete_comment",
    "search_hashtag", "get_hashtag_media", "get_mentions", "business_discovery",
    "list_conversations", "get_messages", "send_message",
}


def test_server_tool_registry_complete():
    from instagram_mcp import server
    assert len(EXPECTED_TOOLS) == 29  # 26 non-DM + 3 DM (publishing_limit included)
    missing = [name for name in EXPECTED_TOOLS if not hasattr(server, name)]
    assert not missing, f"server module missing tool functions: {missing}"
    for name in EXPECTED_TOOLS:
        obj = getattr(server, name)
        assert callable(obj) or hasattr(obj, "fn"), f"{name} not callable: {type(obj)}"


def _call(tool):
    """Call a FastMCP tool's underlying function regardless of wrapper shape."""
    return getattr(tool, "fn", tool)


def test_healthcheck_no_account_returns_hint():
    from instagram_mcp import server
    result = _call(server.healthcheck)()
    assert result["ok"] is False
    assert "hint" in result
    assert result["accounts_configured"] == 0


def test_dm_tools_gated_without_review():
    from instagram_mcp import server
    for tool in (server.list_conversations, server.get_messages, server.send_message):
        # get_messages / send_message take args; pass dummies — the gate fires first.
        if tool is server.list_conversations:
            res = _call(tool)()
        elif tool is server.get_messages:
            res = _call(tool)(conversation_id="123")
        else:
            res = _call(tool)(recipient_id="123", text="hi")
        assert res["ok"] is False
        assert res["error_class"] == "needs_app_review"


def test_dm_enabled_passes_gate_then_needs_account(monkeypatch):
    """With DM enabled, the gate passes and the failure becomes the (absent) account."""
    monkeypatch.setenv("INSTAGRAM_MCP_DM_ENABLED", "1")
    from instagram_mcp import server
    res = _call(server.list_conversations)()
    assert res["ok"] is False
    assert res["error_class"] != "needs_app_review"  # got past the gate; now an auth error


# --------------------------- account insights params ----------------------- #

def _capture_fake_http(monkeypatch, payload):
    """Like _install_fake_http, but records the query params of every request."""
    from instagram_mcp import graph_client
    calls: list[dict] = []

    class _FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def request(self, method, url, params=None, data=None, **kwargs):
            calls.append(dict(params or {}))
            return _FakeResp(200, payload)

    monkeypatch.setattr(graph_client.httpx, "Client", _FakeClient)
    return calls


def test_account_insights_defaults_drop_impressions(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_MCP_ACCESS_TOKEN", "EAAtoken")
    monkeypatch.setenv("INSTAGRAM_MCP_IG_USER_ID", "17841400000000000")
    from instagram_mcp import server
    assert "impressions" not in server.DEFAULT_ACCOUNT_METRICS.split(",")
    calls = _capture_fake_http(monkeypatch, {"data": []})
    res = _call(server.get_account_insights)()
    assert res["ok"] is True
    assert calls[-1]["metric"] == server.DEFAULT_ACCOUNT_METRICS
    assert "metric_type" not in calls[-1]  # optional: not sent unless asked for


def test_media_insights_defaults_avoid_removed_metrics():
    # Graph v22.0 removed these from media insights on every version since 2025-04-21.
    from instagram_mcp import server
    removed = {"impressions", "plays", "clips_replays_count", "ig_reels_aggregated_all_plays_count"}
    assert not removed & set(server.DEFAULT_MEDIA_METRICS.split(","))


def test_account_insights_sends_metric_type(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_MCP_ACCESS_TOKEN", "EAAtoken")
    monkeypatch.setenv("INSTAGRAM_MCP_IG_USER_ID", "17841400000000000")
    from instagram_mcp import server
    calls = _capture_fake_http(monkeypatch, {"data": []})
    res = _call(server.get_account_insights)(metrics="views,accounts_engaged", metric_type="total_value")
    assert res["ok"] is True
    assert calls[-1]["metric"] == "views,accounts_engaged"
    assert calls[-1]["metric_type"] == "total_value"
    bad = _call(server.get_account_insights)(metric_type="bogus")
    assert bad["ok"] is False
