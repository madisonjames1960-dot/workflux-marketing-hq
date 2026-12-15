"""Email & SMS, stage 3: SMS sending accounts (Twilio, or any HTTP SMS API) and SMS length."""

import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.modules.messaging import senders
from app.modules.messaging.sms import segments
from tests.test_ai_tasks import h, register
from tests.test_content import add_member
from tests.test_sending_accounts import world  # noqa: F401  (fixture)

SID = "AC" + "a" * 32
TOKEN = "b" * 32


@pytest.fixture
def net(world, monkeypatch):  # noqa: F811
    world["dns"]["sms.provider.ng"] = "93.184.216.34"
    world["twilio_status"] = "active"
    world["twilio_error"] = None
    world["sms_status"] = 200

    def handler(request: httpx.Request) -> httpx.Response:
        world["http"].append(request)
        if request.url.host == "api.twilio.com":
            auth = request.headers.get("authorization", "")
            import base64

            if auth != "Basic " + base64.b64encode(f"{SID}:{TOKEN}".encode()).decode():
                return httpx.Response(401, json={"code": 20003, "message": "Authenticate"})
            if request.method == "GET":
                return httpx.Response(200, json={"sid": SID, "status": world["twilio_status"]})
            if world["twilio_error"]:
                return httpx.Response(400, json={"code": world["twilio_error"], "message": "x"})
            return httpx.Response(201, json={"sid": "SM123"})
        return httpx.Response(world["sms_status"], json={"message_id": "ng-77"})

    monkeypatch.setattr(senders, "_transport", httpx.MockTransport(handler))
    return world


TWILIO = {"provider": "twilio", "account_sid": SID, "sender": "MamaPut", "secret": TOKEN}
HTTP = {
    "provider": "http_sms",
    "url": "https://sms.provider.ng/api/sms/send",
    "sender": "MamaPut",
    "key_in": "body",
    "key_field": "api_key",
    "to_field": "to",
    "message_field": "sms",
    "phone_style": "digits",
    "extra_fields": {"type": "plain", "channel": "generic"},
    "secret": "ng-key-1",
}


def save(api, s, body, role="primary"):
    return api.put(f"/api/messaging/sending-accounts/sms/{role}", headers=h(s), json=body)


def send_test(api, s, to="0803 123 4567", role="primary"):
    return api.post(
        f"/api/messaging/sending-accounts/sms/{role}/test-send", headers=h(s), json={"to": to}
    )


# --- SMS length --------------------------------------------------------------------------------


def test_plain_text_fits_160_per_sms():
    assert segments("").segments == 0
    one = segments("Hello from Mama Put! Order now.")
    assert one.encoding == "GSM-7" and one.segments == 1
    assert segments("a" * 160).segments == 1
    assert segments("a" * 161).segments == 2  # long messages are split into 153-character parts
    assert segments("a" * 306).segments == 2 and segments("a" * 307).segments == 3


def test_some_symbols_count_double_or_switch_to_unicode():
    euro = segments("€" * 80)
    assert euro.encoding == "GSM-7" and euro.characters == 160 and euro.segments == 1
    naira = segments("Rice now ₦2,500")
    assert naira.encoding == "Unicode" and "₦" in naira.unicode_characters
    assert segments("x" * 70 + "₦").segments == 2  # Unicode: 70 per SMS, then 67
    assert segments("🙂").characters == 2  # an emoji counts as two


def test_segment_counter_endpoint(api):
    s = register(api, "a@mamaput.ng")
    r = api.post("/api/messaging/sms/segments", headers=h(s), json={"text": "Hi 🙂"}).json()
    assert r["encoding"] == "Unicode" and r["segments"] == 1


# --- Twilio ------------------------------------------------------------------------------------


def test_twilio_account_is_saved_and_tested(api, net):
    s = register(api, "a@mamaput.ng")
    r = save(api, s, TWILIO)
    assert r.status_code == 200, r.text
    assert r.json()["secret_set"] and TOKEN not in r.text
    assert TOKEN not in api.get("/api/messaging/sending-accounts").text
    t = api.post("/api/messaging/sending-accounts/sms/primary/test", headers=h(s)).json()
    assert t["ok"] is True and t["account"]["status"] == "ok"
    assert net["http"][-1].method == "GET"  # testing sends nothing

    net["twilio_status"] = "suspended"
    t = api.post("/api/messaging/sending-accounts/sms/primary/test", headers=h(s)).json()
    assert t["ok"] is False and "suspended" in t["message"]


def test_wrong_twilio_token_is_explained(api, net):
    s = register(api, "a@mamaput.ng")
    save(api, s, TWILIO | {"secret": "c" * 32})
    t = api.post("/api/messaging/sending-accounts/sms/primary/test", headers=h(s)).json()
    assert t["ok"] is False and "Auth Token" in t["message"]


@pytest.mark.parametrize(
    "change, word",
    [
        ({"account_sid": "XX123"}, "Account SID"),
        ({"sender": ""}, "Sender"),
        ({"sender": "Mama Put Kitchen"}, "Sender"),  # longer than 11
        ({"sender": "12345"}, "Sender"),  # a sender name needs a letter
        ({"secret": None}, "Auth Token"),
    ],
)
def test_bad_twilio_settings(api, net, change, word):
    s = register(api, "a@mamaput.ng")
    body = {k: v for k, v in (TWILIO | change).items() if v is not None}
    r = save(api, s, body)
    assert r.status_code == 422 and word in r.json()["detail"]


