"""Offline tests. All app data here is made up and is written only to temporary folders."""
import json
from types import SimpleNamespace as NS

import httpx
import openai
import pytest

import run
from pipeline import agent, fetch, llm, page, schema, score, tools

QUOTE = "Create an API key in settings"
GOOD = dict(one_liner="Does <b>things</b> {{HEAD}}", auth_methods=["api_key"], auth_note="", access="self_serve_free", access_note="",
            api_types=["rest"], api_breadth="broad", api_note="", mcp="none_found", mcp_note="", verdict="ready", main_blocker="none",
            verdict_note="", evidence=[dict(field=f, url="https://example.com/d", quote=QUOTE) for f in ("auth", "access", "api")],
            needs_human=False, human_reason="")
APP = dict(id=1, name="Acme", category="Test", hint="example.com")


def test_rules():
    assert schema.check_rules(GOOD) == []
    assert {p["field"] for p in schema.check_rules(GOOD | {"access": "partner_gated"})} == {"verdict"}
    assert len(schema.check_rules(GOOD | {"evidence": []})) == 3


def test_trial_called_free_is_challenged():
    free = GOOD | {"access": "self_serve_free", "evidence": []}
    assert schema.challenges(free | {"access_note": "Sign up for a 14-day trial."})[0]["by"] == "trial check"
    assert not schema.challenges(free | {"access_note": "The free plan includes API keys."})
    assert not schema.challenges(free | {"access": "self_serve_trial", "access_note": "Only during the trial."})


def test_key_exchanged_for_oauth_token_is_challenged():
    note = "Send client_id and the API key to the token endpoint."
    assert schema.challenges(GOOD | {"auth_methods": ["api_key"], "auth_note": note, "evidence": []})[0]["by"] == "oauth check"
    assert not schema.challenges(GOOD | {"auth_methods": ["oauth2"], "auth_note": note, "evidence": []})
    assert not schema.challenges(GOOD | {"auth_methods": ["oauth2", "api_key"], "auth_note": "Use OAuth or an API key.", "evidence": []})


def test_key_sent_as_basic_username_is_challenged():
    note = "API key as the username with a blank password."
    assert schema.challenges(GOOD | {"auth_methods": ["api_key", "basic"], "auth_note": note, "evidence": []})[0]["by"] == "basic check"
    assert not schema.challenges(GOOD | {"auth_methods": ["api_key"], "auth_note": note, "evidence": []})


def test_quote_match_ignores_layout_not_words():
    assert fetch.quote_found("Create an API key in “settings”", "x Create an\n API  key in settings. y")
    assert not fetch.quote_found("Create an OAuth app in settings", QUOTE)
    assert not fetch.quote_found("API", "API")


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost:8000", "http://169.254.169.254/", "file:///etc/passwd", "http://[::1]/"])
def test_private_addresses_refused(url):
    assert not fetch.is_public(url)


def fake(monkeypatch, tmp_path, replies):
    seen = []

    def create(**kw):
        seen.append(json.loads(json.dumps(kw)))
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return NS(usage=None, choices=[NS(message=NS(content=r))])
    monkeypatch.setattr(llm, "client", lambda: NS(chat=NS(completions=NS(create=create))))
    monkeypatch.setattr(llm, "DATA", tmp_path)
    monkeypatch.setattr(llm, "CACHE", tmp_path / "answers")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return seen


def limited():
    req = httpx.Request("POST", "https://example.com")
    return openai.RateLimitError("slow down", response=httpx.Response(429, request=req), body=None)


def test_bad_json_is_retried_once(monkeypatch, tmp_path):
    seen = fake(monkeypatch, tmp_path, ["{}", json.dumps(GOOD)])
    assert llm.ask(1, "research", "s", "p", schema.Finding) == GOOD
    assert len(seen) == 2 and "did not match" in seen[1]["messages"][-1]["content"]


def test_rate_limit_waits_then_reports_quota(monkeypatch, tmp_path):
    fake(monkeypatch, tmp_path, [limited(), '{"urls": []}'])
    assert llm.ask(1, "pick", "s", "p", schema.Pages) == {"urls": []}
    fake(monkeypatch, tmp_path, [limited() for _ in range(6)])
    with pytest.raises(llm.QuotaReached):
        llm.ask(1, "pick", "s", "another prompt", schema.Pages)


