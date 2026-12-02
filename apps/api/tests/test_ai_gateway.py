"""Phase 3, Stage 1: the model gateway.

Covers the provider adapters (request shape, answer reading, errors), the practice provider,
cost tracking, monthly and per-task budgets, retries, database rules for AI tables, and the
platform admin AI controls. No real AI provider is called: the network is replaced by
httpx.MockTransport.
"""

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.ai import gateway, providers
from app.ai.models import AIUsageRecord, ModelPolicy, ModelProvider
from app.ai.providers import ChatRequest, Message, ProviderError
from app.core.config import get_settings
from app.core.crypto import encrypt
from app.core.tenancy import set_platform_admin_context, set_tenant_context
from app.modules.audit.models import AuditEvent
from app.modules.organizations.models import Organization
from tests.test_platform_admin import h, login, make_admin, register

KEY = "sk-ant-test-0000000000001234"


@pytest.fixture(autouse=True)
def ai_test_mode(db, monkeypatch):
    monkeypatch.setattr(gateway, "USAGE_SESSION_OVERRIDE", db)
    monkeypatch.setattr(gateway, "_sleep", lambda s: None)
    monkeypatch.setattr(providers, "_transport", None)
    yield


def mock_network(monkeypatch, handler):
    calls = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request, len(calls))

    monkeypatch.setattr(providers, "_transport", httpx.MockTransport(wrapped))
    return calls


def anthropic_ok(text_="Hello from Claude", inp=1200, out=300):
    return httpx.Response(
        200,
        json={
            "model": "claude-test",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": text_}],
            "usage": {"input_tokens": inp, "output_tokens": out},
        },
    )


def REQ(content="Write a tagline", max_out=500):
    return ChatRequest(
        messages=[Message("user", content)], system="You are a marketer.", max_output_tokens=max_out
    )


@pytest.fixture
def org(api, db):
    s = register(api, "owner@bakery.ng", "Bisi Bakery", kind="business")
    org_id = uuid.UUID(s["current_organization_id"])
    return {"id": org_id, "session": s}


def as_tenant(db, org_id):
    set_tenant_context(db, org_id, None)


def as_admin(db, make_user):
    set_platform_admin_context(db, make_user(f"admin-{uuid.uuid4().hex[:6]}@wf.ng").id)


def configure(
    db,
    make_user,
    *,
    kind="anthropic",
    tier="fast",
    in_price="3",
    out_price="15",
    base_url=None,
    max_out=2000,
):
    as_admin(db, make_user)
    p = ModelProvider(id=uuid.uuid4(), kind=kind, name=kind.title(), base_url=base_url)
    if kind != "ollama":
        p.api_key_encrypted = encrypt(KEY, gateway.key_context(p.id))
        p.api_key_last4 = KEY[-4:]
    db.add(p)
    db.flush()
    db.add(
        ModelPolicy(
            tier=tier,
            provider_id=p.id,
            model=f"{kind}-model",
            input_price_per_mtok_usd=Decimal(in_price),
            output_price_per_mtok_usd=Decimal(out_price),
            max_output_tokens=max_out,
        )
    )
    db.flush()
    return p


def usage(db, org_id):
    as_tenant(db, org_id)
    return db.scalars(
        select(AIUsageRecord)
        .where(AIUsageRecord.organization_id == org_id)
        .order_by(AIUsageRecord.created_at)
    ).all()


# --- Provider adapters -------------------------------------------------------------------


def test_anthropic_request_and_answer(monkeypatch):
    calls = mock_network(monkeypatch, lambda r, n: anthropic_ok())
    res = providers.anthropic_complete(REQ(), model="claude-x", api_key=KEY, timeout=5)
    req = calls[0]
    assert str(req.url) == providers.ANTHROPIC_URL
    assert req.headers["x-api-key"] == KEY
    assert req.headers["anthropic-version"] == providers.ANTHROPIC_VERSION
    body = json.loads(req.content)
    assert body["system"] == "You are a marketer." and body["max_tokens"] == 500
    assert body["messages"] == [{"role": "user", "content": "Write a tagline"}]
    assert "temperature" not in body
    assert (res.text, res.input_tokens, res.output_tokens) == ("Hello from Claude", 1200, 300)