def test_twilio_test_sms(api, net):
    s = register(api, "a@mamaput.ng", org="Mama Put Kitchen")
    save(api, s, TWILIO | {"sender": "0809 000 1111"})
    assert (
        api.get("/api/messaging/sending-accounts").json()["sms"]["primary"]["config"]["sender"]
        == "+2348090001111"
    )
    r = send_test(api, s).json()
    assert r["ok"] is True and "+2348031234567" in r["message"]
    sent = parse_qs(net["http"][-1].content.decode())
    assert sent["To"] == ["+2348031234567"] and sent["From"] == ["+2348090001111"]
    assert "Mama Put Kitchen" in sent["Body"][0]

    save(api, s, {k: v for k, v in TWILIO.items() if k != "secret"} | {"sender": "MG" + "c" * 32})
    send_test(api, s)
    sent = parse_qs(net["http"][-1].content.decode())
    assert sent["MessagingServiceSid"] == ["MG" + "c" * 32] and "From" not in sent


def test_twilio_errors_in_plain_words(api, net):
    s = register(api, "a@mamaput.ng")
    save(api, s, TWILIO)
    net["twilio_error"] = 21408
    r = send_test(api, s).json()
    assert r["ok"] is False and "Geo Permissions" in r["message"]


def test_us_number_warning(api, net):
    s = register(api, "a@mamaput.ng")
    r = save(api, s, TWILIO | {"sender": "+14155550100"})
    assert any("US (+1)" in w for w in r.json()["warnings"])


# --- Any HTTP SMS API --------------------------------------------------------------------------


def test_http_sms_with_key_in_body_and_fixed_fields(api, net):
    s = register(api, "a@mamaput.ng")
    assert save(api, s, HTTP).status_code == 200
    t = api.post("/api/messaging/sending-accounts/sms/primary/test", headers=h(s)).json()
    assert t["ok"] is None and "Send a test SMS" in t["message"]
    r = send_test(api, s).json()
    assert r["ok"] is True
    req = net["http"][-1]
    body = json.loads(req.content)
    assert body == {
        "type": "plain",
        "channel": "generic",
        "to": "2348031234567",
        "sms": body["sms"],
        "from": "MamaPut",
        "api_key": "ng-key-1",
    }
    assert "authorization" not in req.headers


def test_http_sms_form_with_key_in_header(api, net):
    s = register(api, "a@mamaput.ng")
    save(
        api,
        s,
        HTTP
        | {
            "body_format": "form",
            "key_in": "header",
            "auth_header": "X-Token",
            "phone_style": "plus",
        },
    )
    send_test(api, s)
    req = net["http"][-1]
    assert req.headers["x-token"] == "ng-key-1"
    form = parse_qs(req.content.decode())
    assert form["to"] == ["+2348031234567"] and "api_key" not in form

    net["sms_status"] = 401
    r = send_test(api, s).json()
    assert r["ok"] is False and "refused the key" in r["message"]


@pytest.mark.parametrize(
    "change",
    [
        {"url": "http://sms.provider.ng/send"},
        {"url": "https://localhost/send"},
        {"extra_fields": {"sms": "clash"}},
        {"extra_fields": {"bad name": "x"}},
        {"extra_fields": {str(i): "x" for i in range(11)}},
        {"message_field": "the message"},
        {"auth_header": "Bad Header"},
    ],
)
def test_bad_http_sms_settings(api, net, change):
    s = register(api, "a@mamaput.ng")
    assert save(api, s, HTTP | change).status_code == 422


# --- Test SMS safety ---------------------------------------------------------------------------


def test_test_sms_needs_a_real_number_and_is_limited(api, net):
    s = register(api, "a@mamaput.ng")
    save(api, s, TWILIO)
    assert send_test(api, s, to="12").status_code == 422
    assert send_test(api, s, to="not a number").status_code == 422
    for _ in range(5):
        assert send_test(api, s).status_code == 200
    assert send_test(api, s).status_code == 429


def test_test_sms_text_cannot_be_changed(api, net):
    s = register(api, "a@mamaput.ng")
    save(api, s, TWILIO)
    r = api.post(
        "/api/messaging/sending-accounts/sms/primary/test-send",
        headers=h(s),
        json={"to": "08031234567", "text": "Win a prize! Click here"},
    )
    assert r.status_code == 422


def test_sms_backup_and_permissions(api, db, net):
    owner = register(api, "boss@mamaput.ng")
    assert save(api, owner, HTTP, role="backup").status_code == 409
    save(api, owner, TWILIO)
    assert save(api, owner, HTTP, role="backup").status_code == 200
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    assert save(api, staff, TWILIO).status_code == 403
    assert send_test(api, staff).status_code == 403
    listed = api.get("/api/messaging/sending-accounts").json()["sms"]
    assert listed["primary"]["provider"] == "twilio" and listed["backup"]["provider"] == "http_sms"
    assert "ng-key-1" not in json.dumps(listed) and TOKEN not in json.dumps(listed)