def test_saved_answer_is_reused(monkeypatch, tmp_path):
    seen = fake(monkeypatch, tmp_path, ['{"urls": ["https://a.com"]}'])
    assert llm.ask(1, "pick", "s", "p", schema.Pages) == llm.ask(1, "pick", "s", "p", schema.Pages)
    assert len(seen) == 1


def test_quota_stops_the_run(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "DATA", tmp_path)
    done = []

    def work(app):
        done.append(app["id"])
        raise llm.QuotaReached("x")
    assert run.each([APP | {"id": i} for i in range(1, 30)], "pass1", work, 1) == 29
    assert len(done) < 5


def test_focus_keeps_relevant_passages():
    text = "intro " * 300 + "filler " * 20000 + "Create an API key. OAuth scopes need app review. " + "filler " * 20000
    out = tools.focus(text)
    assert "app review" in out and out.startswith("intro") and len(out) < 15000


def test_links_and_site():
    assert tools.links('{"url":"https://a.com/x","t":"see https://b.io/y."}') == ["https://a.com/x", "https://b.io/y"]
    assert tools.site("https://docs.stripe.com/api") == tools.site("https://stripe.com") == "stripe.com"


def test_verify_revises_and_keeps_first_pass(monkeypatch):
    bad = GOOD | {"access": "paid_plan"}
    monkeypatch.setattr(tools, "catalog", dict)
    monkeypatch.setattr(fetch, "fetch", lambda url, **k: {"status": 200, "text": QUOTE, "via": "http"})
    monkeypatch.setattr(agent, "ask", lambda app_id, stage, *a: {"objections": []} if stage == "critic" else dict(GOOD))
    monkeypatch.setattr(agent, "open_pages", lambda urls, n: [{"url": "https://example.com/d", "text": QUOTE}])
    monkeypatch.setattr(agent, "fresh_pages", lambda app, first: [])
    out = agent.verify(APP, {"finding": bad, "read": []})
    assert bad["access"] == "paid_plan" and out["finding"] == GOOD
    assert out["changed"] == ["access"] and out["open_problems"] == []


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")


def test_score_and_page(tmp_path):
    d = tmp_path / "data"
    quotes = [{**x, "status": "found", "via": "http"} for x in GOOD["evidence"]]
    write(d / "apps.json", [APP])
    write(d / "sample.json", [1])
    write(d / "pass1/001.json", dict(app=APP, finding=GOOD | {"access": "paid_plan"}))
    write(d / "final/001.json", dict(app=APP, finding=GOOD, quotes=quotes, history=[], open_problems=[], changed=["access"]))
    assert "makes no accuracy claim" in page.build(tmp_path).read_text(encoding="utf-8")
    write(d / "human_key.json", {"graded_by": "T", "apps": {"1": {"access": "self_serve_free", "auth_methods": ["oauth2"]}}})
    s = score.score(d)
    assert s["total"] == {"n": 2, "pass1": 0, "final": 1} and len(s["misses"]) == 2
    write(d / "score.json", s)
    text = page.build(tmp_path).read_text(encoding="utf-8")
    assert "50%" in text and "Corrected by a human" in text
    assert "<b>things</b>" not in text and "{{HEAD}}" in text
    draft = {f: GOOD[f] for f in score.GRADED} | {"access": "paid_plan", "why": "", "urls": [], "check": ""}
    write(d / "grading_drafts.json", {"1": draft})
    key = json.loads((d / "human_key.json").read_text(encoding="utf-8"))
    write(d / "human_key.json", key | {"drafted": True})
    s = score.score(d)
    assert s["drafted"] and s["drafts_changed"] == sum(
        not score.same(draft[f], v) for f, v in key["apps"]["1"].items())
    write(d / "score.json", s)
    text = page.build(tmp_path).read_text(encoding="utf-8")
    assert "drafted by Claude" in text and "graded by hand" not in text