def test_openai_request_and_answer(monkeypatch):
    calls = mock_network(
        monkeypatch,
        lambda r, n: httpx.Response(
            200,
            json={
                "model": "gpt-x",
                "choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 7},
            },
        ),
    )
    res = providers.openai_complete(REQ(), model="gpt-x", api_key=KEY, timeout=5)
    req = calls[0]
    assert str(req.url) == providers.OPENAI_URL
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(req.content)
    assert body["messages"][0] == {"role": "system", "content": "You are a marketer."}
    assert body["max_completion_tokens"] == 500
    assert (res.text, res.input_tokens, res.output_tokens) == ("Hi", 50, 7)


def test_ollama_request_and_answer(monkeypatch):
    calls = mock_network(
        monkeypatch,
        lambda r, n: httpx.Response(
            200,
            json={
                "model": "llama3",
                "message": {"role": "assistant", "content": "Hey"},
                "prompt_eval_count": 40,
                "eval_count": 9,
                "done_reason": "stop",
            },
        ),
    )
    res = providers.ollama_complete(
        REQ(), model="llama3", base_url="http://gpu.internal:11434/", api_key=None, timeout=5
    )
    assert str(calls[0].url) == "http://gpu.internal:11434/api/chat"
    body = json.loads(calls[0].content)
    assert body["stream"] is False and body["options"]["num_predict"] == 500
    assert "authorization" not in calls[0].headers
    assert (res.text, res.input_tokens, res.output_tokens) == ("Hey", 40, 9)


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (401, "auth", False),
        (429, "rate_limited", True),
        (503, "provider_503", True),
        (400, "bad_request_400", False),
    ],
)
def test_provider_errors_are_classified_without_leaking_the_key(
    monkeypatch, status, code, retryable
):
    mock_network(monkeypatch, lambda r, n: httpx.Response(status, json={"error": KEY}))
    with pytest.raises(ProviderError) as exc:
        providers.anthropic_complete(REQ(), model="m", api_key=KEY, timeout=5)
    assert exc.value.code == code and exc.value.retryable is retryable
    assert KEY not in str(exc.value)


def test_timeout_is_retryable(monkeypatch):
    def boom(r, n):
        raise httpx.ReadTimeout("slow", request=r)

    mock_network(monkeypatch, boom)
    with pytest.raises(ProviderError) as exc:
        providers.openai_complete(REQ(), model="m", api_key=KEY, timeout=5)
    assert exc.value.code == "timeout" and exc.value.retryable


def test_practice_answers_are_labelled_and_stable():
    a = providers.practice_complete(REQ("Plan a bakery launch"))
    b = providers.practice_complete(REQ("Plan a bakery launch"))
    c = providers.practice_complete(REQ("Something else"))
    assert a.text.startswith(providers.PRACTICE_PREFIX)
    assert a == b and a.text != c.text
    assert a.model == providers.PRACTICE_MODEL and a.input_tokens > 0


# --- Gateway -----------------------------------------------------------------------------


def ctx(org_id, purpose="test.tagline", task_id=None):
    return gateway.CallContext(purpose=purpose, organization_id=org_id, task_id=task_id)


def test_practice_provider_used_until_ai_is_set_up(db, org):
    as_tenant(db, org["id"])
    res = gateway.complete(db, ctx(org["id"]), REQ())
    assert res.text.startswith(providers.PRACTICE_PREFIX)
    [rec] = usage(db, org["id"])
    assert (rec.status, rec.provider_kind, rec.cost_usd) == ("ok", "practice", Decimal(0))
    assert rec.purpose == "test.tagline" and rec.input_tokens > 0


