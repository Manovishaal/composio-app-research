"""The questions asked of every app, and the only answers allowed."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

Auth = Literal["oauth2", "api_key", "basic", "token", "other", "none"]
Access = Literal["self_serve_free", "self_serve_trial", "paid_plan", "admin_approval", "partner_gated", "no_public_api"]
Api = Literal["rest", "graphql", "sdk_only", "cli_only", "other", "none"]
Breadth = Literal["broad", "moderate", "narrow", "none"]
Mcp = Literal["official", "community", "none_found"]
Verdict = Literal["ready", "ready_with_friction", "blocked"]
Blocker = Literal["none", "paid_plan", "approval_or_review", "partnership", "no_public_api",
                  "thin_docs", "local_tool_needs_hosting", "other"]
Field = Literal["auth", "access", "api", "mcp", "verdict"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(Strict):
    field: Field
    url: str
    quote: str


class Finding(Strict):
    one_liner: str
    auth_methods: list[Auth]
    auth_note: str
    access: Access
    access_note: str
    api_types: list[Api]
    api_breadth: Breadth
    api_note: str
    mcp: Mcp
    mcp_note: str
    verdict: Verdict
    main_blocker: Blocker
    verdict_note: str
    evidence: list[Evidence]
    needs_human: bool
    human_reason: str


class Objection(Strict):
    field: Field
    problem: str


class Review(Strict):
    objections: list[Objection]


# Fields compared against the human answer key. Lists are compared as sets.
GRADED = ["auth_methods", "access", "api_types", "mcp", "verdict"]

DEFINITIONS = """\
auth_methods: every method documented for calling the API itself; ignore how an MCP server logs in. Judge the credential, not
  the header that carries it. oauth2 = OAuth 2.0 flows; api_key = a static key issued in a dashboard, even when sent as a
  Bearer or Basic header; basic = a username and password, or an account ID paired with a secret; token = a personal access
  token or bot token a user creates by hand (a token obtained through OAuth is oauth2, not token); other = signed requests, JWT key pairs, etc.; none = no credentials.
access (how a developer gets working credentials): self_serve_free = sign up and create them at no cost, including free
  developer/sandbox accounts; self_serve_trial = only during a time- or credit-limited trial; paid_plan = needs a paid
  plan; admin_approval = the vendor must review or approve the app or account before useful access; partner_gated = needs a
  partnership or contact with sales; no_public_api = there is nothing to get credentials for. A local open-source tool that
  needs no credentials is self_serve_free. If several apply, choose the first gate a new developer cannot pass alone.
api_types: rest, graphql, sdk_only, cli_only, other (SOAP, gRPC, websockets), none. List all that are documented. An
  MCP server does not count here.
api_breadth: broad = most of the product; moderate = the core objects; narrow = a few endpoints; none.
mcp: official = published by the vendor; community = only third-party servers; none_found = searched and found none.
verdict: ready = a toolkit can be built today with self-serve credentials; ready_with_friction = buildable, but needs a paid
  plan, review, hosting or similar; blocked = cannot be built without a partnership, or there is no public API.
main_blocker: the biggest obstacle, or none when verdict is ready."""


def check_rules(f: dict) -> list[dict]:
    """Contradictions that code can catch without a model."""
    out = []

    def bad(field, problem):
        out.append({"field": field, "problem": problem, "by": "rules"})

    have = {e["field"] for e in f["evidence"]}
    for field in ("auth", "access", "api"):
        if field not in have:
            bad(field, f"No evidence given for {field}.")
    if f["mcp"] != "none_found" and "mcp" not in have:
        bad("mcp", "Claims an MCP server exists but cites no evidence.")
    if not f["auth_methods"] or ("none" in f["auth_methods"] and len(f["auth_methods"]) > 1):
        bad("auth", "auth_methods is empty or mixes 'none' with real methods.")
    if not f["api_types"] or ("none" in f["api_types"] and len(f["api_types"]) > 1):
        bad("api", "api_types is empty or mixes 'none' with real types.")
    if (f["verdict"] == "ready") != (f["main_blocker"] == "none"):
        bad("verdict", "main_blocker must be 'none' exactly when verdict is 'ready'.")
    if f["verdict"] == "ready" and f["access"] not in ("self_serve_free", "self_serve_trial"):
        bad("verdict", f"verdict is 'ready' but access is '{f['access']}'.")
    if f["access"] in ("partner_gated", "no_public_api") and f["verdict"] != "blocked":
        bad("verdict", f"access is '{f['access']}' but verdict is '{f['verdict']}'.")
    return out


TRIAL = re.compile(r"\btrials?\b", re.I)
EXCHANGE = re.compile(r"client[ _-]?credentials?|client[ _-]?(id|secret)|token endpoint|/oauth/token|exchang\w+ .{0,60}token", re.I)

KEY_AS_USER = re.compile(r"key\b.{0,60}\busername|username.{0,60}\bkey\b|(blank|empty) password|password.{0,20}(blank|empty)", re.I)


def challenges(f: dict) -> list[dict]:
    """Answers that may be right but match known mistakes. Each is raised once, so a well-supported answer can stand."""
    def words(note, field):
        return " ".join([f[note]] + [e["quote"] for e in f["evidence"] if e["field"] == field])

    out = []
    if f["access"] == "self_serve_free" and TRIAL.search(words("access_note", "access") + " " + words("verdict_note", "verdict")):
        out.append({"field": "access", "by": "trial check", "problem":
                    "access is 'self_serve_free' but the notes or quotes mention a trial. Keep it only if a page shows a free plan, "
                    "developer account or sandbox that includes API access after the trial ends. Otherwise it is 'self_serve_trial'."})
    keys = [m for m in f["auth_methods"] if m in ("api_key", "token")]
    if keys and EXCHANGE.search(words("auth_note", "auth")):
        out.append({"field": "auth", "by": "oauth check", "problem":
                    f"Lists {keys}, but the notes or quotes describe getting a token with client credentials. If the key is only used "
                    "to obtain an OAuth access token, the method is 'oauth2' alone. Keep the others only if API calls accept them directly."})
    if {"basic", "api_key"} <= set(f["auth_methods"]) and KEY_AS_USER.search(words("auth_note", "auth")):
        out.append({"field": "auth", "by": "basic check", "problem":
                    "Lists 'basic' as well as 'api_key', but the notes or quotes describe the API key sent as the Basic username. That "
                    "is 'api_key' alone. Keep 'basic' only if the API accepts a person's username and password, or an account ID with a secret."})
    return out


class Pages(Strict):
    urls: list[str]