def test_no_practice_in_production_without_setup(db, org, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_practice_provider", "off")
    as_tenant(db, org["id"])
    with pytest.raises(gateway.AINotConfigured):
        gateway.complete(db, ctx(org["id"]), REQ())


def test_real_provider_call_records_tokens_and_cost(db, org, make_user, monkeypatch):
    configure(db, make_user, in_price="3", out_price="15")
    calls = mock_network(monkeypatch, lambda r, n: anthropic_ok(inp=1200, out=300))
    as_tenant(db, org["id"])
    res = gateway.complete(db, ctx(org["id"]), REQ())
    assert res.text == "Hello from Claude" and len(calls) == 1
    assert json.loads(calls[0].content)["model"] == "anthropic-model"
    [rec] = usage(db, org["id"])
    # 1200 * $3 / 1M + 300 * $15 / 1M = 0.0036 + 0.0045
    assert rec.cost_usd == Decimal("0.008100")
    assert (rec.status, rec.provider_kind, rec.input_tokens, rec.output_tokens) == (
        "ok",
        "anthropic",
        1200,
        300,
    )


def test_api_key_is_stored_encrypted(db, make_user):
    p = configure(db, make_user)
    raw = db.execute(
        text("SELECT api_key_encrypted FROM model_providers WHERE id = :i"), {"i": p.id}
    ).scalar()
    assert KEY not in raw and raw.startswith("v1:")


def test_answer_length_is_capped_by_the_model_level(db, org, make_user, monkeypatch):
    configure(db, make_user, max_out=300)
    calls = mock_network(monkeypatch, lambda r, n: anthropic_ok())
    as_tenant(db, org["id"])
    gateway.complete(db, ctx(org["id"]), REQ(max_out=5000))
    assert json.loads(calls[0].content)["max_tokens"] == 300


def test_short_problems_are_retried(db, org, make_user, monkeypatch):
    configure(db, make_user)
    calls = mock_network(monkeypatch, lambda r, n: httpx.Response(429) if n < 3 else anthropic_ok())
    as_tenant(db, org["id"])
    gateway.complete(db, ctx(org["id"]), REQ())
    assert len(calls) == 3
    assert [r.status for r in usage(db, org["id"])] == ["ok"]


def test_lasting_failure_is_recorded_and_reported(db, org, make_user, monkeypatch):
    configure(db, make_user)
    calls = mock_network(monkeypatch, lambda r, n: httpx.Response(503))
    as_tenant(db, org["id"])
    with pytest.raises(gateway.AIProviderFailed) as exc:
        gateway.complete(db, ctx(org["id"]), REQ())
    assert exc.value.code == "provider_503"
    assert len(calls) == get_settings().ai_max_retries + 1
    [rec] = usage(db, org["id"])
    assert (rec.status, rec.error_code, rec.cost_usd) == ("error", "provider_503", Decimal(0))


def test_wrong_key_is_not_retried(db, org, make_user, monkeypatch):
    configure(db, make_user)
    calls = mock_network(monkeypatch, lambda r, n: httpx.Response(401))
    as_tenant(db, org["id"])
    with pytest.raises(gateway.AIProviderFailed):
        gateway.complete(db, ctx(org["id"]), REQ())
    assert len(calls) == 1


def test_disabled_provider_falls_back_to_practice_outside_production(db, org, make_user):
    p = configure(db, make_user)
    p.enabled = False
    db.flush()
    as_tenant(db, org["id"])
    assert gateway.complete(db, ctx(org["id"]), REQ()).model == providers.PRACTICE_MODEL


# --- Budgets -----------------------------------------------------------------------------


def set_budget(db, make_user, org_id, amount):
    as_admin(db, make_user)
    db.get(Organization, org_id).ai_monthly_budget_usd = Decimal(amount)
    db.flush()


def test_monthly_budget_blocks_before_calling_the_provider(db, org, make_user, monkeypatch):
    configure(db, make_user, in_price="3", out_price="15")
    set_budget(db, make_user, org["id"], "0.02")
    calls = mock_network(monkeypatch, lambda r, n: anthropic_ok(inp=1000, out=1000))  # $0.018
    as_tenant(db, org["id"])
    gateway.complete(db, ctx(org["id"]), REQ(max_out=500))
    # Second call: spent 0.018 + worst case (500 out tokens = 0.0075) > 0.02
    with pytest.raises(gateway.AIBudgetExceeded) as exc:
        gateway.complete(db, ctx(org["id"]), REQ(max_out=500))
    assert exc.value.code == "monthly_budget" and len(calls) == 1
    assert [r.status for r in usage(db, org["id"])] == ["ok", "blocked"]


def test_platform_default_budget_applies(db, org, make_user, monkeypatch):
    configure(db, make_user, out_price="15")
    monkeypatch.setattr(get_settings(), "ai_default_monthly_budget_usd", Decimal("0.001"))
    mock_network(monkeypatch, lambda r, n: anthropic_ok())
    as_tenant(db, org["id"])
    with pytest.raises(gateway.AIBudgetExceeded):
        gateway.complete(db, ctx(org["id"]), REQ(max_out=500))


def test_budget_is_per_customer(db, api, org, make_user, monkeypatch):
    other = uuid.UUID(
        register(api, "z@other.ng", "Other Co", kind="business")["current_organization_id"]
    )
    configure(db, make_user)
    set_budget(db, make_user, org["id"], "0.00")
    mock_network(monkeypatch, lambda r, n: anthropic_ok())
    as_tenant(db, org["id"])
    with pytest.raises(gateway.AIBudgetExceeded):
        gateway.complete(db, ctx(org["id"]), REQ())
    as_tenant(db, other)
    assert gateway.complete(db, ctx(other), REQ()).text == "Hello from Claude"


def test_task_headroom_blocks_expensive_calls(db, org, make_user, monkeypatch):
    configure(db, make_user, out_price="15")
    calls = mock_network(monkeypatch, lambda r, n: anthropic_ok())
    as_tenant(db, org["id"])
    with pytest.raises(gateway.AIBudgetExceeded) as exc:
        gateway.complete(
            db, ctx(org["id"]), REQ(max_out=1000), budget_headroom_usd=Decimal("0.001")
        )
    assert exc.value.code == "task_budget" and calls == []


# --- Database rules ----------------------------------------------------------------------


def test_customers_never_see_each_others_usage(db, api, org):
    other = uuid.UUID(
        register(api, "z@other.ng", "Other Co", kind="business")["current_organization_id"]
    )
    as_tenant(db, org["id"])
    gateway.complete(db, ctx(org["id"]), REQ())
    as_tenant(db, other)
    gateway.complete(db, ctx(other), REQ())
    assert db.scalar(select(func.count()).select_from(AIUsageRecord)) == 1
    with pytest.raises(ProgrammingError):  # RLS check: cannot write another customer's row
        with db.begin_nested():
            db.add(
                AIUsageRecord(
                    organization_id=org["id"],
                    purpose="x",
                    tier="fast",
                    provider_kind="practice",
                    model="m",
                    status="ok",
                )
            )
            db.flush()


def test_usage_records_cannot_be_changed_or_deleted(db, org):
    as_tenant(db, org["id"])
    gateway.complete(db, ctx(org["id"]), REQ())
    assert db.execute(text("UPDATE ai_usage_records SET cost_usd = 0")).rowcount == 0
    assert db.execute(text("DELETE FROM ai_usage_records")).rowcount == 0
    assert len(usage(db, org["id"])) == 1


def test_customers_cannot_change_ai_settings_or_their_budget(db, org, make_user):
    p = configure(db, make_user)
    as_tenant(db, org["id"])
    assert db.execute(text("UPDATE model_providers SET enabled = false")).rowcount == 0
    assert db.execute(text("UPDATE model_policies SET model = 'x'")).rowcount == 0
    with pytest.raises(ProgrammingError):
        with db.begin_nested():
            db.add(ModelProvider(kind="openai", name="mine"))
            db.flush()
    with pytest.raises(DBAPIError, match="only a platform admin"):
        with db.begin_nested():
            db.execute(
                text("UPDATE organizations SET ai_monthly_budget_usd = 9999 " "WHERE id = :i"),
                {"i": org["id"]},
            )
    assert db.get(ModelProvider, p.id).enabled is True


# --- Platform admin controls -------------------------------------------------------------


@pytest.fixture
def staff(api, db):
    register(api, "staff@workfluxhq.ng", "Workflux Staff Org", kind="business")
    make_admin(db, "staff@workfluxhq.ng")
    return login(api, "staff@workfluxhq.ng")


def test_customers_cannot_see_ai_admin(api, org):
    s = login(api, "owner@bakery.ng")
    assert api.get("/api/admin/ai/providers").status_code == 404
    assert api.post("/api/admin/ai/test", json={}, headers=h(s)).status_code == 404


def test_superadmin_sets_up_a_provider_and_level(api, db, org, staff, monkeypatch):
    routes = api.get("/api/admin/ai/route").json()
    assert {r["tier"]: r["practice"] for r in routes} == {"fast": True, "smart": True}

    r = api.post(
        "/api/admin/ai/providers",
        headers=h(staff),
        json={"kind": "anthropic", "name": "Anthropic", "api_key": KEY},
    )
    assert r.status_code == 201, r.text
    prov = r.json()
    assert prov["key_set"] and prov["key_last4"] == "1234" and "api_key" not in prov
    assert KEY not in json.dumps(api.get("/api/admin/ai/providers").json())

    r = api.put(
        "/api/admin/ai/policies/smart",
        headers=h(staff),
        json={
            "provider_id": prov["id"],
            "model": "claude-sonnet-x",
            "input_price_per_mtok_usd": "3",
            "output_price_per_mtok_usd": "15",
            "max_output_tokens": 4000,
        },
    )
    assert r.status_code == 200, r.text
    routes = {x["tier"]: x for x in api.get("/api/admin/ai/route").json()}
    assert routes["smart"]["provider_kind"] == "anthropic" and routes["fast"]["practice"]

    mock_network(monkeypatch, lambda req, n: anthropic_ok("OK", inp=12, out=1))
    r = api.post("/api/admin/ai/test", headers=h(staff), json={"tier": "smart"})
    assert r.status_code == 200, r.text
    assert r.json()["reply_preview"] == "OK"

    spend = api.get("/api/admin/ai/spend").json()
    assert any(row["organization_id"] is None and row["calls"] == 1 for row in spend)

    actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.action.like("ai.%"))))
    assert {"ai.provider.created", "ai.policy.set"} <= actions


def test_provider_address_rules(api, staff):
    bad = [
        {"kind": "anthropic", "name": "x", "api_key": KEY, "base_url": "https://evil.example"},
        {"kind": "openai", "name": "x"},
        {"kind": "ollama", "name": "x"},
        {"kind": "ollama", "name": "x", "base_url": "ftp://gpu"},
        {"kind": "ollama", "name": "x", "base_url": "http://user:pw@gpu:11434"},
    ]
    for body in bad:
        assert api.post("/api/admin/ai/providers", headers=h(staff), json=body).status_code == 422
    ok = api.post(
        "/api/admin/ai/providers",
        headers=h(staff),
        json={"kind": "ollama", "name": "GPU", "base_url": "http://gpu:11434/"},
    )
    assert ok.status_code == 201 and ok.json()["base_url"] == "http://gpu:11434"


def test_support_admin_can_look_but_not_change(api, db, staff):
    register(api, "helper@workfluxhq.ng", "Helper Org", kind="business")
    make_admin(db, "helper@workfluxhq.ng", role="support")
    helper = login(api, "helper@workfluxhq.ng")
    assert api.get("/api/admin/ai/providers").status_code == 200
    r = api.post(
        "/api/admin/ai/providers",
        headers=h(helper),
        json={"kind": "anthropic", "name": "x", "api_key": KEY},
    )
    assert r.status_code == 403


def test_superadmin_sets_a_customer_budget(api, db, org, staff):
    r = api.put(
        f"/api/admin/organizations/{org['id']}/ai-budget",
        headers=h(staff),
        json={"monthly_budget_usd": "25.50"},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "organization_id": str(org["id"]),
        "monthly_budget_usd": "25.50",
        "uses_platform_default": False,
    }
    back = api.put(
        f"/api/admin/organizations/{org['id']}/ai-budget",
        headers=h(staff),
        json={"monthly_budget_usd": None},
    )
    assert back.json()["uses_platform_default"] is True
    assert (
        Decimal(back.json()["monthly_budget_usd"]) == get_settings().ai_default_monthly_budget_usd
    )
