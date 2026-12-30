"""ChatFlow: API va ssenariy dvigatelini Meta'ga ulanmasdan tekshirish (Instagram chaqiruvlari soxta).

PostgreSQL'da ishga tushirish:  TEST_DATABASE_URL=postgresql+psycopg://... pytest
"""

import hashlib
import hmac
import json
import os
import tempfile
from datetime import timedelta

_db = os.path.join(tempfile.mkdtemp(), "test.db")
_TEST_DB = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_db}"
os.environ.update({"DATABASE_URL": _TEST_DB, "IG_APP_ID": "123", "IG_APP_SECRET": "test-secret",
                   "WEBHOOK_VERIFY_TOKEN": "verify-me", "SECRET_KEY": "test"})

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import instagram as ig  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.engine import run_due_jobs  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Contact, IGAccount, ScheduledJob, utcnow  # noqa: E402
from app.security import encrypt  # noqa: E402

IG_ID = "17841400000000001"
LONG_MID = ("aWdfZAG1faXRlbToxOklHTWVzc2FnZAUlEOjE3ODQxNDAwMDAwMDAwMDE6MzQwMjgyMzY2ODQxNzEwMzAwOTQ5MTI4"
            "MTk2MzA0NDQxMjQ4NDU0OjMxOTkwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAw")
H = {"X-ChatFlow": "1"}
calls: list[tuple] = []
profile = {"follows": False}
history: dict[str, list] = {}  # soxta Instagram suhbat tarixi
S: dict = {}


@pytest.fixture(scope="module")
def client():
    fakes = {
        "reply_to_comment": lambda t, cid, text: calls.append(("comment", cid, text)) or {"id": "r1"},
        "private_reply": lambda t, cid, msg: calls.append(("private", cid, msg)) or {"message_id": "m1"},
        "send_dm": lambda t, rid, msg: calls.append(("dm", rid, msg)) or {"message_id": "m2"},
        "list_media": lambda t, limit=30: [{"id": "M1", "caption": "Yangi kolleksiya"}],
        "get_user_profile": lambda t, igsid: {"username": "mijoz", "is_user_follow_business": profile["follows"]},
        "subscribe_webhooks": lambda t: None,
        "get_me": lambda t: {"username": "shop", "name": "Shop", "profile_picture_url": "", "followers_count": 382},
        "conversation_history": lambda t, igsid, limit=40: list(history.get(igsid, [])),
    }
    originals = {k: getattr(ig, k) for k in fakes}
    for k, v in fakes.items():
        setattr(ig, k, v)
    with TestClient(app) as c:
        yield c
    for k, v in originals.items():
        setattr(ig, k, v)


def hook(client, payload):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    r = client.post("/webhook", content=body, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
    assert r.text == "EVENT_RECEIVED"


def comment(cid, text, from_id="999", media_id="M1"):
    return {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "changes": [{"field": "comments", "value": {
        "id": cid, "text": text, "from": {"id": from_id, "username": "mijoz"}, "media": {"id": media_id}}}]}]}


def messaging(event, sender="999"):
    return {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [
        {"sender": {"id": sender}, "recipient": {"id": IG_ID}, "timestamp": 1, **event}]}]}


def text_msg(mid, text, **extra):
    return messaging({"message": {"mid": mid, "text": text, **extra}})


def postback(mid, payload):
    return messaging({"postback": {"mid": mid, "title": "btn", "payload": payload}})


def buttons(msg):
    return msg["attachment"]["payload"]["buttons"]


def text_of(msg):
    return msg.get("text") or msg["attachment"]["payload"]["text"]


def node(graph, ntype, nth=0):
    return [n for n in graph["nodes"] if n["type"] == ntype][nth]


# ------------------------------------------------------------------ auth va sahifalar

def test_auth_and_pages(client):
    assert client.get("/privacy?lang=tj").status_code == 200
    assert "Политика" in client.get("/privacy?lang=ru").text
    assert client.get("/api/me").status_code == 401
    # CSRF: maxsus sarlavhasiz o'zgartiruvchi so'rov rad etiladi
    assert client.post("/api/auth/register", json={"email": "a@b.tj", "password": "12345678"}).status_code == 403
    r = client.post("/api/auth/register", json={"email": "a@b.tj", "password": "12345678", "name": "Ali",
                                                 "lang": "uz"}, headers=H)
    assert r.status_code == 200 and r.json()["user"]["lang"] == "uz"
    assert client.post("/api/auth/register", json={"email": "a@b.tj", "password": "12345678"},
                       headers=H).json()["error"] == "email_taken"
    assert client.get("/api/me").json()["user"]["name"] == "Ali"

    with SessionLocal() as db:
        acc = IGAccount(user_id=r.json()["user"]["id"], ig_user_id=IG_ID, username="dokon",
                        access_token_enc=encrypt("tok"))
        db.add(acc)
        db.commit()
        S["acc"] = acc.id
    assert client.get("/api/me").json()["accounts"][0]["username"] == "dokon"
    assert client.get(f"/api/accounts/{S['acc']}/media").json()["items"][0]["id"] == "M1"


def test_templates_list(client):
    items = client.get("/api/templates").json()["items"]
    assert [t["key"] for t in items] == ["price", "gift", "lead", "story", "tg_welcome", "tg_sub"]
    assert items[0]["name"] == "Narx so'raganlar"  # foydalanuvchi tili: uz


# ------------------------------------------------------------------ ssenariylar

def create(client, template=None, name=None):
    r = client.post("/api/flows", json={"account_id": S["acc"], "template": template, "name": name}, headers=H)
    assert r.status_code == 200, r.text
    return client.get(f"/api/flows/{r.json()['id']}").json()


def activate(client, flow, graph=None):
    r = client.put(f"/api/flows/{flow['id']}", json={"graph": graph or flow["graph"], "active": True}, headers=H)
    assert r.json()["active"] is True, r.json()["errors"]


def test_validation_blocks_activation(client):
    flow = create(client)  # bo'sh: faqat trigger, kalit so'zsiz
    r = client.put(f"/api/flows/{flow['id']}", json={"graph": flow["graph"], "active": True}, headers=H).json()
    assert r["active"] is False and r["errors"][0]["code"] == "trigger_keywords"
    client.delete(f"/api/flows/{flow['id']}", headers=H)


def test_price_template(client):
    flow = create(client, "price")
    activate(client, flow)
    calls.clear()
    hook(client, comment("c1", "NARXI qancha?"))
    assert calls[0][0] == "comment" and calls[0][2] in ("Direct'ga yozdik 📩", "Ma'lumot Direct'da ✅")
    kind, cid, msg = calls[1]
    assert (kind, cid) == ("private", "c1")
    assert text_of(msg) == "Salom, @mijoz! 👋 Narxlar va katalog quyida:"
    assert [b["type"] for b in buttons(msg)] == ["web_url", "web_url"]

    calls.clear()
    hook(client, comment("c1", "narx"))          # takroriy
    hook(client, comment("c2", "zo'r"))          # mos emas
    hook(client, comment("c3", "narx", IG_ID))   # o'zimiz
    assert calls == []
    stats = client.get(f"/api/flows/{flow['id']}/stats").json()
    assert stats["runs"] == 1 and stats["nodes"][node(flow["graph"], "message")["id"]]["sent"] == 1
    client.put(f"/api/flows/{flow['id']}", json={"active": False}, headers=H)


def test_gift_follow_gate(client):
    flow = create(client, "gift")
    activate(client, flow)
    g = flow["graph"]
    first = node(g, "message", 0)
    get_btn = first["data"]["buttons"][0]["id"]

    calls.clear()
    hook(client, comment("c10", "SOVG’A kerak"))
    _, _, msg = calls[-1]
    payload = buttons(msg)[0]["payload"]
    assert payload == f"F:{flow['id']}:{first['id']}:{get_btn}"

    # obuna emas -> "obuna bo'ling" + "Obuna bo'ldim" tugmasi
    calls.clear()
    profile["follows"] = False
    hook(client, postback(LONG_MID + "1", payload))
    (kind, rid, msg), = calls
    assert (kind, rid) == ("dm", "999") and "obuna" in text_of(msg).lower()
    again = buttons(msg)[0]["payload"]

    # obuna bo'ldi -> sovg'a havolasi
    calls.clear()
    profile["follows"] = True
    hook(client, postback(LONG_MID + "2", again))
    (_, _, msg), = calls
    assert buttons(msg)[0]["url"] == "https://example.com/gift.pdf"

    calls.clear()
    hook(client, postback(LONG_MID + "2", again))     # takroriy
    hook(client, postback(LONG_MID + "3", "F:99999:x:y"))  # begona
    assert calls == []
    cond = node(g, "condition")["id"]
    st = client.get(f"/api/flows/{flow['id']}/stats").json()["nodes"]
    assert st[cond] == {"no": 1, "yes": 1} and st[first["id"]][f"clicked:{get_btn}"] == 1
    client.put(f"/api/flows/{flow['id']}", json={"active": False}, headers=H)


def test_lead_question_flow(client):
    flow = create(client, "lead")
    activate(client, flow)
    calls.clear()
    hook(client, text_msg(LONG_MID + "a", "Buyurtma bermoqchiman", ))
    assert "telefon" in text_of(calls[-1][2]).lower()

    calls.clear()
    hook(client, text_msg(LONG_MID + "b", "bilmadim"))          # noto'g'ri -> xato matni
    assert "to'g'ri raqam" in text_of(calls[-1][2])
    calls.clear()
    hook(client, text_msg(LONG_MID + "c", "+992 90 123 45 67"))  # to'g'ri -> teg + rahmat
    assert "Rahmat" in text_of(calls[-1][2])

    contacts = client.get(f"/api/contacts?account_id={S['acc']}").json()
    c = contacts["items"][0]
    assert c["fields"]["phone"] == "+992 90 123 45 67" and "lead" in c["tags"] and contacts["tags"] == ["lead"]
    assert client.get(f"/api/contacts?account_id={S['acc']}&tag=lead").json()["total"] == 1
    csv_text = client.get(f"/api/contacts/export.csv?account_id={S['acc']}").text
    assert "phone" in csv_text and "+992 90 123 45 67" in csv_text
    client.put(f"/api/flows/{flow['id']}", json={"active": False}, headers=H)


def test_story_reply_and_delay(client):
    flow = create(client, "story")
    g = flow["graph"]
    trig, msg = node(g, "trigger"), node(g, "message")
    # trigger -> kutish(5 daqiqa) -> xabar
    delay = {"id": "d1", "type": "delay", "position": {"x": 200, "y": 0}, "data": {"amount": 5, "unit": "minutes"}}
    g["nodes"].append(delay)
    g["edges"] = [{"id": "e1", "source": trig["id"], "sourceHandle": "out", "target": "d1"},
                  {"id": "e2", "source": "d1", "sourceHandle": "out", "target": msg["id"]}]
    activate(client, flow, g)

    calls.clear()
    hook(client, text_msg(LONG_MID + "s", "🔥", reply_to={"story": {"id": "st1", "url": "https://x"}}))
    assert calls == []  # hali kutilmoqda
    with SessionLocal() as db:
        job = db.query(ScheduledJob).one()
        job.run_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert run_due_jobs() == 1
    assert "Javobingiz uchun rahmat" in text_of(calls[-1][2])


def test_24h_window(client):
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(igsid="999").one()
        c.last_inbound_at = utcnow() - timedelta(hours=25)
        db.commit()
        assert not c.can_message()


def test_activity_and_misc(client):
    items = client.get(f"/api/activity?account_id={S['acc']}").json()["items"]
    kinds = {i["kind"] for i in items}
    assert {"private_reply", "dm_reply", "comment_reply", "click", "answer"} <= kinds
    st = client.get(f"/api/stats?account_id={S['acc']}").json()
    assert st["contacts"] == 1 and st["flows_total"] == 4
    flows = client.get(f"/api/flows?account_id={S['acc']}").json()["items"]
    dup = client.post(f"/api/flows/{flows[0]['id']}/duplicate", headers=H).json()
    assert dup["active"] is False and dup["name"].endswith("(2)")
    assert client.get("/api/flows/999999").status_code == 404
    # SPA: noma'lum yo'l index.html ga (build bo'lmasa 503)
    assert client.get("/app/flows").status_code in (200, 503)


def test_button_must_be_connected(client):
    """Foydalanuvchi holati: tugma ulanmagan, 'Далее' esa shartga ulangan."""
    flow = create(client, "gift")
    g = flow["graph"]
    first = node(g, "message", 0)
    cond = node(g, "condition")
    btn = f"btn:{first['data']['buttons'][0]['id']}"
    g["edges"] = [e for e in g["edges"] if e["sourceHandle"] != btn]
    g["edges"].append({"id": "x1", "source": first["id"], "sourceHandle": "out", "target": cond["id"]})
    r = client.put(f"/api/flows/{flow['id']}", json={"graph": g, "active": True}, headers=H).json()
    assert r["active"] is False
    assert {"node": first["id"], "code": "button_unconnected"} in r["errors"]
    client.delete(f"/api/flows/{flow['id']}", headers=H)


# ------------------------------------------------------------------ tariflar va admin

def test_trial_and_plan_expiry(client):
    me = client.get("/api/me").json()["user"]
    assert me["plan"]["plan"] == "trial" and me["plan"]["active"] and me["plan"]["days_left"] == 14
    plans = client.get("/api/plans").json()
    assert [p["price"] for p in plans["plans"]] == [0, 199, 299, 499] and plans["currency"] == "TJS"

    # muddat tugasa — webhook e'tiborsiz qoldiriladi
    flow = create(client, "price")
    activate(client, flow)
    from app.models import User
    with SessionLocal() as db:
        u = db.get(User, me["id"])
        u.plan_expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    calls.clear()
    hook(client, comment("c900", "narx"))
    assert calls == []
    assert client.get("/api/me").json()["user"]["plan"]["active"] is False
    S["flow_price"] = flow["id"]


def test_admin_panel(client):
    from app.models import User
    assert client.get("/api/admin/overview").status_code == 403  # oddiy foydalanuvchi
    me = client.get("/api/me").json()["user"]
    # ikkinchi foydalanuvchi (mijoz) va admin
    client.post("/api/auth/logout", headers=H)
    client.post("/api/auth/register", json={"email": "boss@chatflow.tj", "password": "12345678"}, headers=H)
    with SessionLocal() as db:
        db.query(User).filter_by(email="boss@chatflow.tj").one().is_admin = True
        db.commit()

    ov = client.get("/api/admin/overview").json()
    assert ov["users_total"] == 2 and ov["status"]["expired"] == 1 and len(ov["series"]["signups"]) == 30

    users = client.get("/api/admin/users?status=expired").json()["items"]
    assert [u["email"] for u in users] == ["a@b.tj"] and users[0]["accounts"] == ["dokon"]

    d = client.post(f"/api/admin/users/{me['id']}/grant", json={"plan": "pro", "days": 30, "amount": 199,
                                                                   "note": "chek #1"}, headers=H).json()
    assert d["status"] == "pro" and d["plan"]["days_left"] == 30 and d["grants"][0]["amount"] == 199
    d = client.post(f"/api/admin/users/{me['id']}/grant", json={"plan": "pro", "days": 30, "amount": 199},
                    headers=H).json()
    assert d["plan"]["days_left"] == 60  # uzaytirildi
    ov = client.get("/api/admin/overview").json()
    assert ov["mrr"] == 199 and ov["revenue_month"] == 398 and ov["series"]["revenue"][-1]["value"] == 398

    # Pro bilan avtomatika yana ishlaydi
    calls.clear()
    hook(client, comment("c901", "narx"))
    assert any(c[0] == "private" for c in calls)

    # Telegram sozlamasi
    r = client.put("/api/admin/settings", json={"telegram_username": "https://t.me/chatflow_admin"}, headers=H)
    assert r.json()["telegram_username"] == "chatflow_admin"
    assert client.put("/api/admin/settings", json={"telegram_username": "bad name!"}, headers=H).status_code == 400

    # bloklash
    client.post(f"/api/admin/users/{me['id']}/block", json={"blocked": True}, headers=H)
    client.post("/api/auth/logout", headers=H)
    assert client.post("/api/auth/login", json={"email": "a@b.tj", "password": "12345678"},
                       headers=H).json()["error"] == "blocked"
    client.post("/api/auth/login", json={"email": "boss@chatflow.tj", "password": "12345678"}, headers=H)
    client.post(f"/api/admin/users/{me['id']}/block", json={"blocked": False}, headers=H)
    r = client.post("/api/auth/login", json={"email": "a@b.tj", "password": "12345678"}, headers=H).json()
    assert r["user"]["plan"]["plan"] == "pro" and client.get("/api/plans").json()["telegram"] == "chatflow_admin"


def test_series_and_account_limit(client):
    s = client.get(f"/api/stats/series?account_id={S['acc']}&days=30").json()
    assert len(s["sent"]) == 30 and s["sent"][-1]["value"] > 0 and s["top_flows"]
    from app.main import accounts_limit
    from app.models import User
    with SessionLocal() as db:
        assert accounts_limit(db.query(User).filter_by(email="a@b.tj").one()) == 1


# ------------------------------------------------------------------ jonli chat, AI, Telegram, rassilka, email

def _login(client, email, pw="12345678"):
    client.post("/api/auth/logout", headers=H)
    r = client.post("/api/auth/login", json={"email": email, "password": pw}, headers=H)
    assert r.status_code == 200, r.text


def test_inbox_and_agent_reply(client):
    _login(client, "a@b.tj")
    calls.clear()
    hook(client, text_msg(LONG_MID + "inbox1", "Salom, savolim bor"))
    hook(client, text_msg(LONG_MID + "inbox1", "Salom, savolim bor"))  # takroriy — bir marta yoziladi
    inbox = client.get(f"/api/inbox?account_id={S['acc']}").json()
    conv = inbox["items"][0]
    assert conv["preview"] == "Salom, savolim bor" and conv["unread"] >= 1 and conv["can_message"]
    thread = client.get(f"/api/inbox/{conv['id']}").json()
    texts = [m["text"] for m in thread["messages"]]
    assert texts.count("Salom, savolim bor") == 1
    assert any(m["source"] == "flow" and m["direction"] == "out" for m in thread["messages"])
    assert client.get(f"/api/inbox?account_id={S['acc']}").json()["items"][0]["unread"] == 0

    calls.clear()
    r = client.post(f"/api/inbox/{conv['id']}/send", json={"text": "Operator javobi"}, headers=H).json()
    assert calls == [("dm", "999", {"text": "Operator javobi"})]
    assert r["contact"]["bot_paused"] and r["messages"][-1]["source"] == "agent" and r["messages"][-1]["author"]["name"]
    assert r["contact"]["window_left_h"] is not None

    # bot pauzada — ssenariy ishlamaydi, lekin xabar tarixga yoziladi
    calls.clear()
    hook(client, text_msg(LONG_MID + "inbox2", "buyurtma"))
    assert calls == []
    assert client.get(f"/api/inbox/{conv['id']}").json()["messages"][-1]["text"] == "buyurtma"
    client.post(f"/api/inbox/{conv['id']}/pause", json={"minutes": 0}, headers=H)
    S["contact"] = conv["id"]


def test_ai_assistant(client, monkeypatch):
    from app import services
    acc = S["acc"]
    r = client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True, "ai_prompt": "Dokon: kiyimlar",
                                                               "ai_name": "Madina"}, headers=H).json()
    assert r["ai_enabled"] and r["ai_available"] is False and r["ai_name"] == "Madina" and r["ai_crm"] and r["ai_handoff"]
    assert client.post(f"/api/accounts/{acc}/ai/test", json={"message": "hi"}, headers=H).json()["error"] == "ai_unavailable"

    seen = {}
    monkeypatch.setattr(services, "ai_available", lambda db: True)

    def fake(db, system, history):
        seen["system"], seen["history"] = system, history
        return json.dumps({"reply": "Ish vaqti 9:00–18:00"}), None
    monkeypatch.setattr(services, "ai_chat_json", fake)
    calls.clear()
    hook(client, text_msg(LONG_MID + "ai1", "Soat nechagacha ishlaysiz?"))  # hech bir ssenariy mos emas
    assert calls == [("dm", "999", {"text": "Ish vaqti 9:00–18:00"})]
    assert "Dokon: kiyimlar" in seen["system"] and "You are Madina" in seen["system"]
    assert seen["history"][-1] == {"role": "user", "content": "Soat nechagacha ishlaysiz?"}
    assert "CRM stages" in seen["system"] and "name, phone number and email" in seen["system"]

    # o'chirilgan imkoniyatlar AI ko'rsatmasiga kirmaydi
    r = client.put(f"/api/accounts/{acc}/integrations", json={"ai_crm": False, "ai_collect_leads": False,
                                                               "ai_handoff": False, "ai_followup_hours": 4}, headers=H).json()
    assert r["ai_followup_hours"] == 4 and not r["ai_crm"]
    hook(client, text_msg(LONG_MID + "ai1b", "Yana bir savol"))
    assert "CRM stages" not in seen["system"] and "name, phone number and email" not in seen["system"]
    assert 'Set "handoff": true' not in seen["system"]
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_crm": True, "ai_collect_leads": True, "ai_handoff": True,
                                                          "ai_followup_hours": 0}, headers=H)

    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h: (None, "error"))  # rad etildi / xato
    calls.clear()
    hook(client, text_msg(LONG_MID + "ai2", "???"))
    assert calls == []
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)


def test_telegram_notify_and_webhook(client, monkeypatch):
    from app import services
    sent = []
    monkeypatch.setattr(services, "telegram_connect", lambda token, *a: ("777", "Mening chatim"))
    monkeypatch.setattr(services, "_tg", lambda token, method, **p: sent.append((method, p)) or {})
    assert client.post(f"/api/accounts/{S['acc']}/telegram", json={"bot_token": "bad"}, headers=H).json()["error"] == "tg_invalid"
    r = client.post(f"/api/accounts/{S['acc']}/telegram", json={"bot_token": "123:ABC"}, headers=H).json()
    assert r["telegram"]["connected"] and r["telegram"]["chat"] == "Mening chatim" and sent[-1][0] == "sendMessage"

    # lid saqlanganda Telegram'ga kartochka
    flow = create(client, "lead")
    activate(client, flow)
    sent.clear()
    hook(client, text_msg(LONG_MID + "tg1", "buyurtma"))
    hook(client, text_msg(LONG_MID + "tg2", "+992 90 000 00 00"))
    assert sent and "+992 90 000 00 00" in sent[-1][1]["text"] and sent[-1][1]["chat_id"] == "777"
    client.put(f"/api/flows/{flow['id']}", json={"active": False}, headers=H)

    # webhook: ichki tarmoq bloklanadi
    assert services.safe_url("http://127.0.0.1:8000/x") is False
    assert services.safe_url("http://169.254.169.254/latest") is False
    assert services.safe_url("ftp://example.com") is False
    assert services.post_webhook("http://localhost/x", {}) == "blocked_url"


def test_broadcast(client):
    from app.engine import run_broadcast
    import app.main as main_mod
    started = []

    class FakeThread:
        def __init__(self, target, args, daemon):
            self.args = args

        def start(self):
            started.append(self.args)
    orig = main_mod.threading.Thread
    main_mod.threading.Thread = FakeThread
    try:
        aud = client.get(f"/api/broadcasts/audience?account_id={S['acc']}").json()
        assert aud["eligible"] >= 1
        r = client.post("/api/broadcasts", json={"account_id": S["acc"], "text": "Aksiya!", "tag": "no-such-tag"}, headers=H)
        assert r.json()["error"] == "no_audience"
        b = client.post("/api/broadcasts", json={"account_id": S["acc"], "text": "Aksiya {username}!",
                                                 "buttons": [{"title": "Shop", "url": "https://shop.tj"}]}, headers=H).json()
        assert b["status"] == "running" and b["total"] == aud["eligible"] and started
    finally:
        main_mod.threading.Thread = orig
    calls.clear()
    run_broadcast(b["id"])
    assert calls and calls[0][2]["attachment"]["payload"]["text"] == "Aksiya @mijoz!"
    items = client.get(f"/api/broadcasts?account_id={S['acc']}").json()["items"]
    assert items[0]["status"] == "done" and items[0]["sent"] == aud["eligible"]
    assert "replies" in items[0] and "stats" in client.get(f"/api/broadcasts?account_id={S['acc']}").json()
    aud2 = client.get(f"/api/broadcasts/audience?account_id={S['acc']}").json()
    assert aud2["window"] >= aud2["eligible"] and isinstance(aud2["tags"], list) and aud2["stages"]
    none = client.get(f"/api/broadcasts/audience?account_id={S['acc']}&stage=no-such-stage").json()
    assert none["eligible"] == 0


def test_password_reset_and_verify(client, monkeypatch):
    from app import services
    mails = []
    monkeypatch.setattr(services, "send_email", lambda cfg, to, subj, text, html=None: mails.append((to, text)))
    assert client.post("/api/auth/forgot", json={"email": "a@b.tj"}, headers=H).json() == {"sent": False}

    _login(client, "boss@chatflow.tj")
    r = client.put("/api/admin/platform", json={"smtp_host": "smtp.test", "smtp_from": "ChatFlow <no-reply@test>",
                                               "smtp_password": "secret", "anthropic_api_key": "sk-test"}, headers=H).json()
    assert r["smtp_password_set"] and r["anthropic_api_key_set"] and "secret" not in r.values()
    assert client.get("/api/auth/config").json()["email"] is True

    client.post("/api/auth/logout", headers=H)
    assert client.post("/api/auth/forgot", json={"email": "a@b.tj"}, headers=H).json() == {"sent": True}
    to, text = mails[-1]
    token = text.split("token=")[1].strip()
    assert client.post("/api/auth/reset", json={"token": token, "password": "short"}, headers=H).json()["error"] == "password_short"
    r = client.post("/api/auth/reset", json={"token": token, "password": "newpass123"}, headers=H).json()
    assert r["user"]["email"] == "a@b.tj"
    # havola bir martalik
    assert client.post("/api/auth/reset", json={"token": token, "password": "another123"}, headers=H).json()["error"] == "token_invalid"
    _login(client, "a@b.tj", "newpass123")

    # parolni tiklash emailni ham tasdiqlaydi
    assert client.get("/api/me").json()["user"]["email_verified"]
    assert client.post("/api/auth/verify/send", headers=H).json()["verified"] is True

    # OTP: yangi foydalanuvchiga 6 xonali kod yuboriladi
    import re as _re
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c3:
        c3.post("/api/auth/register", json={"email": "otp@x.tj", "password": "12345678", "lang": "ru"}, headers=H)
        to, text = mails[-1]
        code = _re.search(r"(\d{6})", text).group(1)  # matnda kod alohida qatorda
        assert to == "otp@x.tj" and not c3.get("/api/me").json()["user"]["email_verified"]
        assert c3.get("/api/me").json()["verify_required"] is True  # panelga kirishdan oldin kod so'raladi
        assert c3.post("/api/auth/verify/send", headers=H).json()["wait"] > 0  # darhol qayta yuborilmaydi
        wrong = "000000" if code != "000000" else "111111"
        assert c3.post("/api/auth/verify", json={"code": wrong}, headers=H).json()["error"] == "code_invalid"
        assert c3.post("/api/auth/verify", json={"code": code}, headers=H).json()["user"]["email_verified"] is True
        assert c3.get("/api/me").json()["verify_required"] is False
        # 5 ta noto'g'ri urinishdan keyin kod bloklanadi
        from app import reports
        from app.models import User as _U
        u = _U(id=999, email="z@z.tj")
        c = reports.new_code(u)
        for _ in range(reports.CODE_MAX_TRIES):
            assert reports.check_code(u, wrong if wrong != c else "222222") == "code_invalid"
        assert reports.check_code(u, c) == "code_too_many"
    assert client.get("/health").json() == {"ok": True}


def test_gemini_provider(client, monkeypatch):
    from app import services
    _login(client, "boss@chatflow.tj")
    r = client.put("/api/admin/platform", json={"ai_provider": "gemini", "gemini_api_key": "AIza-test"}, headers=H).json()
    assert r["ai_provider"] == "gemini" and r["gemini_api_key_set"] and r["gemini_model"] == "gemini-flash-lite-latest"
    assert client.put("/api/admin/platform", json={"ai_provider": "gpt"}, headers=H).json()["error"] == "bad_provider"

    seen = {}

    class Resp:
        def __init__(self, status, data):
            self.status_code, self._data, self.text = status, data, str(data)

        def json(self):
            return self._data

    def fake_post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, body=json)
        return Resp(200, {"candidates": [{"content": {"parts": [{"text": "Ha, yetkazish bepul 🚚"}]}, "finishReason": "STOP"}]})
    monkeypatch.setattr(services._http, "post", fake_post)
    r = client.post("/api/admin/platform/test-ai", headers=H).json()
    assert r == {"answer": "Ha, yetkazish bepul 🚚", "provider": "gemini"}
    assert seen["url"].endswith("/models/gemini-flash-lite-latest:generateContent")
    assert seen["headers"] == {"x-goog-api-key": "AIza-test"}
    assert seen["body"]["contents"] == [{"role": "user", "parts": [{"text": "Salom! Yetkazib berish bepulmi?"}]}]
    assert "flower shop" in seen["body"]["system_instruction"]["parts"][0]["text"]

    # tarix: assistent -> model, ketma-ket rollar birlashadi, boshidagi assistent xabari tashlanadi
    with SessionLocal() as db:
        services.ai_generate(db, "x", [{"role": "assistant", "content": "a"}, {"role": "user", "content": "1"},
                                       {"role": "user", "content": "2"}, {"role": "assistant", "content": "b"},
                                       {"role": "user", "content": "3"}])
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model", "user"]
    assert seen["body"]["contents"][0]["parts"][0]["text"] == "1\n2"

    # xato va bloklash
    monkeypatch.setattr(services._http, "post", lambda *a, **k: Resp(400, {"error": {"message": "User location is not supported for the API use."}}))
    r = client.post("/api/admin/platform/test-ai", headers=H)
    assert r.status_code == 400 and "location is not supported" in r.json()["detail"]
    monkeypatch.setattr(services._http, "post", lambda *a, **k: Resp(200, {"candidates": [{"finishReason": "SAFETY"}]}))
    with SessionLocal() as db:
        assert services.ai_reply(db, "x", [{"role": "user", "content": "?"}]) is None

    # 503 "model band": kutib qayta urinadi, so'ng zaxira modelga o'tadi
    monkeypatch.setattr(services.time, "sleep", lambda s: None)
    urls = []
    busy = {"error": {"message": "The model is overloaded. Please try again later."}}
    ok = {"candidates": [{"content": {"parts": [{"text": "Zaxiradan javob"}]}, "finishReason": "STOP"}]}
    monkeypatch.setattr(services._http, "post", lambda url, **k: urls.append(url) or (Resp(200, ok) if "flash-latest" in url else Resp(503, busy)))
    with SessionLocal() as db:
        assert services.ai_reply(db, "x", [{"role": "user", "content": "?"}]) == "Zaxiradan javob"
    assert [u.split("/models/")[1].split(":")[0] for u in urls] == ["gemini-flash-lite-latest"] * 3 + ["gemini-flash-latest"]
    urls.clear()  # kvota (429): asosiy modelda kutmasdan darhol zaxiraga
    monkeypatch.setattr(services._http, "post", lambda url, **k: urls.append(url) or Resp(429, {"error": {"message": "quota"}}))
    with SessionLocal() as db:
        assert services.ai_reply(db, "x", [{"role": "user", "content": "?"}]) is None
    assert len(urls) == 2


def test_claude_models_and_usage(client, monkeypatch):
    from types import SimpleNamespace
    from app import services
    _login(client, "boss@chatflow.tj")
    r = client.put("/api/admin/platform", json={"ai_provider": "claude", "anthropic_api_key": "sk-ant-test"}, headers=H).json()
    assert r["claude_model"] == "claude-haiku-5-5" and r["claude_model_creative"] == "claude-haiku-5-5"
    assert client.put("/api/admin/platform", json={"claude_model_creative": "claude-opus-5-5"}, headers=H).json()["error"] == "bad_model"
    with SessionLocal() as db:  # eski sozlama bazada qolgan bo'lsa ham — Haiku
        services.set_setting(db, "claude_model", "claude-opus-5-5")
        assert services.claude_model(db, "chat") == "claude-haiku-5-5"
        services.set_setting(db, "claude_model", "")
    assert client.put("/api/admin/platform", json={"claude_model": "gpt-9"}, headers=H).json()["error"] == "bad_model"
    calls = []

    class Fake:
        def __init__(self, **kw):
            self.messages = SimpleNamespace(create=self._create)
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

        def _create(self, **kw):
            calls.append(kw)
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="Salom!")],
                                   usage=SimpleNamespace(input_tokens=4000, output_tokens=400))
    monkeypatch.setattr(services.anthropic, "Anthropic", Fake)
    with SessionLocal() as db:
        assert services.ai_reply(db, "x", [{"role": "user", "content": "?"}]) == "Salom!"
        services.ai_complete(db, "s", "t", task="creative")
    assert calls[0]["model"] == "claude-haiku-5-5" and "fallbacks" not in calls[0]
    assert calls[0]["output_config"] == {"effort": "low"}
    assert calls[1]["model"] == "claude-haiku-5-5" and "fallbacks" not in calls[1]
    u = client.get("/api/admin/ai-usage").json()
    chat = next(x for x in u["items"] if x["task"] == "chat" and x["provider"] == "claude")
    # 4000 kirish * $0.10/M + 400 chiqish * $0.50/M = $0.0006 -> 1000 ta javob ~ $0.60
    assert chat["avg_input"] == 4000 and chat["per_1000_usd"] == 0.6
    creative = next(x for x in u["items"] if x["task"] == "creative")
    assert creative["model"] == "claude-haiku-5-5" and creative["per_1000_usd"] == 0.6

    # oylik xarajat chegarasi: oshganda adminlarga bir marta xabar
    from app import plans
    sent = []
    monkeypatch.setattr(services, "telegram_send", lambda *a, **k: sent.append(a) or 1)
    r = client.put("/api/admin/platform", json={"ai_alert_tjs": "0.01", "usd_tjs": "11"}, headers=H).json()
    assert r["ai_alert_tjs"] == 0.01 and r["usd_tjs"] == 11.0
    with SessionLocal() as db:
        plans.set_setting(db, "ai_alert_sent", "")
        services.ai_reply(db, "x", [{"role": "user", "content": "?"}])
        assert plans.get_setting(db, "ai_alert_sent") == plans.month_start().strftime("%Y-%m")
        n = len(sent)
        services.ai_reply(db, "x", [{"role": "user", "content": "?"}])
        assert len(sent) == n  # shu oy qayta yuborilmaydi
    u = client.get("/api/admin/ai-usage").json()
    assert u["month_tjs"] > 0 and u["alert_tjs"] == 0.01
    client.put("/api/admin/platform", json={"ai_alert_tjs": "20"}, headers=H)

    # serverdagi sinov skripti: 5 ta so'rov, narx va javoblarni chiqaradi
    import io
    import contextlib
    from app import ai_selftest
    orig_provider = services.ai_provider  # skript uni almashtiradi — darhol tiklaymiz
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            ai_selftest.main()
    finally:
        services.ai_provider = orig_provider
    text = out.getvalue()
    assert "claude-haiku-5-5: 4000 kirish + 400 chiqish token = $0.00060" in text, text
    assert text.count("AI sotuvchi ·") == 4 and "AI kontent" in text and "1000 javob ≈ $0.60" in text

    # auto: avval Gemini; Gemini 503 bersa — Claude (Haiku) javob beradi
    r = client.put("/api/admin/platform", json={"ai_provider": "auto", "gemini_api_key": "AIza-test"}, headers=H).json()
    assert r["ai_provider"] == "auto"
    monkeypatch.setattr(services.time, "sleep", lambda s: None)

    class Resp:
        def __init__(self, status, data):
            self.status_code, self._data, self.text = status, data, str(data)

        def json(self):
            return self._data
    gem = []
    ok = {"candidates": [{"content": {"parts": [{"text": "Gemini javobi"}]}, "finishReason": "STOP"}],
          "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10}}
    monkeypatch.setattr(services._http, "post", lambda url, **k: gem.append(url) or Resp(200, ok))
    calls.clear()
    with SessionLocal() as db:
        assert services.ai_reply(db, "x", [{"role": "user", "content": "?"}]) == "Gemini javobi"
    assert not calls  # Gemini ishladi — Claude'ga pul ketmadi
    gem.clear()
    monkeypatch.setattr(services._http, "post", lambda url, **k: gem.append(url) or Resp(503, {"error": {"message": "overloaded"}}))
    with SessionLocal() as db:
        assert services.ai_reply(db, "x", [{"role": "user", "content": "?"}]) == "Salom!"
        assert len(gem) == 2 and calls[-1]["model"] == "claude-haiku-5-5"  # Gemini'da uzoq kutilmaydi
        gem.clear()
        services.ai_complete(db, "s", "t", task="creative", prefer_backup=True)
        assert not gem and calls[-1]["model"] == "claude-haiku-5-5"
    client.put("/api/admin/platform", json={"ai_provider": "gemini", "claude_model_creative": "claude-haiku-5-5"}, headers=H)


def test_crm_pipeline(client):
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    board = client.get(f"/api/crm?account_id={acc}").json()
    assert [s["id"] for s in board["stages"]] == ["new", "contacted", "negotiation", "won", "lost"]
    assert board["stages"][0]["name"] == "Yangi"  # foydalanuvchi tili: uz
    # oldingi testda telefon qoldirgan mijoz avtomatik 'Yangi'da
    card = next(c for c in board["cards"] if c["fields"].get("phone"))
    assert card["stage"] == "new" and board["totals"]["new"]["count"] >= 1

    cid = card["id"]
    r = client.patch(f"/api/contacts/{cid}", json={"stage": "won", "deal_value": 350}, headers=H).json()
    assert r["stage"] == "won" and r["deal_value"] == 350
    assert client.patch(f"/api/contacts/{cid}", json={"stage": "nope"}, headers=H).json()["error"] == "bad_stage"
    tl = client.post(f"/api/contacts/{cid}/notes", json={"text": "Ertaga qo'ng'iroq qilish"}, headers=H).json()
    kinds = [i["type"] for i in tl["items"]]
    assert "note" in kinds and "stage" in kinds and "message" in kinds
    stage_note = next(i for i in tl["items"] if i["type"] == "stage")
    assert stage_note["text"] == "Yangi → Sotildi"
    board = client.get(f"/api/crm?account_id={acc}").json()
    assert board["totals"]["won"] == {"count": 1, "sum": 350}
    assert next(c for c in board["cards"] if c["id"] == cid)["notes"] == 1

    # bosqichlarni o'zgartirish: 'won' o'chirilsa — mijoz birinchi bosqichga o'tadi
    new_stages = [{"id": "new", "name": "Lead", "color": "sky", "type": "open"},
                  {"name": "To'landi", "color": "emerald", "type": "won"}]
    r = client.put("/api/crm/stages", json={"account_id": acc, "stages": new_stages}, headers=H).json()
    assert len(r["stages"]) == 2 and r["stages"][1]["id"]
    assert client.get(f"/api/crm?account_id={acc}").json()["totals"]["new"]["sum"] >= 350
    assert client.put("/api/crm/stages", json={"account_id": acc, "stages": []}, headers=H).json()["error"] == "stages_count"

    # ssenariy amali: set_stage (boshqa faol ssenariylar to'xtatiladi)
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)
    flow = create(client, "price")
    g = flow["graph"]
    msg = node(g, "message")
    act = {"id": "a1", "type": "action", "position": {"x": 0, "y": 0}, "data": {"op": "set_stage", "stage": r["stages"][1]["id"]}}
    g["nodes"].append(act)
    g["edges"].append({"id": "e9", "source": msg["id"], "sourceHandle": "out", "target": "a1"})
    activate(client, flow, g)
    hook(client, comment("c-crm", "narx", from_id="crm-user"))
    with SessionLocal() as db:
        assert db.query(Contact).filter_by(igsid="crm-user").one().stage == r["stages"][1]["id"]
    bad = client.put(f"/api/flows/{flow['id']}", json={"graph": {**g, "nodes": [*g["nodes"][:-1], {**act, "data": {"op": "set_stage"}}]}}, headers=H).json()
    assert any(e["code"] == "action_stage" for e in bad["errors"])
    assert "stage" in client.get(f"/api/contacts/export.csv?account_id={acc}").text.splitlines()[0]


def test_telegram_two_way(client, monkeypatch):
    from app import services
    from app.engine import run_due_reminders
    from app.models import IGAccount, Note, TgLink
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    sent, msg_id = [], [1000]

    def fake_tg(token, method, **p):
        sent.append((method, p))
        if method == "sendMessage":
            msg_id[0] += 1
            return {"message_id": msg_id[0]}
        return {}
    monkeypatch.setattr(services, "_tg", fake_tg)
    client.put(f"/api/accounts/{acc}/integrations", json={"tg_notify_all": True}, headers=H)
    with SessionLocal() as db:
        a = db.get(IGAccount, acc)
        a.tg_secret = "s3cret"
        db.commit()

    # 1) mijoz yozadi -> Telegram'ga xabar (tugmalar bilan) + bog'lanish
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)
    sent.clear()
    hook(client, text_msg(LONG_MID + "tgw1", "Salom, razmer bormi?"))
    method, p = sent[-1]
    assert method == "sendMessage" and "Salom, razmer bormi?" in p["text"] and p["chat_id"] == "777"
    assert p["reply_markup"]["inline_keyboard"][-1][0]["callback_data"].startswith("p:")
    tg_msg = msg_id[0]
    with SessionLocal() as db:
        link = db.query(TgLink).filter_by(tg_message_id=tg_msg).one()
        cid = link.contact_id

    def tg_update(update, secret="s3cret"):
        return client.post(f"/tg/{acc}", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": secret})

    # 2) egasi Telegram'da Reply qiladi -> Instagram Direct'ga ketadi
    calls.clear()
    sent.clear()
    tg_update({"message": {"message_id": 5, "chat": {"id": 777}, "text": "Ha, M va L bor",
                           "reply_to_message": {"message_id": tg_msg}}})
    assert calls == [("dm", "999", {"text": "Ha, M va L bor"})]
    assert sent[-1][1]["text"] == "✅ Yuborildi"
    thread = client.get(f"/api/inbox/{cid}").json()
    assert thread["messages"][-1]["source"] == "agent" and thread["contact"]["bot_paused"]

    # 3) begona chat va noto'g'ri secret — e'tiborsiz
    calls.clear()
    tg_update({"message": {"message_id": 6, "chat": {"id": 666}, "text": "x", "reply_to_message": {"message_id": tg_msg}}})
    tg_update({"message": {"message_id": 7, "chat": {"id": 777}, "text": "x", "reply_to_message": {"message_id": tg_msg}}}, "bad")
    assert calls == []

    # 4) Reply'siz xabar — yordam matni
    sent.clear()
    tg_update({"message": {"message_id": 8, "chat": {"id": 777}, "text": "/start"}})
    assert "Reply" in sent[-1][1]["text"]

    # 5) tugma: botni yoqish/pauza
    tg_update({"callback_query": {"id": "cb1", "data": f"r:{cid}", "message": {"message_id": tg_msg, "chat": {"id": 777}}}})
    assert client.get(f"/api/inbox/{cid}").json()["contact"]["bot_paused"] is False
    tg_update({"callback_query": {"id": "cb2", "data": f"p:{cid}", "message": {"message_id": tg_msg, "chat": {"id": 777}}}})
    assert client.get(f"/api/inbox/{cid}").json()["contact"]["bot_paused"] is True
    assert any(m == "answerCallbackQuery" for m, _ in sent)

    # 6) 24 soat oynasi yopiq bo'lsa — yuborilmaydi
    with SessionLocal() as db:
        c = db.get(Contact, cid)
        c.last_inbound_at = utcnow() - timedelta(hours=30)
        db.commit()
    calls.clear()
    sent.clear()
    tg_update({"message": {"message_id": 9, "chat": {"id": 777}, "text": "kech javob", "reply_to_message": {"message_id": tg_msg}}})
    assert calls == [] and "24" in sent[-1][1]["text"]

    # 7) CRM eslatmasi
    when = (utcnow() - timedelta(minutes=1)).isoformat() + "Z"
    tl = client.post(f"/api/contacts/{cid}/notes", json={"text": "Qo'ng'iroq qilish", "remind_at": when}, headers=H).json()
    assert next(i for i in tl["items"] if i["type"] == "note")["remind_at"]
    sent.clear()
    assert run_due_reminders() == 1 and "Qo'ng'iroq qilish" in sent[-1][1]["text"]
    assert run_due_reminders() == 0
    with SessionLocal() as db:
        assert db.query(Note).filter(Note.remind_at.is_not(None)).one().reminded
    client.put(f"/api/accounts/{acc}/integrations", json={"tg_notify_all": False}, headers=H)


def test_lead_capture_from_direct(client, monkeypatch):
    from app import services
    from app.engine import extract_contact_info
    assert extract_contact_info("raqamim +992 90 123-45-67 ga qo'ng'iroq qiling") == {"phone": "+992 90 123-45-67"}
    assert extract_contact_info("pochta: ali.v@mail.tj") == {"email": "ali.v@mail.tj"}
    assert extract_contact_info("narxi 150 000 so'm, 2 dona") == {}
    assert extract_contact_info("buyurtma #12345") == {}

    acc = S["acc"]
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)
    sent = []
    monkeypatch.setattr(services, "_tg", lambda token, method, **p: sent.append((method, p)) or {"message_id": 1})
    seen = {}
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(services, "ai_chat_json", lambda db, system, h: seen.update(system=system) or (json.dumps({"reply": "Rahmat!"}), None))
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True, "ai_collect_leads": True}, headers=H)

    msg = lambda mid, text: {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [  # noqa: E731
        {"sender": {"id": "lead-1"}, "recipient": {"id": IG_ID}, "timestamp": 1, "message": {"mid": mid, "text": text}}]}]}
    hook(client, msg(LONG_MID + "l1", "Narxi qancha?"))
    assert "name, phone number and email" in seen["system"] and "Known customer details: none" in seen["system"]
    assert "FIRST give its price" in services.build_system("x", "ask") and "only ONCE" in services.build_system("x", "ask")
    assert "manager will reply soon" not in services.build_system("x", "ask")
    sent.clear()
    hook(client, msg(LONG_MID + "l2", "Mening raqamim 90 123 45 67"))
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(igsid="lead-1").one()
        assert c.fields["phone"] == "90 123 45 67" and c.stage
    assert any("🎯" in p.get("text", "") for m, p in sent if m == "sendMessage")

    # telefon olingach — AI qayta so'ramaydi; xuddi shu raqam qayta yozilsa takroriy lid yo'q
    seen.clear()
    sent.clear()
    hook(client, msg(LONG_MID + "l3", "90 123 45 67"))
    assert "phone: 90 123 45 67" in seen["system"]
    assert not any("🎯" in p.get("text", "") for m, p in sent if m == "sendMessage")
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)


def test_product_catalog(client, monkeypatch):
    from app import catalog, services
    acc = S["acc"]
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)

    # rasm yuklash
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    r = client.post("/api/uploads", files={"file": ("a.png", png, "image/png")}, headers=H).json()
    assert r["image"].endswith(".png") and "/uploads/" in r["image_url"]
    assert client.get(f"/uploads/{r['image']}").status_code == 200
    bad = client.post("/api/uploads", files={"file": ("a.png", b"<html>", "image/png")}, headers=H).json()
    assert bad["error"] == "bad_image"

    p1 = client.post("/api/products", json={"account_id": acc, "name": "Cyberlab", "price": "100$",
                                            "description": "Telegram bot, 7 kun", "image": r["image"],
                                            "url": "https://cyberlab.tj"}, headers=H).json()
    p2 = client.post("/api/products", json={"account_id": acc, "name": "Feff", "price": "50$"}, headers=H).json()
    assert client.post("/api/products", json={"account_id": acc, "name": ""}, headers=H).json()["error"] == "product_name"
    assert client.put(f"/api/products/{p2['id']}", json={"url": "feff.tj"}, headers=H).json()["error"] == "button_url"
    items = client.get(f"/api/products?account_id={acc}").json()["items"]
    assert [p["name"] for p in items] == ["Cyberlab", "Feff"]

    # AI katalogni oladi va teg qo'yadi -> mahsulot kartochkasi
    seen = {}
    monkeypatch.setattr(services, "ai_available", lambda db: True)

    def fake_json(db, system, history):
        seen["catalog"] = system
        return json.dumps({"reply": f"Cyberlab 100$ turadi. [[product:{p1['id']}]]"}), None
    monkeypatch.setattr(services, "ai_chat_json", fake_json)
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True}, headers=H)
    calls.clear()
    msg = {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [
        {"sender": {"id": "shop-1"}, "recipient": {"id": IG_ID}, "timestamp": 1, "message": {"mid": LONG_MID + "p1", "text": "Cyberlab narxi?"}}]}]}
    hook(client, msg)
    assert f"[id {p1['id']}] Cyberlab — 100$: Telegram bot, 7 kun" in seen["catalog"] and "Feff — 50$" in seen["catalog"]
    assert calls[0] == ("dm", "shop-1", {"text": "Cyberlab 100$ turadi."})
    card = calls[1][2]["attachment"]["payload"]
    assert card["template_type"] == "generic"
    el = card["elements"][0]
    assert el["title"] == "Cyberlab" and el["subtitle"].startswith("100$") and el["image_url"].endswith(r["image"])
    assert el["buttons"][0] == {"type": "postback", "title": "🛒 Buyurtma berish", "payload": f"O:{p1['id']}"}
    assert el["buttons"][1]["url"] == "https://cyberlab.tj"

    # buyurtma tugmasi (AI o'chiq) -> CRM, mahsulot maydoni, kontakt so'rash
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)
    calls.clear()
    hook(client, {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [
        {"sender": {"id": "shop-1"}, "recipient": {"id": IG_ID}, "timestamp": 1,
         "postback": {"mid": LONG_MID + "p2", "title": "🛒 Buyurtma berish", "payload": f"O:{p1['id']}"}}]}]})
    assert "telefon raqamingiz" in calls[-1][2]["text"]
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(igsid="shop-1").one()
        assert c.fields["product"] == "Cyberlab" and c.stage
        c.bot_paused_until = utcnow() + timedelta(hours=5)  # menejer suhbatni olgan
        db.commit()
    # pauza paytida ham ikkinchi buyurtma qabul qilinadi va birinchisining ustiga yozilmaydi
    calls.clear()
    hook(client, {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [
        {"sender": {"id": "shop-1"}, "recipient": {"id": IG_ID}, "timestamp": 1,
         "postback": {"mid": LONG_MID + "p3", "title": "🛒 Buyurtma berish", "payload": f"O:{p2['id']}"}}]}]})
    assert calls and "Feff" in calls[-1][2]["text"]
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(igsid="shop-1").one()
        assert c.fields["product"] == "Cyberlab, Feff"
        c.bot_paused_until = None
        db.commit()

    # teglarni ajratish
    assert catalog.split_tags("Mana [[product:3]] va [[ Product : 5 ]]") == ("Mana  va", [3, 5])
    assert client.post(f"/api/accounts/{acc}/ai/test", json={"message": "narx?"}, headers=H).json()["products"][0]["name"] == "Cyberlab"
    client.delete(f"/api/products/{p2['id']}", headers=H)
    assert len(client.get(f"/api/products?account_id={acc}").json()["items"]) == 1
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)


def test_team_managers(client, monkeypatch):
    from app import services, tgbot
    from app.engine import run_due_reminders
    from app.models import IGAccount
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    r = client.post("/api/team", json={"name": "Menejer Ali", "email": "ali@shop.tj"}, headers=H).json()
    pw, mid = r["password"], r["id"]
    assert len(pw) >= 8 and client.post("/api/team", json={"email": "ali@shop.tj"}, headers=H).json()["error"] == "email_taken"
    with SessionLocal() as db:
        a = db.get(IGAccount, acc)
        a.tg_bot_username = "shop_bot"
        db.commit()
    team = client.get("/api/team").json()
    link = team["members"][0]["telegram"][0]["link"]
    assert link.startswith("https://t.me/shop_bot?start=m")

    # menejer kiradi: egasining akkauntlarini ko'radi, lekin egaga tegishli amallar taqiqlangan
    _login(client, "ali@shop.tj", pw)
    me = client.get("/api/me").json()
    assert me["user"]["role"] == "manager" and me["accounts"][0]["id"] == acc and me["user"]["plan"]["plan"] == "pro"
    assert client.post(f"/api/accounts/{acc}/toggle", headers=H).status_code == 403
    assert client.get("/api/team").status_code == 403
    assert client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True}, headers=H).status_code == 403
    assert client.get(f"/api/crm?account_id={acc}").status_code == 200

    # menejer o'z Telegram'ini ulaydi (/start havola orqali)
    sent = []
    monkeypatch.setattr(services, "_tg", lambda token, method, **p: sent.append((method, p)) or {"message_id": 500 + len(sent)})
    with SessionLocal() as db:
        a = db.get(IGAccount, acc)
        a.tg_secret = "s3cret"
        db.commit()
    token = link.split("start=")[1]
    client.post(f"/tg/{acc}", json={"message": {"message_id": 1, "chat": {"id": 4242}, "text": f"/start {token}"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert "Ulandingiz" in sent[-1][1]["text"]
    client.post(f"/tg/{acc}", json={"message": {"message_id": 2, "chat": {"id": 5555}, "text": f"/start m{mid}_bad"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert client.get("/api/team").status_code == 403  # menejer hali ham menejer

    # egasi mijozni menejerga biriktiradi -> menejer chatiga xabar
    _login(client, "a@b.tj", "newpass123")
    board = client.get(f"/api/crm?account_id={acc}").json()
    assert {t["role"] for t in board["team"]} == {"owner", "manager"}
    cid = board["cards"][0]["id"]
    sent.clear()
    r = client.patch(f"/api/contacts/{cid}", json={"assigned_to": mid}, headers=H).json()
    assert r["assigned_to"] == mid and r["assignee"] == "Menejer Ali"
    assert sent and sent[-1][1]["chat_id"] == "4242"
    assert client.patch(f"/api/contacts/{cid}", json={"assigned_to": 999999}, headers=H).json()["error"] == "bad_member"
    assert client.get(f"/api/crm?account_id={acc}&assigned={mid}").json()["cards"][0]["id"] == cid

    # menejer eslatmasi o'zining Telegram'iga keladi
    _login(client, "ali@shop.tj", pw)
    assert client.get(f"/api/crm?account_id={acc}&assigned=me").json()["cards"][0]["id"] == cid
    when = (utcnow() - timedelta(minutes=1)).isoformat() + "Z"
    client.post(f"/api/contacts/{cid}/notes", json={"text": "Ali: qo'ng'iroq", "remind_at": when}, headers=H)
    assert client.get(f"/api/reminders?account_id={acc}").json()["items"][0]["text"] == "Ali: qo'ng'iroq"
    sent.clear()
    run_due_reminders()
    assert sent[-1][1]["chat_id"] == "4242" and "Ali: qo'ng'iroq" in sent[-1][1]["text"]

    # menejer Telegram'da Reply qila oladi
    tg_msg = sent[-1]
    with SessionLocal() as db:
        from app.models import TgLink
        link_row = db.query(TgLink).filter_by(chat_id="4242").order_by(TgLink.id.desc()).first()
        c = db.get(Contact, cid)
        c.last_inbound_at = utcnow()
        db.commit()
        msg_id = link_row.tg_message_id
    calls.clear()
    client.post(f"/tg/{acc}", json={"message": {"message_id": 3, "chat": {"id": 4242}, "text": "Salom, Ali menejer",
                                                "reply_to_message": {"message_id": msg_id}}},
                headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert calls and calls[-1][2] == {"text": "Salom, Ali menejer"}
    del tg_msg

    # avtomatik taqsimlash
    _login(client, "a@b.tj", "newpass123")
    client.put("/api/team/settings", json={"auto_assign": True}, headers=H)
    with SessionLocal() as db:
        from app import crm as crm_mod
        newc = Contact(account_id=acc, igsid="auto-1", username="newlead")
        db.add(newc)
        db.commit()
        crm_mod.set_stage(db, newc, crm_mod.get_stages(newc.account)[0]["id"], "test")
        assert newc.assigned_to == mid
    client.put("/api/team/settings", json={"auto_assign": False}, headers=H)

    ob = client.get(f"/api/onboarding?account_id={acc}").json()
    assert ob["steps"]["instagram"] and ob["steps"]["team"] and ob["steps"]["products"] and ob["total"] == 6

    # menejerni o'chirish — mijozlari biriktirilmagan holatga o'tadi
    client.delete(f"/api/team/{mid}", headers=H)
    assert client.get(f"/api/crm?account_id={acc}&assigned=none").json()["cards"]


def test_ai_generate_flow(client, monkeypatch):
    from app import services
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    seen = {}
    ai_json = {"name": "Narx + telefon", "nodes": [
        {"id": "t", "type": "trigger", "data": {"kind": "comment", "keywords": "narx, price", "match": "contains"}},
        {"id": "m", "type": "message", "data": {"text": "Salom! Narxni bilish uchun bosing", "buttons": [{"id": "go", "title": "Narxni bilish", "kind": "flow"}]}},
        {"id": "q", "type": "question", "data": {"text": "Telefoningiz?", "field": "phone", "validate": "phone"}},
        {"id": "a", "type": "action", "data": {"op": "set_stage", "stage": "nonexistent"}},
        {"id": "x", "type": "unknown"}],
        "edges": [{"source": "t", "target": "m", "sourceHandle": "out"},
                  {"source": "m", "target": "q", "sourceHandle": "out"},  # noto'g'ri: tugmali xabarda 'out' yo'q
                  {"source": "m", "target": "q", "sourceHandle": "btn:go"},
                  {"source": "q", "target": "a"}, {"source": "a", "target": "t"}]}

    def fake_complete(db, system, text, json_mode=False, max_tokens=8000, task="chat", prefer_backup=False, images=None):
        seen.update(system=system, text=text, json_mode=json_mode)
        return "```json\n" + json.dumps(ai_json) + "\n```", None
    monkeypatch.setattr(services, "ai_complete", fake_complete)
    r = client.post("/api/flows/generate", json={"account_id": acc, "prompt": "Izohga narx yozganlardan telefon ol"}, headers=H).json()
    assert r["name"] == "Narx + telefon" and r["active"] is False and r["nodes"] == 4
    assert seen["json_mode"] and "Uzbek" in seen["system"] and "CRM stage ids" in seen["system"]
    flow = client.get(f"/api/flows/{r['id']}").json()
    g = flow["graph"]
    assert [n["type"] for n in g["nodes"]] == ["trigger", "message", "question", "action"]
    assert len(g["edges"]) == 3 and {e["sourceHandle"] for e in g["edges"]} == {"out", "btn:go"}
    xs = [n["position"]["x"] for n in g["nodes"]]
    assert xs == sorted(xs) and xs[-1] > 0
    stage = next(n for n in g["nodes"] if n["type"] == "action")["data"]["stage"]
    assert stage and stage != "nonexistent"
    assert flow["errors"] == []

    monkeypatch.setattr(services, "ai_complete", lambda *a, **k: ("bu json emas", None))
    assert client.post("/api/flows/generate", json={"account_id": acc, "prompt": "biror narsa"}, headers=H).json()["error"] == "ai_failed"


def test_ai_content_assistant(client, monkeypatch):
    from app import content, services
    import app.main as main_mod
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(main_mod, "content_limit", lambda u: None)  # foydalanuvchi Pro'da — AI kontent Kreator/Business'da
    seen = {}
    answers = {
        "hooks": {"title": "Sumkalar", "hooks": [{"text": "Bu sumkani hamma so'rayapti", "type": "curiosity", "why": "qiziqish"}, "Oddiy matnli hook", {"text": ""}]},
        "reels": {"title": "Sumka", "duration": "30 s", "hooks": ["H1", {"text": "H2"}],
                  "scenes": [{"time": "0-3 s", "visual": "Qo'lda sumka", "voice": "Salom", "text": "Yangi!"}, {"bad": 1}],
                  "cta": "Direct'ga yozing", "caption": "Izoh", "hashtags": "sumka, #dushanbe sumka"},
        "carousel": {"title": "5 maslahat", "slides": [{"title": f"S{i}", "body": "b"} for i in range(12)], "caption": "c", "hashtags": ["#a", "#a"]},
    }

    def fake_complete(db, system, text, json_mode=False, max_tokens=8000, task="chat", prefer_backup=False):
        kind = "hooks" if "10 different hooks" in system else "reels" if "Reels script" in system else "carousel"
        seen.update(system=system, text=text)
        return "```json\n" + json.dumps(answers[kind]) + "\n```", None
    monkeypatch.setattr(services, "ai_complete", fake_complete)

    r = client.post("/api/content/generate", json={"account_id": acc, "kind": "hooks", "topic": "Yangi sumkalar", "lang": "uz"}, headers=H).json()
    assert [h["text"] for h in r["data"]["hooks"]] == ["Bu sumkani hamma so'rayapti", "Oddiy matnli hook"]
    assert "Uzbek" in seen["system"] and "Yangi kolleksiya" in seen["text"]  # post matnlari kontekstga qo'shiladi

    r = client.post("/api/content/generate", json={"account_id": acc, "kind": "reels", "topic": "Sumka", "seconds": 999}, headers=H).json()
    d = r["data"]
    assert d["hooks"] == ["H1", "H2"] and len(d["scenes"]) == 1 and d["hashtags"] == ["#sumka", "#dushanbe", "#sumka"][:2]
    assert "90 seconds" in seen["system"]

    r = client.post("/api/content/generate", json={"account_id": acc, "kind": "carousel", "topic": "Maslahat", "slides": 5,
                                                    "photo": "/uploads/1-p.png", "logo": "/uploads/1-l.png"}, headers=H).json()
    assert all(x["icon"] and not x["emoji"] for x in r["data"]["slides"]) and r["data"]["slides"][0]["layout"] == "hero"
    assert len(r["data"]["slides"]) == 7 and r["data"]["hashtags"] == ["#a"]
    cid = r["id"]
    slides = [{"title": "Yangi", "body": ""}, {"title": "Oxirgi", "body": "CTA"}]
    r = client.put(f"/api/content/{cid}", json={"data": {**r["data"], "slides": slides}}, headers=H).json()
    assert [(x["title"], x["layout"]) for x in r["data"]["slides"]] == [("Yangi", "hero"), ("Oxirgi", "cta")] and r["data"]["style"]["palette"] == "brand"

    lst = client.get(f"/api/content?account_id={acc}").json()
    assert lst["used_today"] == 3 and [x["kind"] for x in lst["items"]] == ["carousel", "reels", "hooks"]

    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "x", "topic": "t"}, headers=H).json()["error"] == "bad_kind"
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "hooks", "topic": ""}, headers=H).json()["error"] == "empty"
    # satr ichida yangi qator va faqat ro'yxat — baribir o'qiladi
    assert content.parse_json('Mana: {"title": "a' + chr(10) + 'b", "hooks": []}')["title"] == "a" + chr(10) + "b"
    assert content.parse_json('[{"title": "S1"}]', "carousel") == {"slides": [{"title": "S1"}]}
    sl = content.normalize("carousel", {"slides": [{"title": "A"}, {"layout": "list", "title": "B", "items": ["x", "y"], "tone": "neg"},
                                                   {"layout": "list", "title": "C", "items": ["x", "y"], "tone": "bad"}, {"title": "D"}]})["slides"]
    assert [x["tone"] for x in sl] == ["", "neg", "", ""]
    # heshteglar izoh ichida takrorlanmaydi va 5 tadan oshmaydi
    d = content.normalize("carousel", {"slides": [{"title": "A"}, {"title": "B"}], "hashtags": [f"#t{i}" for i in range(9)],
                                       "caption": "Salom!" + chr(10) + "Direct'ga yozing" + chr(10) * 2 + "#t1 #T2 #yangi"})
    assert d["caption"].strip() == "Salom!" + chr(10) + "Direct'ga yozing" and d["hashtags"] == ["#t0", "#t1", "#t2", "#t3", "#t4"]
    # bitta post (poster): rasm, logo, ikonkalar; begona rasm va noma'lum ikonka qabul qilinmaydi
    r = client.post("/api/content/generate", json={"account_id": acc, "kind": "carousel", "topic": "Kurs", "slides": 1,
                                                    "photo": "/uploads/1-a.png", "logo": "/uploads/1-l.png"}, headers=H).json()
    assert "ONE Instagram advertising post" in seen["system"] and "photo of a person" in seen["system"]
    assert len(r["data"]["slides"]) == 1 and r["data"]["slides"][0]["layout"] == "poster"
    assert r["data"]["style"]["photo"] == "/uploads/1-a.png" and r["data"]["style"]["logo"] == "/uploads/1-l.png"
    # rasm va logo majburiy; begona saytdagi rasm qabul qilinmaydi
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "carousel", "topic": "K", "photo": "/uploads/1-a.png",
                                                      "logo": "https://evil.example/x.png"}, headers=H).json()["error"] == "need_media"
    d = content.normalize("carousel", {"slides": [
        {"layout": "hero", "title": "A", "badges": [{"icon": "rocket", "text": "Tez"}, {"icon": "nope", "text": "B"}, {"text": ""}], "image": "http://x.y/z.png"},
        {"layout": "features", "title": "B", "items": ["x", "y"], "icon": "brain"},
        {"layout": "features", "title": "C"}, {"title": "D"}]}, 12)["slides"]
    assert d[0]["layout"] == "hero" and d[0]["badges"] == [{"icon": "rocket", "text": "Tez"}, {"icon": "check", "text": "B"}] and "image" not in d[0]
    assert d[1]["layout"] == "features" and [b["text"] for b in d[1]["badges"]] == ["x", "y"] and d[1]["icon"] == "brain"
    assert d[2]["layout"] == "text" and d[3]["layout"] == "cta"
    tries = []
    monkeypatch.setattr(services, "ai_complete", lambda *a, **k: tries.append(1) or ("json emas", None))
    r = client.post("/api/content/generate", json={"account_id": acc, "kind": "hooks", "topic": "t"}, headers=H).json()
    assert r["error"] == "ai_failed" and r["detail"].startswith("bad json") and len(tries) == 2  # bir marta qayta so'raladi
    monkeypatch.setattr(services, "ai_complete", lambda *a, **k: (None, "HTTP 429: quota"))
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "hooks", "topic": "t"}, headers=H).json()["detail"] == "HTTP 429: quota"
    monkeypatch.setattr(main_mod, "content_limit", lambda u: 3)
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "hooks", "topic": "t"}, headers=H).status_code == 429

    assert client.delete(f"/api/content/{cid}", headers=H).json()["ok"]
    assert len(client.get(f"/api/content?account_id={acc}").json()["items"]) == 3  # hooks, reels, post


def test_premium_template_carousel(client, monkeypatch):
    from app import content, services
    import app.main as main_mod
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(main_mod, "content_limit", lambda u: None)
    seen = {}
    ans = {"title": "Aksiya", "slides": [
        {"layout": "text", "title": "Yangi yil", "big": "-20%", "sticker": "gift", "highlight": "yil"},
        {"layout": "list", "title": "Nima kiradi", "items": ["a"], "sticker": "nope"},
        {"layout": "stat", "title": "Tez", "big": "2 s"},
        {"layout": "compare", "title": "Oldin/keyin", "items": ["x", "y", "z"]},
        {"layout": "list", "title": "Oxiri", "body": "Yozing", "big": "BOT"}], "caption": "c", "hashtags": ["#a"]}

    def fake(db, system, text, json_mode=False, max_tokens=8000, task="chat", prefer_backup=False, images=None):
        seen["system"] = system
        return json.dumps(ans), None
    monkeypatch.setattr(services, "ai_complete", fake)
    d = client.post("/api/content/generate", json={"account_id": acc, "kind": "carousel", "topic": "Chegirma", "slides": 5,
                                                    "template": "promo-neon"}, headers=H).json()
    assert "FIXED premium" in seen["system"] and '"cover", "list", "stat", "text", "cta"' in seen["system"]
    assert d["data"]["style"]["template"] == "promo-neon" and d["params"]["template"] == "promo-neon"
    sl = d["data"]["slides"]
    assert [x["layout"] for x in sl] == ["cover", "text", "stat", "compare", "cta"]
    assert sl[0]["sticker"] == "gift" and sl[1]["sticker"] == "" and sl[3]["items"] == ["x", "y"]
    # "odam + sarlavha" shablonida rasm majburiy; noma'lum shablon — oddiy karusel kabi (rasm va logo kerak)
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "carousel", "topic": "t", "template": "face-ocean"},
                       headers=H).json()["error"] == "need_media"
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "carousel", "topic": "t", "template": "x-y"},
                       headers=H).json()["error"] == "need_media"
    assert content.template_layouts("edu-clean", 10) == ["cover", "stat", "list", "steps", "text", "stat", "stat", "list", "steps", "cta"]
    assert content.template_id("face-neon") == "face-neon" and content.template_id("face-pink") == ""
    # fonni olib tashlash: begona fayl rad etiladi
    assert client.post("/api/content/cutout", json={"image": "/uploads/999-x.png"}, headers=H).json()["error"] == "bad_image"


def test_ai_content_plan_audit_review(client, monkeypatch):
    from app import instagram as ig_mod, services
    import app.main as main_mod
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(main_mod, "content_limit", lambda u: None)
    seen = {}
    answers = {
        "plan": {"title": "Reja", "strategy": "S", "days": [{"day": 9, "format": "reels", "purpose": "sales", "topic": "Yangi sumka", "hook": "H"},
                                                             {"format": "tiktok", "purpose": "x", "topic": "Ikkinchi"}, {"topic": ""}]},
        "audit": {"title": "Audit", "score": 140, "summary": "Yaxshi", "stats": {"avg_likes": "12.5", "engagement": "3.1%"},
                  "issues": [{"problem": "Bio bo'sh", "fix": "Taklif yozing", "priority": "urgent"}], "bio": ["a", "b", "c", "d"]},
        "review": {"title": "Video", "score": 61, "summary": "Hook sust", "parts": [{"name": "Hook", "score": 14, "comment": "c"}],
                   "script": [{"time": "0-3 s", "voice": "Salom"}], "hashtags": ["#a"]},
    }

    def fake(db, system, text, json_mode=False, max_tokens=8000, task="chat", prefer_backup=False, images=None):
        kind = "plan" if "content plan" in system else "audit" if "auditing" in system else "review"
        seen.update(system=system, text=text, images=images)
        return json.dumps(answers[kind]), None
    monkeypatch.setattr(services, "ai_complete", fake)

    d = client.post("/api/content/generate", json={"account_id": acc, "kind": "plan", "days": 99, "lang": "tj"}, headers=H).json()
    assert "30-day" in seen["system"] and "Tajik" in seen["system"] and d["params"]["days"] == 30
    assert [(x["day"], x["format"], x["purpose"]) for x in d["data"]["days"]] == [(1, "reels", "sales"), (2, "reels", "reach")]

    monkeypatch.setattr(ig_mod, "get_profile", lambda tok: {"username": "shop", "biography": "Sumkalar", "followers_count": 900})
    monkeypatch.setattr(ig_mod, "list_media_stats", lambda tok, n=25: [{"caption": "Yangi sumka", "like_count": 40, "comments_count": 3}])
    d = client.post("/api/content/generate", json={"account_id": acc, "kind": "audit"}, headers=H).json()
    assert "Sumkalar" in seen["text"] and "likes 40" in seen["text"] and d["topic"] == "@shop"
    a = d["data"]
    assert a["score"] == 100 and a["stats"]["avg_likes"] == 12.5 and a["issues"][0]["priority"] == "medium" and len(a["bio"]) == 3

    frame = "A" * 2000
    assert client.post("/api/content/generate", json={"account_id": acc, "kind": "review", "frames": [frame]},
                       headers=H).json()["error"] == "need_frames"
    d = client.post("/api/content/generate", json={"account_id": acc, "kind": "review", "topic": "ssenariy",
                                                    "frames": ["data:image/jpeg;base64," + frame] * 12 + ["<bad>"]}, headers=H).json()
    assert len(seen["images"]) == 8 and seen["images"][0] == frame and "ssenariy" in seen["text"]
    assert d["data"]["parts"][0]["score"] == 10 and d["data"]["script"][0]["voice"] == "Salom"

    monkeypatch.setattr(main_mod, "content_limit", lambda u: 0)  # Pro: AI kontent yopiq
    r = client.post("/api/content/generate", json={"account_id": acc, "kind": "plan"}, headers=H)
    assert r.status_code == 403 and r.json()["error"] == "plan_locked"
    from app import plans
    assert plans.PLANS["pro"]["content_daily"] == 0 and plans.PLANS["creator"]["price"] == 299


def test_plan_limits(client, monkeypatch):
    from app import aimanager, plans, services
    from app.models import EventLog
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    with SessionLocal() as db:
        a = db.get(IGAccount, acc)
        owner = a.user
        assert plans.products_limit(owner) in (50, 150, plans.ADMIN_PRODUCTS)
        monkeypatch.setitem(plans.PLANS, owner.plan if owner.plan in plans.PLANS else "trial",
                            {**plans._plan(owner), "ai_replies": 2, "products": 0})
        monkeypatch.setattr(owner, "is_admin", False)
        used = plans.ai_used(db, owner.id)
        for _ in range(max(0, 2 - used)):
            db.add(EventLog(account_id=acc, kind="ai_reply", detail="x"))
        db.commit()
        assert not plans.ai_quota_left(db, a)
        sent = []
        monkeypatch.setattr(services, "_tg", lambda token, method, **p: sent.append(p) or {"message_id": 1})
        a.ai_enabled = True
        c = db.scalar(select(Contact).where(Contact.account_id == acc).limit(1))
        monkeypatch.setattr(aimanager, "_ask", lambda *a, **k: pytest.fail("AI must not be called over quota"))
        assert aimanager.reply(db, a, c, "salom") is False
        assert aimanager.reply(db, a, c, "salom") is False
        assert plans.get_setting(db, f"ai_quota_note:{owner.id}") == plans.month_start().strftime("%Y-%m")
        u = plans.usage_json(db, owner)
        assert u["ai_limit"] == 2 and u["ai_used"] >= 2
    if not client.get("/api/me").json()["user"]["is_admin"]:
        r = client.post("/api/products", json={"account_id": acc, "name": "Limitdan tashqari"}, headers=H)
        assert r.status_code == 400 and r.json()["error"] == "too_many"


def test_ai_sales(client, monkeypatch):
    from app import aimanager, services
    from app.engine import record_message
    from app.models import IGAccount, Product, User
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)
    client.put("/api/crm/stages", json={"account_id": acc, "stages": [
        {"id": "new", "name": "Yangi", "color": "sky", "type": "open"},
        {"id": "contacted", "name": "Bog'lanildi", "color": "violet", "type": "open"},
        {"id": "won", "name": "Sotildi", "color": "emerald", "type": "won"}]}, headers=H)
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_name": "", "ai_enabled": False}, headers=H)

    # eski "AI menejer" -> AI sotuvchiga ko'chadi
    with SessionLocal() as db:
        a = db.get(IGAccount, acc)
        legacy = User(email="ai-legacy@ai.chatflow.local", name="Sardor AI", is_ai=True, password_hash="x",
                      owner_id=a.user_id, ai_instructions="Muloyim gapir", ai_followup_hours=4, ai_take_all=True)
        db.add(legacy)
        db.commit()
        c0 = Contact(account_id=acc, igsid="legacy-lead", username="legacy", assigned_to=legacy.id)
        db.add(c0)
        db.commit()
        assert aimanager.migrate_ai_managers(db) == 1
        assert aimanager.migrate_ai_managers(db) == 0
        db.refresh(c0)
        assert c0.assigned_to is None and db.get(User, legacy.id).is_blocked
        product_id = db.query(Product).filter_by(account_id=acc).first().id
    d = client.get(f"/api/accounts/{acc}/integrations").json()
    assert d["ai_name"] == "Sardor AI" and "Muloyim gapir" in d["ai_prompt"] and d["ai_followup_hours"] == 4 and d["ai_enabled"]
    assert "ai_manager" not in client.get("/api/team").json()

    # AI javob beradi, bosqich, izoh, ism/email saqlanadi, kartochka yuboriladi
    seen = {}
    monkeypatch.setattr(services, "ai_available", lambda db: True)

    def fake_json(db, system, history):
        seen.update(system=system, history=history)
        return json.dumps({"reply": f"Albatta! Mana bizning mahsulot [[product:{product_id}]]", "stage": "contacted",
                           "note": "Narx bilan qiziqdi", "handoff": False,
                           "fields": {"name": "Ali", "phone": None, "email": "ali@mail.tj"}}), None
    monkeypatch.setattr(services, "ai_chat_json", fake_json)
    calls.clear()
    msg = lambda mid, text: {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [  # noqa: E731
        {"sender": {"id": "ai-lead"}, "recipient": {"id": IG_ID}, "timestamp": 1, "message": {"mid": mid, "text": text}}]}]}
    hook(client, msg(LONG_MID + "am1", "Salom, nima sotasizlar?"))
    assert "Sardor AI" in seen["system"] and "Muloyim gapir" in seen["system"] and '"contacted"' in seen["system"]
    assert calls[0][2] == {"text": "Albatta! Mana bizning mahsulot"} and calls[1][2]["attachment"]["payload"]["template_type"] == "generic"
    with SessionLocal() as db:
        cid = db.query(Contact).filter_by(account_id=acc, igsid="ai-lead").one().id
    tl = client.get(f"/api/contacts/{cid}/timeline").json()
    assert tl["contact"]["stage"] == "contacted" and tl["contact"]["fields"]["email"] == "ali@mail.tj"
    assert any(i["type"] == "note" and i["text"] == "Narx bilan qiziqdi" and "Sardor AI" in i["author"] for i in tl["items"])

    # 'sotildi' bosqichini AI qo'ya olmaydi
    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h: (json.dumps({"reply": "Rahmat!", "stage": "won"}), None))
    hook(client, msg(LONG_MID + "am2", "to'ladim"))
    assert client.get(f"/api/contacts/{cid}/timeline").json()["contact"]["stage"] == "contacted"

    # buyurtma bo'yicha topshirish: mas'ul belgilanadi, lekin AI yordam berishda davom etadi (yana tovar qo'shishi mumkin)
    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h: (json.dumps(
        {"reply": "Rahmat, hamkasbim bog'lanadi", "handoff": True, "fields": {"phone": "+992 90 111 22 33"}}), None))
    hook(client, msg(LONG_MID + "am3", "Raqamim +992 90 111 22 33"))
    with SessionLocal() as db:
        c = db.get(Contact, cid)
        assert c.assigned_to and not c.bot_paused() and c.fields["phone"]
    # mijoz odam so'radi: AI shu suhbatda jim
    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h: (json.dumps(
        {"reply": "Hozir hamkasbim yozadi", "handoff": True, "human": True}), None))
    hook(client, msg(LONG_MID + "am3b", "operator bilan gaplashmoqchiman"))
    with SessionLocal() as db:
        assert db.get(Contact, cid).bot_paused()
    calls.clear()
    hook(client, msg(LONG_MID + "am4", "yana savol"))
    assert calls == []

    # eslatma: AI oxirgi yozgan, mijoz jim
    with SessionLocal() as db:
        c = db.get(Contact, cid)
        record_message(db, acc, c, "out", "Savolingiz bormi?", "ai")
        c.bot_paused_until = None
        c.last_inbound_at = utcnow() - timedelta(hours=6)
        c.last_message_at = utcnow() - timedelta(hours=5)
        c.ai_followup_at = None
        db.commit()
    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h: (json.dumps({"reply": "Savollaringiz qoldimi? 🙂"}), None))
    calls.clear()
    assert aimanager.run_followups() == 1 and calls[0][2] == {"text": "Savollaringiz qoldimi? 🙂"}
    assert aimanager.run_followups() == 0  # faqat bir marta

    # sinov chati: hech narsa yuborilmaydi
    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h: (json.dumps(
        {"reply": f"Mana [[product:{product_id}]]", "stage": "contacted", "note": "Qiziqdi", "handoff": True,
         "fields": {"name": "Vali"}}), None))
    calls.clear()
    r = client.post(f"/api/accounts/{acc}/ai/test", json={"stage": "new", "messages": [{"role": "user", "content": "Narxi?"}]},
                    headers=H).json()
    assert r["reply"] == "Mana" and r["products"][0]["id"] == product_id and r["stage"] == "contacted"
    assert r["note"] == "Qiziqdi" and r["handoff"] is True and r["fields"] == {"name": "Vali"} and calls == []
    r = client.post(f"/api/accounts/{acc}/ai/test", json={"crm": False, "handoff": False,
                                                           "messages": [{"role": "user", "content": "Narxi?"}]}, headers=H).json()
    assert r["stage"] is None and r["note"] == "" and r["handoff"] is False
    assert client.post(f"/api/accounts/{acc}/ai/test", json={"messages": []}, headers=H).json()["error"] == "empty"
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False, "ai_followup_hours": 0}, headers=H)


def test_flow_analytics(client):
    acc = S["acc"]
    items = client.get(f"/api/flows?account_id={acc}").json()["items"]
    busy = max(items, key=lambda f: f["users"])
    assert busy["users"] >= 1 and 0 <= busy["conversion"] <= 100 and busy["last_run"]
    a = client.get(f"/api/flows/{busy['id']}/analytics?days=7").json()
    assert a["days"] == 7 and len(a["series"]["started"]) == 7 and a["started"] == busy["users"]
    assert a["converted"] <= a["started"]
    contacts = client.get(f"/api/contacts?account_id={acc}&flow={busy['id']}").json()
    assert contacts["total"] == a["started"]
    assert "followers" in client.get("/api/me").json()["accounts"][0]


def test_activity_filters(client):
    acc = S["acc"]
    r = client.get(f"/api/activity?account_id={acc}").json()
    assert r["items"] and len(r["stats"]["hours"]) == 24 and r["stats"]["sent"] >= 1
    errs = client.get(f"/api/activity?account_id={acc}&group=issues").json()["items"]
    assert all(i["kind"] in ("error", "skipped") for i in errs)
    last = r["items"][-1]["id"]
    older = client.get(f"/api/activity?account_id={acc}&before={last}").json()
    assert "stats" not in older and all(i["id"] < last for i in older["items"])
    fid = next(i["flow_id"] for i in r["items"] if i["flow_id"])
    assert all(i["flow_id"] == fid for i in client.get(f"/api/activity?account_id={acc}&flow={fid}").json()["items"])


def test_crm_workspace(client):
    acc = S["acc"]
    c1 = client.post("/api/contacts", json={"account_id": acc, "name": "Qo'lda Mijoz", "phone": "+992 900 11 22 33",
                                            "deal_value": 500}, headers=H).json()
    assert c1["manual"] and c1["fields"]["phone"] and c1["stage"]
    c2 = client.post("/api/contacts", json={"account_id": acc, "name": "Ikkinchi", "phone": "900112233"}, headers=H).json()
    dup = client.get(f"/api/crm/duplicates?account_id={acc}").json()["groups"]
    assert any({c1["id"], c2["id"]} <= {i["id"] for i in g["items"]} for g in dup)

    r = client.get(f"/api/crm/clients?account_id={acc}&list=leads").json()
    assert r["funnel"]["total"] >= r["funnel"]["leads"] >= 2 and all(("phone" in i["fields"]) or ("email" in i["fields"]) for i in r["items"])
    assert client.get(f"/api/crm/clients?account_id={acc}&q=Qo'lda").json()["total"] == 1
    assert client.get(f"/api/crm/clients?account_id={acc}&period=today").json()["funnel"]["manual"] >= 2

    # vazifa
    when = (utcnow() - timedelta(hours=1)).isoformat()
    client.post(f"/api/contacts/{c1['id']}/notes", json={"text": "Qo'ng'iroq qilish", "remind_at": when}, headers=H)
    s = client.get(f"/api/crm/summary?account_id={acc}").json()
    assert s["overdue"] >= 1 and s["urgent"] >= 1 and s["duplicates"] >= 1
    task = next(i for i in client.get(f"/api/crm/tasks?account_id={acc}").json()["items"] if i["text"] == "Qo'ng'iroq qilish")
    client.patch(f"/api/notes/{task['id']}", json={"done": True}, headers=H)
    assert any(i["id"] == task["id"] for i in client.get(f"/api/crm/tasks?account_id={acc}&done=1").json()["items"])
    assert client.delete(f"/api/notes/{task['id']}", headers=H).json()["ok"]

    # teglar
    client.patch(f"/api/contacts/{c1['id']}", json={"tags": ["vip", "eski"]}, headers=H)
    assert client.post("/api/crm/tags", json={"account_id": acc, "from": "eski", "to": "doimiy"}, headers=H).json()["changed"] == 1
    tags = {i["tag"]: i["count"] for i in client.get(f"/api/crm/tags?account_id={acc}").json()["items"]}
    assert "doimiy" in tags and "eski" not in tags
    client.post("/api/crm/tags", json={"account_id": acc, "from": "vip"}, headers=H)

    rep = client.get(f"/api/crm/report?account_id={acc}&days=7").json()
    assert rep["new"] >= 2 and len(rep["series"]["new"]) == 7 and rep["stages"] and rep["people"]


def test_ai_personal_chat_and_pause(client, monkeypatch):
    """Uzun tanaffus va egasi yozgan xabarlar belgilanadi; shaxsiy suhbatda AI jim turadi (skip)."""
    from datetime import timedelta
    from app import aimanager, services
    from app.models import EventLog, IGAccount, Message, utcnow
    acc = S["acc"]
    with SessionLocal() as db:
        c = Contact(account_id=acc, igsid="friend-1", username="friend")
        db.add(c)
        db.commit()
        t0 = utcnow() - timedelta(hours=20)
        for i, (d, src, text) in enumerate([("in", "user", "Meta uchun qanaqa hujjat kerak?"), ("out", "app", "?"),
                                            ("in", "user", "Salom aka")]):
            db.add(Message(account_id=acc, contact_id=c.id, direction=d, source=src, text=text,
                           created_at=t0 + timedelta(hours=19 * (i // 2), minutes=i)))
        db.commit()
        h = aimanager._history(db, c)
        assert h[1]["content"].startswith("[written personally by the owner") and "h later" in h[2]["content"]
        assert "h later" not in h[0]["content"]
        a = db.get(IGAccount, acc)
        was, a.ai_enabled = a.ai_enabled, True
        db.commit()
        monkeypatch.setattr(aimanager, "quota_ok", lambda db, a: True)
        monkeypatch.setattr(services, "ai_available", lambda db: True)
        monkeypatch.setattr(services, "ai_chat_json", lambda db, system, history: ('{"reply": "", "skip": true}', None))
        assert "skip" in aimanager._system(aimanager.cfg_of(a), a, [], False, "none", "none")
        sent = []
        monkeypatch.setattr(aimanager.channels, "send", lambda *x, **k: sent.append(x))
        assert aimanager.reply(db, a, c, "Salom aka") is False and not sent
        assert db.query(EventLog).filter_by(contact_id=c.id, kind="skipped", detail="personal").count() == 1
        a.ai_enabled = was
        db.commit()


def test_echo_and_history(client):
    from datetime import datetime as _dt
    from app import engine
    from app.models import Message
    engine.ECHO_WAIT_SECONDS = 0
    acc = S["acc"]

    def echo(mid, to, text):
        return {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [
            {"sender": {"id": IG_ID}, "recipient": {"id": to}, "timestamp": 1,
             "message": {"mid": mid, "text": text, "is_echo": True}}]}]}

    # egasi Instagram ilovasidan yozdi -> chatda "app" xabari, bot pauzada
    hook(client, echo("echo-owner-1", "echo-user", "Assalomu alaykum, men egasiman"))
    hook(client, echo("echo-owner-1", "echo-user", "Assalomu alaykum, men egasiman"))  # takror webhook
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(account_id=acc, igsid="echo-user").one()
        cid = c.id
        msgs = db.query(Message).filter_by(contact_id=cid).all()
        assert [(m.direction, m.source, m.text) for m in msgs] == [("out", "app", "Assalomu alaykum, men egasiman")]
        assert c.bot_paused()

    # ChatFlow o'zi yuborgan xabarning echo'si yozilmaydi
    ig._remember({"message_id": "echo-bot-1"})
    hook(client, echo("echo-bot-1", "echo-user", "bot javobi"))
    with SessionLocal() as db:
        assert db.query(Message).filter_by(contact_id=cid).count() == 1

    # suhbat tarixi: chat ochilganda Instagram'dan tortiladi, ikki marta qo'shilmaydi
    history["echo-user"] = [
        {"id": "h1", "from_id": "echo-user", "text": "Narxi qancha?", "created_at": _dt(2026, 1, 5, 10, 0)},
        {"id": "h2", "from_id": IG_ID, "text": "199 somoni", "created_at": _dt(2026, 1, 5, 10, 1)},
    ]
    with SessionLocal() as db:
        db.get(Contact, cid).history_synced = False
        db.commit()
    th = client.get(f"/api/inbox/{cid}").json()["messages"]
    assert [m["text"] for m in th] == ["Narxi qancha?", "199 somoni", "Assalomu alaykum, men egasiman"]
    assert th[0]["direction"] == "in" and th[1]["direction"] == "out" and th[1]["source"] == "app"
    assert client.post(f"/api/inbox/{cid}/sync", headers=H).json()["added"] == 0
    history.clear()


def test_integrations_overview(client):
    d = client.get(f"/api/accounts/{S['acc']}/integrations").json()
    assert d["instagram"]["username"] and isinstance(d["webhook_flows"], list) and "bot" in d["telegram"]
    assert "ai_name" in d and isinstance(d["ai_followup_hours"], int) and d["products"] >= 0


def test_webhook_block(client, monkeypatch):
    from app import services
    posted = []

    def fake(url, payload):
        posted.append((url, payload))
        return {"ok": "ok" in url, "status": 200 if "ok" in url else 500,
                "error": "" if "ok" in url else "HTTP 500", "ms": 5, "body": ""}
    monkeypatch.setattr(services, "send_webhook", fake)

    def graph(url, fail_edge):
        nodes = [
            {"id": "t", "type": "trigger", "position": {"x": 0, "y": 0},
             "data": {"kind": "dm", "keywords": "hookme", "match": "contains"}},
            {"id": "w", "type": "webhook", "position": {"x": 300, "y": 0},
             "data": {"url": url, "extra": [{"key": "source", "value": "insta {name}"}]}},
            {"id": "ok", "type": "message", "position": {"x": 600, "y": 0}, "data": {"text": "Yuborildi", "buttons": []}},
            {"id": "bad", "type": "message", "position": {"x": 600, "y": 200}, "data": {"text": "Xato", "buttons": []}},
        ]
        edges = [{"id": "e1", "source": "t", "target": "w", "sourceHandle": "out"},
                 {"id": "e2", "source": "w", "target": "ok", "sourceHandle": "out"}]
        if fail_edge:
            edges.append({"id": "e3", "source": "w", "target": "bad", "sourceHandle": "fail"})
        return {"nodes": nodes, "edges": edges}

    f = create(client)
    bad = client.put(f"/api/flows/{f['id']}", json={"graph": {**graph("ftp://x", True)}}, headers=H).json()
    assert any(e["code"] == "action_url" for e in bad["errors"])
    r = client.put(f"/api/flows/{f['id']}", json={"graph": graph("https://ok.example/h", True), "active": True}, headers=H).json()
    assert r["active"], r["errors"]

    calls.clear()
    hook(client, messaging({"message": {"mid": LONG_MID + "wh1", "text": "hookme"}}, sender="wh-user"))
    assert posted[-1][0] == "https://ok.example/h"
    p = posted[-1][1]
    assert p["event"] == "flow_webhook" and p["test"] is False and p["data"]["source"].startswith("insta")
    assert p["contact"]["igsid"] and "phone" in p["contact"]
    assert any("Yuborildi" in str(x) for x in calls)

    # xato bo'lsa "fail" tarmog'iga o'tadi
    client.put(f"/api/flows/{f['id']}", json={"graph": graph("https://down.example/h", True)}, headers=H)
    calls.clear()
    hook(client, messaging({"message": {"mid": LONG_MID + "wh2", "text": "hookme"}}, sender="wh-user"))
    assert any("Xato" in str(x) for x in calls) and not any("Yuborildi" in str(x) for x in calls)
    st = client.get(f"/api/flows/{f['id']}/stats").json()["nodes"]["w"]
    assert st.get("sent") == 1 and st.get("failed") == 1

    # test tugmasi
    res = client.post(f"/api/flows/{f['id']}/webhook-test", json={"url": "https://ok.example/t"}, headers=H).json()
    assert res["ok"] and res["payload"]["test"] is True
    assert client.post(f"/api/flows/{f['id']}/webhook-test", json={"url": "nope"}, headers=H).status_code == 400
    client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)


def test_detect_lang():
    from app.services import detect_lang, language_hint
    assert detect_lang("Хочу записаться") == "Russian"
    assert detect_lang("Сколько стоит английский?") == "Russian"
    assert detect_lang("Салом, нархаш чанд?") == "Tajik"
    assert detect_lang("Мехоҳам ба курс сабти ном шавам") == "Tajik"
    assert detect_lang("Narxi qancha?") == "Uzbek"
    assert detect_lang("Dizayn kursiga yozilmoqchiman") == "Uzbek"
    assert detect_lang("How much is the course?") == "English"
    assert detect_lang("👍") is None
    assert "Russian" in language_hint([{"role": "user", "content": "Привет"}])


def test_sales_helpers_and_echo_twin(client):
    from app import aimanager, engine
    from app.models import Message
    from app.services import conversation_lang
    assert conversation_lang(["Narxi qancha?", "🛒 Заказать", "[🛒 Заказать]"]) == "Uzbek"
    assert conversation_lang(["Сколько стоит?", "Ali 928415552"]) == "Russian"
    assert aimanager.clean_fields({"name": "Ali", "phone": "92 841 55 52", "email": "A@B.TJ"}) == \
        {"name": "Ali", "phone": "92 841 55 52", "email": "a@b.tj"}
    assert aimanager.clean_fields({"name": "null", "phone": "12", "email": "x"}) == {}

    engine.ECHO_WAIT_SECONDS = 0
    with SessionLocal() as db:
        acc = db.get(engine.IGAccount, S["acc"])
        c = engine.get_contact(db, acc, "twin-user")
        engine.record_message(db, acc.id, c, "out", "Python kursi 1200 TJS turadi.  🛍 Python", "ai")
        cid = c.id
    echo = lambda mid, msg: {"object": "instagram", "entry": [{"id": IG_ID, "time": 1, "messaging": [  # noqa: E731
        {"sender": {"id": IG_ID}, "recipient": {"id": "twin-user"}, "timestamp": 1, "message": {"mid": mid, "is_echo": True, **msg}}]}]}
    hook(client, echo("tw-1", {"text": "Python kursi 1200 TJS turadi."}))
    hook(client, echo("tw-2", {"attachments": [{"type": "template", "payload": {}}]}))
    with SessionLocal() as db:
        rows = db.query(Message).filter_by(contact_id=cid).all()
        assert [(m.source, m.ext_id != "") for m in rows] == [("ai", True)]


def test_profile_avatar(client):
    me = client.get("/api/me").json()["user"]
    assert me["avatar_url"] == "" and "google" in me and me["created_at"]
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    up = client.post("/api/uploads", files={"file": ("a.png", png, "image/png")}, headers=H).json()
    u = client.patch("/api/me", json={"avatar": up["image"]}, headers=H).json()["user"]
    assert u["avatar_url"] == f"/uploads/{up['image']}"
    assert client.get(u["avatar_url"]).status_code == 200
    assert client.patch("/api/me", json={"avatar": "../app.db"}, headers=H).json()["error"] == "bad_image"
    assert client.patch("/api/me", json={"avatar": "999999-x.png"}, headers=H).json()["error"] == "bad_image"
    u = client.patch("/api/me", json={"avatar": ""}, headers=H).json()["user"]
    assert u["avatar_url"] == "" and client.get(f"/uploads/{up['image']}").status_code == 404


def test_team_overview(client):
    d = client.get("/api/team").json()
    assert d["owner"]["email"] and {"assigned", "open", "won", "overdue", "tasks"} <= set(d["owner"])
    assert isinstance(d["unassigned"], int)
    for m in d["members"]:
        assert {"assigned", "open", "won", "overdue"} <= set(m)


def test_accounts_overview(client):
    d = client.get("/api/accounts/overview").json()
    assert d["used"] == len(d["items"]) >= 1 and d["limit"] >= 1
    a = d["items"][0]
    assert {"contacts", "flows_active", "sent_7d", "inbound_7d", "last_event_at", "token_days", "ai", "telegram"} <= set(a)


def test_products_stats_and_reorder(client):
    acc = S["acc"]
    a = client.post("/api/products", json={"account_id": acc, "name": "Alfa", "price": "10"}, headers=H).json()
    b = client.post("/api/products", json={"account_id": acc, "name": "Beta", "price": "20"}, headers=H).json()
    from app.engine import log_event
    from app.models import IGAccount
    with SessionLocal() as db:
        ac = db.get(IGAccount, acc)
        log_event(db, ac, None, "ai_reply", "narx?", "Mana  🛍 Alfa, Beta")
        log_event(db, ac, None, "click", "[🛒 Alfa]", "Alfa")
    items = {p["name"]: p for p in client.get(f"/api/products?account_id={acc}").json()["items"]}
    assert items["Alfa"]["shown_30d"] >= 1 and items["Alfa"]["orders_30d"] >= 1 and items["Beta"]["shown_30d"] >= 1
    assert client.post("/api/products/reorder", json={"account_id": acc, "ids": [b["id"], a["id"]]}, headers=H).json()["ok"]
    names = [p["name"] for p in client.get(f"/api/products?account_id={acc}").json()["items"]]
    assert names.index("Beta") < names.index("Alfa")
    client.delete(f"/api/products/{a['id']}", headers=H)
    client.delete(f"/api/products/{b['id']}", headers=H)


def test_product_image_from_post(client, monkeypatch):
    acc = S["acc"]
    jpg = b"\xff\xd8\xff\xe0" + b"0" * 100
    seen = {}
    monkeypatch.setattr(ig, "get_media", lambda token, mid: {
        "id": mid, "media_type": "CAROUSEL_ALBUM", "caption": "Yangi sumka #moda",
        "children": {"data": [{"media_type": "VIDEO", "thumbnail_url": "https://scontent.cdninstagram.com/v.jpg"}]}})

    def fake_fetch(url, limit=0):
        seen["url"] = url
        return jpg
    monkeypatch.setattr(ig, "fetch_image", fake_fetch)
    r = client.post("/api/products/from-post", json={"account_id": acc, "media_id": "1789"}, headers=H).json()
    assert seen["url"].endswith("/v.jpg") and r["image"].endswith(".jpg") and r["caption"] == "Yangi sumka #moda"
    assert client.get(f"/uploads/{r['image']}").content == jpg
    assert client.post("/api/products/from-post", json={"account_id": acc, "media_id": "../x"}, headers=H).status_code == 400
    monkeypatch.setattr(ig, "fetch_image", lambda url, limit=0: None)
    assert client.post("/api/products/from-post", json={"account_id": acc, "media_id": "1789"}, headers=H).json()["error"] == "post_image"


def test_ig_disconnect_alert_and_mobile_oauth(client, monkeypatch):
    import httpx
    from urllib.parse import parse_qs, urlparse
    from app import health, services
    acc = S["acc"]
    mails = []
    monkeypatch.setattr(services, "smtp_config", lambda db: {"host": "x", "port": 465, "user": "", "password": "", "from": "a@b"})
    monkeypatch.setattr(services, "send_email", lambda cfg, to, subj, text, html=None: mails.append((to, subj, html)))
    ig.pop_dead_tokens()
    # Graph 190 xatosi -> token "o'lik" ro'yxatiga tushadi
    resp = httpx.Response(400, json={"error": {"code": 190, "message": "Error validating access token: session invalidated"}},
                          request=httpx.Request("GET", "https://graph.instagram.com/me?access_token=tok"))
    with pytest.raises(ig.IGTokenError):
        ig._json(resp)
    assert health.check_dead_tokens() == 1
    assert mails and mails[0][0] == "a@b.tj" and "Instagram @" in mails[0][1] and "/app/accounts?reconnect=1" in mails[0][2]
    with pytest.raises(ig.IGTokenError):
        ig._json(resp)
    assert health.check_dead_tokens() == 0 and len(mails) == 1  # faqat bir marta
    a = next(x for x in client.get("/api/me").json()["accounts"] if x["id"] == acc)
    assert a["disconnected"] is True

    # Telefonda: callback boshqa brauzerda (sessiyasiz) ochiladi — imzolangan state bilan baribir ulanadi
    loc = client.get("/instagram/connect", follow_redirects=False).headers["location"]
    state = parse_qs(urlparse(loc).query)["state"][0]
    monkeypatch.setattr(ig, "exchange_code", lambda code: {"access_token": "short", "user_id": IG_ID})
    monkeypatch.setattr(ig, "get_long_lived_token", lambda t: ("tok", 5184000))
    monkeypatch.setattr(ig, "get_me", lambda t: {"user_id": IG_ID, "username": "dokon", "name": "Dokon"})
    other = TestClient(app)  # cookie'siz "boshqa brauzer"
    r = other.get(f"/instagram/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 200 and "@dokon" in r.text
    assert other.get(f"/instagram/callback?code=abc&state={state}", follow_redirects=False).status_code == 303  # bir martalik
    assert other.get("/instagram/callback?code=abc&state=forged", follow_redirects=False).status_code == 303
    a = next(x for x in client.get("/api/me").json()["accounts"] if x["id"] == acc)
    assert a["disconnected"] is False
    # o'z brauzerida — odatdagidek redirect
    loc = client.get("/instagram/connect", follow_redirects=False).headers["location"]
    state = parse_qs(urlparse(loc).query)["state"][0]
    r = client.get(f"/instagram/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 303 and "connected=dokon" in r.headers["location"]


def test_product_card_translated_to_customer_lang(client, monkeypatch):
    import json as _json
    from app import catalog, services
    from app.models import Product
    acc = S["acc"]
    monkeypatch.setattr(catalog, "prewarm", lambda pid: None)
    calls = []

    def fake_ai(db, system, text, json_mode=False, max_tokens=0):
        calls.append(system)
        src = _json.loads(text)
        return _json.dumps({"name": "Qizil sumka", "price": src["price"], "description": "Charm, 3 rang"}), None
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(services, "ai_complete", fake_ai)
    pid = client.post("/api/products", json={"account_id": acc, "name": "Красная сумка", "price": "250 сом",
                                             "description": "Натуральная кожа, 3 цвета"}, headers=H).json()["id"]
    with SessionLocal() as db:
        p = db.get(Product, pid)
        a = db.get(IGAccount, acc)
        el = catalog.product_cards(a, [p], "uz", db)["attachment"]["payload"]["elements"][0]
        assert el["title"] == "Qizil sumka" and el["subtitle"] == "250 сом · Charm, 3 rang" and "Uzbek" in calls[0]
        catalog.product_cards(a, [p], "uz", db)
        assert len(calls) == 1  # keshdan
        el = catalog.product_cards(a, [p], "ru", db)["attachment"]["payload"]["elements"][0]
        assert el["title"] == "Красная сумка" and len(calls) == 1  # asl tilda — tarjima kerak emas
    client.put(f"/api/products/{pid}", json={"description": "Натуральная кожа, 5 цветов"}, headers=H)
    with SessionLocal() as db:
        catalog.product_cards(db.get(IGAccount, acc), [db.get(Product, pid)], "uz", db)
        assert len(calls) == 2  # tahrirlangach — qayta tarjima
    monkeypatch.setattr(services, "ai_complete", lambda *a, **k: (None, "down"))
    with SessionLocal() as db:
        el = catalog.product_cards(db.get(IGAccount, acc), [db.get(Product, pid)], "en", db)["attachment"]["payload"]["elements"][0]
        assert el["title"] == "Красная сумка"  # AI ishlamasa — asl matn
    client.delete(f"/api/products/{pid}", headers=H)


def test_inbox_tabs_and_quick_replies(client):
    acc = S["acc"]
    d = client.get(f"/api/inbox?account_id={acc}&tab=unread").json()
    assert set(d["counts"]) == {"all", "unread", "mine", "human"} and d["counts"]["all"] >= d["counts"]["unread"]
    assert all(c["unread"] > 0 for c in d["items"])
    assert all(c["bot_paused"] for c in client.get(f"/api/inbox?account_id={acc}&tab=human").json()["items"])
    r = client.put(f"/api/accounts/{acc}/quick-replies", json={"items": [
        {"title": "Narx", "text": "Narxlar katalogda"}, {"title": "", "text": "Salom!"}, {"title": "bo'sh", "text": ""}]}, headers=H).json()
    assert [x["title"] for x in r["items"]] == ["Narx", "Salom!"]
    assert client.get(f"/api/accounts/{acc}/quick-replies").json()["items"][0]["text"] == "Narxlar katalogda"


def test_contact_avatars(client, monkeypatch):
    from app import engine
    from app import instagram as ig_mod
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
    assert ig_mod.fetch_image("https://evil.example.com/a.png") is None
    assert ig_mod.fetch_image("http://scontent.cdninstagram.com/a.png") is None
    monkeypatch.setattr(ig_mod, "get_user_profile", lambda t, igsid: {
        "username": "rasmli", "name": "Rasmli Mijoz", "profile_pic": "https://scontent.cdninstagram.com/p.jpg"})
    monkeypatch.setattr(ig_mod, "fetch_image", lambda url: png)
    engine._avatar_runs.clear()
    with SessionLocal() as db:
        c = engine.get_contact(db, db.get(IGAccount, S["acc"]), "avatar-user")
        c.last_message_at = utcnow()
        c.avatar_at = None
        db.commit()
        cid = c.id
    assert engine.refresh_avatars(S["acc"]) >= 1
    assert engine.refresh_avatars(S["acc"]) == 0  # 60 soniyada bir marta
    with SessionLocal() as db:
        c = db.get(Contact, cid)
        assert c.avatar.endswith(".png") and c.name == "Rasmli Mijoz"
    url = client.get(f"/api/inbox/{cid}").json()["contact"]["avatar_url"]
    assert url.startswith("/uploads/c") and client.get(url).status_code == 200


def test_home_overview(client):
    d = client.get(f"/api/home?account_id={S['acc']}").json()
    assert set(d["kpi"]) == {"in_24h", "out_24h", "contacts_7d", "leads_7d"} and all(len(v) == 2 for v in d["kpi"].values())
    assert {"unread", "closing", "overdue", "unassigned", "human"} <= set(d["attention"])
    assert set(d["sources_7d"]) == {"flow", "ai", "agent", "app", "broadcast"} and len(d["recent"]) <= 6


def test_onboarding_wizard(client):
    plans = client.get("/api/public/plans").json()
    assert {p["key"] for p in plans["plans"]} >= {"pro", "creator", "business"} and plans["trial_days"] == 14
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c2:
        r = c2.post("/api/auth/register", json={"email": "onb@x.tj", "password": "12345678", "name": "Onb"}, headers=H)
        assert r.json()["user"]["onboarding"] == {"pending": True}
        # eski foydalanuvchi (ustun bo'sh) — sehrgar ko'rsatilmaydi
        from app.main import onboarding_of
        from app.models import User
        assert onboarding_of(User(email="old@x.tj", onboarding_json="")) is None
        u = c2.patch("/api/me", json={"onboarding": {"biz": "courses", "goals": ["leads", "bad"], "about": "Kurslar"}},
                     headers=H).json()["user"]
        assert u["onboarding"] == {"pending": True, "biz": "courses", "goals": ["leads"], "about": "Kurslar"}
        assert c2.patch("/api/me", json={"onboarding": {"biz": "nope"}}, headers=H).json()["user"]["onboarding"]["biz"] == "courses"
        u = c2.patch("/api/me", json={"onboarding": {"done": True}}, headers=H).json()["user"]
        assert u["onboarding"]["pending"] is False
        # Instagram ulash: sehrgardan kelsa — qaytish manzili eslab qolinadi
        r = c2.get("/instagram/connect?next=welcome", follow_redirects=False)
        assert r.status_code in (302, 303)



def test_daily_report(client, monkeypatch):
    from app import reports, services
    from app.db import SessionLocal
    from app.models import IGAccount, User
    sent = []
    monkeypatch.setattr(services, "send_email", lambda cfg, to, subj, text, html=None: sent.append((to, subj, html)))
    with SessionLocal() as db:
        acc = db.scalars(__import__("sqlalchemy").select(IGAccount)).first()
        uid = acc.user_id
        u = db.get(User, uid)
        u.email_verified, u.daily_report, u.report_sent_at = True, True, None
        db.commit()
        data = reports.build_report(db, u)
        assert set(data["total"]) == {"in", "auto", "ai", "contacts", "leads"}
    assert reports.run_daily(force_user_id=uid) == 1
    to, subj, html = sent[-1]
    assert "📊" in subj and "ChatFlow" in html and "/email/unsubscribe?token=" in html
    token = html.split("/email/unsubscribe?token=")[1].split('"')[0]
    # vaqt: soat 4 UTC dan oldin yuborilmaydi, bugun yuborilgan bo'lsa qayta yo'q
    from datetime import datetime
    assert not reports.due(User(report_sent_at=None), datetime(2026, 1, 2, 3, 0))
    assert reports.due(User(report_sent_at=datetime(2026, 1, 1, 9)), datetime(2026, 1, 2, 5, 0))
    assert not reports.due(User(report_sent_at=datetime(2026, 1, 2, 4, 30)), datetime(2026, 1, 2, 9, 0))
    r = client.get(f"/email/unsubscribe?token={token}")
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.get(User, uid).daily_report is False
    assert "invalid" in client.get("/email/unsubscribe?token=bad").text


def test_admin_delete_user(client):
    from app.db import SessionLocal
    from app.models import Contact, IGAccount, Message, User
    from app.security import encrypt, hash_password
    with SessionLocal() as db:
        u = User(email="gone@x.tj", password_hash=hash_password("12345678"))
        db.add(u)
        db.flush()
        m = User(email="seller@x.tj", password_hash="x", owner_id=u.id)
        acc = IGAccount(user_id=u.id, ig_user_id="del-1", username="gone_shop", access_token_enc=encrypt("t"))
        db.add_all([m, acc])
        db.flush()
        c = Contact(account_id=acc.id, igsid="del-c1", username="cust")
        db.add(c)
        db.flush()
        db.add(Message(account_id=acc.id, contact_id=c.id, direction="in", text="salom"))
        db.commit()
        uid, mid, aid = u.id, m.id, acc.id
    _login(client, "boss@chatflow.tj")
    me = client.get("/api/me").json()["user"]
    assert client.post(f"/api/admin/users/{me['id']}/delete", json={"confirm": me["email"]}, headers=H).json()["error"] == "self"
    assert client.post(f"/api/admin/users/{uid}/delete", json={"confirm": "wrong@x.tj"}, headers=H).json()["error"] == "confirm_mismatch"
    r = client.post(f"/api/admin/users/{uid}/delete", json={"confirm": "GONE@x.tj "}, headers=H).json()
    assert r == {"ok": True, "accounts": 1, "members": 1}
    with SessionLocal() as db:
        assert db.get(User, uid) is None and db.get(User, mid) is None and db.get(IGAccount, aid) is None
        assert db.scalar(__import__("sqlalchemy").select(Contact).where(Contact.igsid == "del-c1")) is None
    assert client.get(f"/api/admin/users/{uid}").status_code == 404


def test_mcp_server(client):
    from datetime import timedelta
    from app.db import SessionLocal
    from app.models import Contact, IGAccount, User, utcnow
    from app.security import encrypt, hash_password
    with SessionLocal() as db:
        u = User(email="mcp@x.tj", password_hash=hash_password("12345678"), plan="business",
                 plan_expires_at=utcnow() + timedelta(days=30), email_verified=True)
        db.add(u)
        db.flush()
        acc = IGAccount(user_id=u.id, ig_user_id="mcp-1", username="mcp_shop", access_token_enc=encrypt("t"))
        db.add(acc)
        db.flush()
        c = Contact(account_id=acc.id, igsid="mcp-c1", username="madina", last_inbound_at=utcnow(),
                    last_message_at=utcnow(), last_message_preview="цена?")
        c.fields = {"phone": "+992900000000"}
        db.add(c)
        db.commit()
        cid = c.id
    _login(client, "mcp@x.tj")
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    ro = client.post("/api/tokens", json={"name": "Claude", "scope": "read"}, headers=H).json()
    rw = client.post("/api/tokens", json={"name": "Claude RW", "scope": "write"}, headers=H).json()
    assert ro["token"].startswith("cf_") and ro["prefix"] == ro["token"][:10]
    listed = client.get("/api/tokens").json()
    assert len(listed["items"]) == 2 and "token" not in listed["items"][0] and listed["mcp_url"].endswith("/mcp")

    def rpc(token, method, params=None, rid=1):
        r = client.post("/mcp", json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}},
                        headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text
        return r.json()

    def call(token, name, **args):
        res = rpc(token, "tools/call", {"name": name, "arguments": args})["result"]
        return res["isError"], (json.loads(res["content"][0]["text"]) if not res["isError"] else res["content"][0]["text"])

    init = rpc(ro["token"], "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "test", "version": "1"}})["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "ChatFlow"
    note = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                       headers={"Authorization": f"Bearer {ro['token']}"})
    assert note.status_code == 202
    ro_tools = {t["name"] for t in rpc(ro["token"], "tools/list")["result"]["tools"]}
    rw_tools = {t["name"] for t in rpc(rw["token"], "tools/list")["result"]["tools"]}
    assert "send_message" not in ro_tools and {"send_message", "create_flow", "list_contacts"} <= rw_tools

    bad, data = call(ro["token"], "list_accounts")
    assert not bad and data["accounts"][0]["username"] == "mcp_shop"
    bad, data = call(ro["token"], "get_overview")
    assert not bad and data["account"] == "@mcp_shop" and "kpi" in data
    bad, data = call(ro["token"], "list_contacts", list="leads")
    assert not bad and data["contacts"][0]["phone"] == "+992900000000"
    bad, data = call(ro["token"], "get_daily_stats", days=7)
    assert not bad and len(data["sent"]) == 7
    bad, msg = call(ro["token"], "send_message", contact_id=cid, text="Salom")
    assert bad and "read-only" in msg
    bad, msg = call(ro["token"], "get_conversation", contact_id=999999)
    assert bad and "Not found" in msg
    bad, msg = call(ro["token"], "get_conversation", contact_id=cid, nope=1)
    assert bad and "Unknown arguments" in msg

    stages = call(rw["token"], "get_crm_stages")[1]["stages"]
    bad, data = call(rw["token"], "update_contact", contact_id=cid, stage=stages[1]["name"], deal_value=320, add_tags=["vip"])
    assert not bad and data["contact"]["stage"] == stages[1]["id"] and data["contact"]["tags"] == ["vip"]
    bad, msg = call(rw["token"], "update_contact", contact_id=cid, stage="yo'q-bosqich")
    assert bad and "Unknown CRM stage" in msg
    assert not call(rw["token"], "add_note", contact_id=cid, text="Qo'ng'iroq qilish", remind_at="2030-01-01T09:00:00Z")[0]
    assert call(rw["token"], "list_tasks")[1]["items"][0]["text"] == "Qo'ng'iroq qilish"
    calls.clear()
    bad, data = call(rw["token"], "send_message", contact_id=cid, text="Assalomu alaykum!")
    assert not bad and calls == [("dm", "mcp-c1", {"text": "Assalomu alaykum!"})]
    conv = call(rw["token"], "get_conversation", contact_id=cid)[1]
    assert conv["messages"][-1]["text"] == "Assalomu alaykum!" and conv["bot_paused"]

    # boshqa ish maydonining kontakti ko'rinmaydi; kalit o'chirilgach ishlamaydi
    bad, msg = call(rw["token"], "get_conversation", contact_id=S["contact"])
    assert bad and "Not found" in msg
    client.delete(f"/api/tokens/{ro['id']}", headers=H)
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                       headers={"Authorization": f"Bearer {ro['token']}"}).status_code == 401
    assert client.get("/mcp").status_code == 405


def test_telegram_channel(client, monkeypatch):
    """Telegram kanali: mijoz botga yozadi -> AI javob, tugmalar, Business ulanish, rassilka (24 soatsiz)."""
    from app import catalog, services
    from app.channels import send
    from app.config import settings
    from app.engine import broadcast_window
    from app.models import IGAccount, Message, Product, TgCallback
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    sent = []

    def fake_tg(token, method, **p):
        sent.append((method, p))
        if method == "getMe":
            return {"id": 42, "is_bot": True, "username": "shop_help_bot", "first_name": "Shop"}
        return {"message_id": len(sent)}
    monkeypatch.setattr(services, "_tg", fake_tg)
    assert client.post(f"/api/accounts/{acc}/tg-channel", json={"bot_token": "1:X"}, headers=H).json()["error"] == "tg_https"
    monkeypatch.setattr(settings, "APP_URL", "https://insta.test")
    assert client.post(f"/api/accounts/{acc}/tg-channel", json={"bot_token": "bad"}, headers=H).json()["error"] == "tg_invalid"
    r = client.post(f"/api/accounts/{acc}/tg-channel", json={"bot_token": "42:SECRET"}, headers=H).json()
    assert r["tg_channel"]["connected"] and r["tg_channel"]["bot"] == "shop_help_bot"
    hook_call = next(p for m, p in sent if m == "setWebhook")
    assert hook_call["url"] == f"https://insta.test/tgc/{acc}" and "business_message" in hook_call["allowed_updates"]
    secret = hook_call["secret_token"]

    def upd(update, s=None):
        return client.post(f"/tgc/{acc}", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": s or secret})

    def private(mid, text, frm):
        return {"message_id": mid, "from": frm, "chat": {"id": frm["id"], "type": "private"}, "text": text}

    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(services, "ai_chat_json",
                        lambda db, s, h, **k: (json.dumps({"reply": "Салом! Чӣ лозим?"}), None))
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True}, headers=H)
    user = {"id": 5001, "is_bot": False, "first_name": "Али", "username": "ali_tj"}
    sent.clear()
    upd({"update_id": 1, "message": private(7, "Салом, нарх чанд?", user)}, s="wrong")
    assert not [m for m, _ in sent if m == "sendMessage"]  # noto'g'ri secret — e'tiborsiz
    upd({"update_id": 1, "message": private(7, "Салом, нарх чанд?", user)})
    reply = next(p for m, p in sent if m == "sendMessage")
    assert reply["chat_id"] == "5001" and reply["text"] == "Салом! Чӣ лозим?"
    upd({"update_id": 2, "message": private(7, "Салом, нарх чанд?", user)})  # takror — ikkinchi javob yo'q
    assert len([m for m, _ in sent if m == "sendMessage"]) == 1
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(account_id=acc, igsid="tg:5001").one()
        assert c.username == "ali_tj" and c.name == "Али" and c.channel == "tg" and c.can_message()
        cid = c.id
        texts = [(m.direction, m.text) for m in db.query(Message).filter_by(contact_id=cid).order_by(Message.id)]
        assert texts == [("in", "Салом, нарх чанд?"), ("out", "Салом! Чӣ лозим?")]
        c.last_inbound_at = utcnow() - timedelta(days=10)  # Instagram bo'lsa oyna yopiq bo'lardi
        db.commit()
        assert cid in {x.id for x in broadcast_window(db, acc)}
    assert client.get(f"/api/inbox/{cid}", headers=H).json()["contact"]["channel"] == "tg"

    # operator paneldan yozadi -> Telegram'ga
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)
    sent.clear()
    client.post(f"/api/inbox/{cid}/send", json={"text": "Ҳозир нарх мефиристам", "pause": False}, headers=H)
    assert sent[-1] == ("sendMessage", {"chat_id": "5001", "text": "Ҳозир нарх мефиристам"})

    # mahsulot kartochkasi + uzun payload
    with SessionLocal() as db:
        a, c = db.get(IGAccount, acc), db.get(Contact, cid)
        p = db.query(Product).filter_by(account_id=acc).first()
        sent.clear()
        send(db, a, c, catalog.product_cards(a, [p]))
        method, params = sent[-1]
        assert "Cyberlab" in (params.get("caption") or params.get("text") or "")
        kb = params["reply_markup"]["inline_keyboard"]
        assert kb[0][0]["callback_data"] == f"O:{p.id}" and kb[1][0]["url"] == "https://cyberlab.tj"
        long = "F:1:" + "n" * 70 + ":b1"
        send(db, a, c, {"text": "?", "quick_replies": [{"content_type": "text", "title": "Ha", "payload": long}]})
        key = sent[-1][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        assert len(key) <= 64 and db.get(TgCallback, key).payload == long
        pid = p.id
    # tugma bosildi -> buyurtma
    sent.clear()
    upd({"update_id": 3, "callback_query": {"id": "cb1", "from": user, "data": f"O:{pid}", "message": {
        "message_id": 9, "chat": {"id": 5001, "type": "private"},
        "reply_markup": {"inline_keyboard": [[{"text": "🛒 Buyurtma", "callback_data": f"O:{pid}"}]]}}}})
    assert sent[0][0] == "answerCallbackQuery" and any(m == "sendMessage" for m, _ in sent[1:])
    with SessionLocal() as db:
        assert db.get(Contact, cid).fields["product"] == "Cyberlab"

    # AI: mahsulot ma'lumoti bitta to'liq xabarda; telefon so'ralsa — «Raqamni yuborish» tugmasi
    answers = iter([{"reply": f"Mana kurs [[product:{pid}]]"},
                    {"reply": "Ismingiz va telefon raqamingizni yuboring"},
                    {"reply": "Rahmat!", "fields": {"name": "Vali"}}])
    monkeypatch.setattr(services, "ai_chat_json", lambda db, s, h, **k: (json.dumps(next(answers)), None))
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True}, headers=H)
    new_user = {"id": 5002, "is_bot": False, "first_name": "Vali"}
    sent.clear()
    upd({"update_id": 10, "message": private(1, "kurslar?", new_user)})
    outs = [p for m, p in sent if m in ("sendMessage", "sendPhoto")]
    assert len(outs) == 1
    body = outs[0].get("caption") or outs[0]["text"]
    assert body.startswith("Mana kurs") and "Cyberlab" in body and "Telegram bot, 7 kun" in body
    assert outs[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"O:{pid}"
    sent.clear()
    upd({"update_id": 11, "message": private(2, "olaman", new_user)})
    kb = next(p for m, p in sent if m == "sendMessage")["reply_markup"]
    assert kb["keyboard"][0][0]["request_contact"] is True
    sent.clear()
    upd({"update_id": 12, "message": {"message_id": 3, "from": new_user, "chat": {"id": 5002, "type": "private"},
                                      "contact": {"phone_number": "992981234567", "first_name": "Vali", "user_id": 5002}}})
    assert next(p for m, p in sent if m == "sendMessage" and p["chat_id"] == "5002")["reply_markup"] == {"remove_keyboard": True}
    with SessionLocal() as db:
        c3 = db.query(Contact).filter_by(account_id=acc, igsid="tg:5002").one()
        assert c3.fields["phone"] == "992981234567" and c3.stage
    monkeypatch.setattr(services, "ai_chat_json",
                        lambda db, s, h, **k: (json.dumps({"reply": "Салом! Чӣ лозим?"}), None))
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)

    # Telegram Business: egasi botni shaxsiy akkauntiga uladi
    owner = {"id": 9000, "is_bot": False, "first_name": "Owner"}
    upd({"update_id": 4, "business_connection": {"id": "BC1", "user": owner, "user_chat_id": 9000, "date": 1,
                                                 "rights": {"can_reply": True}, "is_enabled": True}})
    ch = client.get(f"/api/accounts/{acc}/integrations", headers=H).json()["tg_channel"]
    assert ch["business"]["connected"] and ch["business"]["name"] == "Owner"
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True}, headers=H)
    cust = {"id": 6002, "is_bot": False, "first_name": "Нигина"}

    def biz(mid, text, frm):
        return {"business_connection_id": "BC1", **private(mid, text, frm), "chat": {"id": 6002, "type": "private"}}
    sent.clear()
    upd({"update_id": 5, "business_message": biz(1, "Ассалом", cust)})
    reply = next(p for m, p in sent if m == "sendMessage")
    assert reply["business_connection_id"] == "BC1" and reply["chat_id"] == "6002"
    # egasi o'zi yozdi -> bot jim turadi
    upd({"update_id": 6, "business_message": biz(2, "Ман худам ҷавоб медиҳам", owner)})
    sent.clear()
    upd({"update_id": 7, "business_message": biz(3, "Хуб", cust)})
    assert not [m for m, _ in sent if m == "sendMessage"]
    with SessionLocal() as db:
        c2 = db.query(Contact).filter_by(account_id=acc, igsid="tg:b:6002").one()
        assert c2.bot_paused() and [m.source for m in db.query(Message).filter_by(contact_id=c2.id)].count("app") == 1

    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)
    r = client.delete(f"/api/accounts/{acc}/tg-channel", headers=H).json()
    assert not r["tg_channel"]["connected"] and sent[-1][0] == "deleteWebhook"


def test_health_module_not_shadowed():
    """/health endpointi health modulini yopib qo'ymasin (fon tekshiruvi ishlashi uchun)."""
    from app import main
    assert hasattr(main.health, "check_dead_tokens") and hasattr(main.health, "check_connections")


def test_telegram_flows_and_broadcast_channel(client, monkeypatch):
    """Ssenariy kanali: Telegram /start triggeri, kanalga obuna sharti, IG ssenariysi Telegram'da ishlamaydi."""
    from app import services
    from app.config import settings
    from app.models import Broadcast
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    sent, member = [], {"status": "left"}

    def fake_tg(token, method, **p):
        sent.append((method, p))
        if method == "getMe":
            return {"id": 44, "username": "flow_bot", "first_name": "F"}
        if method == "getChatMember":
            return dict(member)
        return {"message_id": len(sent)}
    monkeypatch.setattr(services, "_tg", fake_tg)
    monkeypatch.setattr(settings, "APP_URL", "https://insta.test")
    client.post(f"/api/accounts/{acc}/tg-channel", json={"bot_token": "44:F"}, headers=H)
    secret = next(p for m, p in sent if m == "setWebhook")["secret_token"]
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)

    def upd(i, text, uid=8001):
        u = {"id": uid, "is_bot": False, "first_name": "Tg"}
        client.post(f"/tgc/{acc}", json={"update_id": i, "message": {"message_id": i, "from": u,
                    "chat": {"id": uid, "type": "private"}, "text": text}},
                    headers={"X-Telegram-Bot-Api-Secret-Token": secret})

    # bo'sh Telegram ssenariysi: /start triggeri
    f = client.post("/api/flows", json={"account_id": acc, "channel": "tg"}, headers=H).json()
    assert f["channel"] == "tg" and f["trigger"]["kind"] == "tg_start"
    assert client.post("/api/flows", json={"account_id": acc, "channel": "x"}, headers=H).json()["error"] == "bad_channel"
    # IG'ga xos trigger va shart Telegram ssenariysida — xato
    full = client.get(f"/api/flows/{f['id']}", headers=H).json()
    g = full["graph"]
    g["nodes"][0]["data"]["kind"] = "comment"
    errs = {e["code"] for e in client.put(f"/api/flows/{f['id']}", json={"graph": g}, headers=H).json()["errors"]}
    assert "trigger_channel" in errs

    # shablon: kanalga obuna uchun sovg'a
    tpl = {t["key"]: t for t in client.get("/api/templates").json()["items"]}
    assert tpl["tg_sub"]["channel"] == "tg" and tpl["price"]["channel"] == "ig"
    sf = client.post("/api/flows", json={"account_id": acc, "template": "tg_sub", "channel": "tg"}, headers=H).json()
    g = client.get(f"/api/flows/{sf['id']}", headers=H).json()["graph"]
    cond = next(n for n in g["nodes"] if n["type"] == "condition")
    cond["data"]["tg_chat"] = "bad chat!"
    errs = {e["code"] for e in client.put(f"/api/flows/{sf['id']}", json={"graph": g}, headers=H).json()["errors"]}
    assert "condition_tg_chat" in errs
    cond["data"]["tg_chat"] = "https://t.me/my_channel"
    r = client.put(f"/api/flows/{sf['id']}", json={"graph": g, "active": True}, headers=H).json()
    assert r["active"] and not r["errors"]

    # /start -> sovg'a ssenariysi; "Obuna bo'ldim" -> getChatMember
    sent.clear()
    upd(1, "/start")
    first = next(p for m, p in sent if m == "sendMessage" and p["chat_id"] == "8001")
    kb = first["reply_markup"]["inline_keyboard"]
    assert kb[0][0]["url"].startswith("https://t.me/") and "callback_data" in kb[1][0]
    check_cb = kb[1][0]["callback_data"]

    def press(i, data):
        client.post(f"/tgc/{acc}", json={"update_id": i, "callback_query": {
            "id": f"cb{i}", "from": {"id": 8001, "is_bot": False, "first_name": "Tg"}, "data": data,
            "message": {"message_id": 1, "chat": {"id": 8001, "type": "private"}}}},
            headers={"X-Telegram-Bot-Api-Secret-Token": secret})
    sent.clear()
    press(2, check_cb)
    gm = next(p for m, p in sent if m == "getChatMember")
    assert gm["chat_id"] == "@my_channel" and gm["user_id"] == 8001
    no_msg = next(p for m, p in sent if m == "sendMessage" and p["chat_id"] == "8001")
    again_cb = no_msg["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    member["status"] = "member"
    sent.clear()
    press(3, again_cb)
    ok_msg = next(p for m, p in sent if m == "sendMessage" and p["chat_id"] == "8001")
    assert ok_msg["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("gift.pdf")

    # Instagram ssenariysi (dm, kalit so'z) Telegram'da ishlamaydi, "all" — ishlaydi
    ig_flow = client.post("/api/flows", json={"account_id": acc, "template": "lead", "channel": "ig"}, headers=H).json()
    assert ig_flow["channel"] == "ig"
    client.put(f"/api/flows/{sf['id']}", json={"active": False}, headers=H)
    client.put(f"/api/flows/{ig_flow['id']}", json={"active": True}, headers=H)
    kw = client.get(f"/api/flows/{ig_flow['id']}", headers=H).json()["graph"]["nodes"][0]["data"]["keywords"].split(",")[0].strip()
    sent.clear()
    upd(4, kw, uid=8002)
    assert not [p for m, p in sent if m == "sendMessage" and p.get("chat_id") == "8002"]
    client.put(f"/api/flows/{ig_flow['id']}", json={"channel": "all"}, headers=H)
    sent.clear()
    upd(5, kw, uid=8002)
    assert [p for m, p in sent if m == "sendMessage" and p.get("chat_id") == "8002"]
    client.put(f"/api/flows/{ig_flow['id']}", json={"active": False}, headers=H)

    # rassilka: Telegram auditoriyasi alohida
    a = client.get(f"/api/broadcasts/audience?account_id={acc}&channel=tg", headers=H).json()
    assert a["channel"] == "tg" and a["eligible"] >= 2 and a["tg_connected"]
    ig_a = client.get(f"/api/broadcasts/audience?account_id={acc}&channel=ig", headers=H).json()
    with SessionLocal() as db:
        ig_ids = {c.igsid for c in db.query(Contact).filter(Contact.account_id == acc)}
    assert ig_a["window"] <= len([x for x in ig_ids if not x.startswith(("tg:", "manual:"))])
    monkeypatch.setattr("app.main.threading.Thread", lambda target, args, daemon: type("T", (), {"start": lambda s: target(*args)})())
    sent.clear()
    r = client.post("/api/broadcasts", json={"account_id": acc, "text": "Yangilik!", "channel": "tg"}, headers=H).json()
    assert r["channel"] == "tg" and r["total"] == a["eligible"]
    with SessionLocal() as db:
        b = db.get(Broadcast, r["id"])
        assert b.sent + b.failed == a["eligible"] and b.sent >= 2  # Business kontakti: ulanish yo'q — xato
    assert all(str(p.get("chat_id", "")).isdigit() for m, p in sent if m == "sendMessage")
    client.delete(f"/api/accounts/{acc}/tg-channel", headers=H)


def test_cargo_module(client, monkeypatch):
    """Kargo: sozlamalar, Excel/CSV import, trek/kod bo'yicha javob, AI kalkulyator va manzil, partiya statusi -> xabar."""
    from app import cargo, services
    from app.config import settings
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    sent = []

    def fake_tg(token, method, **p):
        sent.append((method, p))
        return {"id": 45, "username": "cargo_bot", "first_name": "C"} if method == "getMe" else {"message_id": len(sent)}
    monkeypatch.setattr(services, "_tg", fake_tg)
    monkeypatch.setattr(settings, "APP_URL", "https://insta.test")
    monkeypatch.setattr(cargo, "notify_async", lambda account_id, ids: cargo.notify(account_id, ids))
    client.post(f"/api/accounts/{acc}/tg-channel", json={"bot_token": "45:C"}, headers=H)
    secret = next(p for m, p in sent if m == "setWebhook")["secret_token"]
    for f in client.get(f"/api/flows?account_id={acc}").json()["items"]:
        client.put(f"/api/flows/{f['id']}", json={"active": False}, headers=H)

    # sozlamalar
    bad = client.put("/api/cargo/settings", json={"account_id": acc, "prefix": "ab1"}, headers=H).json()
    assert bad["error"] == "cargo_prefix"
    r = client.put("/api/cargo/settings", json={
        "account_id": acc, "enabled": True, "prefix": "ds", "city": "Душанбе", "currency": "$",
        "address": "广州市白云区 XX路 8号, {code}, 电话 138000",
        "tariffs": [{"name": "Авиа", "per_kg": "9,5", "min_kg": 1, "days": "10–14"},
                    {"name": "Авто", "per_kg": 3, "min_kg": 5, "days": "25–30"}]}, headers=H).json()
    assert r["settings"]["prefix"] == "DS" and r["settings"]["tariffs"][0] == {
        "id": "t1", "name": "Авиа", "per_kg": 9.5, "min_kg": 1.0, "days": "10–14"}
    assert next(a for a in client.get("/api/me", headers=H).json()["accounts"] if a["id"] == acc)["cargo"] is True

    # AI: kalkulyator va manzil teglari (mijoz kodi beriladi)
    replies = iter([{"reply": "Hisob: [[calc:t2:3]]"}, {"reply": "Mana manzil [[cargo_address]]"},
                    {"reply": "Rahmat! [[cargo_address]]", "fields": {"name": "Karim"}},
                    {"reply": "[[cargo_address]]"}])
    seen = {}

    def fake_ai(db, system, h, **k):
        seen["system"] = system
        return json.dumps(next(replies)), None
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(services, "ai_chat_json", fake_ai)
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": True}, headers=H)

    def tg(i, text, uid=9101):
        u = {"id": uid, "is_bot": False, "first_name": "Karim"}
        client.post(f"/tgc/{acc}", json={"update_id": i, "message": {"message_id": i, "from": u,
                    "chat": {"id": uid, "type": "private"}, "text": text}},
                    headers={"X-Telegram-Bot-Api-Secret-Token": secret})

    def last(uid="9101"):
        return [p["text"] for m, p in sent if m == "sendMessage" and p.get("chat_id") == uid][-1]
    tg(1, "Avto bilan 3 kg qancha?")
    assert '[[calc:t1:<kg>]]' not in seen["system"] and 'id "t2": Авто — 3 $/kg, min 5 kg' in seen["system"]
    assert "Авто: 5 kg × 3 $ = 15 $" in last() or "Авто: 5 кг × 3 $ = 15 $" in last()
    tg(2, "Qanday buyurtma qilaman?")  # telefon yo'q — avval ro'yxatdan o'tish
    reg = [p for m, p in sent if m == "sendMessage" and p.get("chat_id") == "9101"][-1]
    assert "DS-" not in reg["text"] and reg["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    tg(21, "Karim +992 90 111 22 33")
    txt = last()
    assert "DS-1001" in txt and "广州市白云区 XX路 8号, DS-1001" in txt and "[[" not in txt
    with SessionLocal() as db:
        karim = db.query(Contact).filter_by(account_id=acc, igsid="tg:9101").one()
        assert karim.fields["cargo_code"] == "DS-1001"
    tg(22, "Qanday ro'yxatdan o'taman?")  # allaqachon ro'yxatdan o'tgan — yangi kod berilmaydi
    txt = last()
    assert "DS-1001" in txt and "DS-1002" not in txt and txt.count("✅") == 1
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)

    # import: 1-qadam (ustunlar), 2-qadam (import)
    csv_data = "Трек номер;Код клиента;Вес кг\nYT1234567890;ds1001;2,3\nJT9876543210;DS-1001;1.8\nSF55555555555;DS-2000;4\n;;\n"
    files = {"file": ("china.csv", csv_data.encode(), "text/csv")}
    pre = client.post("/api/cargo/import", data={"account_id": acc}, files=files, headers=H).json()
    assert pre["columns"] == ["Трек номер", "Код клиента", "Вес кг"] and pre["guess"] == {"track": 0, "code": 1, "weight": 2}
    assert pre["rows"] == 3
    res = client.post("/api/cargo/import", data={"account_id": acc, "mapping": json.dumps(pre["guess"]), "batch": "45",
                                                 "status": "china"}, files=files, headers=H).json()
    assert (res["created"], res["updated"]) == (3, 0) and res["stats"]["china"] == 3
    assert res["batches"][0]["batch"] == "45" and res["batches"][0]["count"] == 3 and res["batches"][0]["weight"] == 8.1
    again = client.post("/api/cargo/import", data={"account_id": acc, "mapping": json.dumps(pre["guess"]), "batch": "45",
                                                   "status": "china"}, files=files, headers=H).json()
    assert (again["created"], again["updated"]) == (0, 3)
    xlsx_bad = client.post("/api/cargo/import", data={"account_id": acc},
                           files={"file": ("a.xlsx", b"PKnotreally", "application/octet-stream")}, headers=H).json()
    assert xlsx_bad["error"] == "bad_file"

    # mijoz trek yoki kod yozadi -> bazadan javob (AI o'chiq bo'lsa ham)
    tg(30, "SF55555555555")  # faqat raqamli trek telefon deb saqlanmasin
    with SessionLocal() as db:
        assert db.query(Contact).filter_by(account_id=acc, igsid="tg:9101").one().fields["phone"] == "+992 90 111 22 33"
    tg(3, "Salom, yukim qayerda? yt1234567890")
    txt = last()
    assert "YT1234567890" in txt and "2.3" in txt and "45" in txt
    tg(4, "DS-1001")
    txt = last()
    assert "YT1234567890" in txt and "JT9876543210" in txt and "SF55555555555" not in txt
    tg(5, "AB12345678XY")  # topilmagan trek
    assert "AB12345678XY" in last()

    # partiya statusi -> egasiga bitta xabar (DS-2000 egasi yo'q — o'tkazib yuboriladi)
    sent.clear()
    r = client.post("/api/cargo/status", json={"account_id": acc, "batch": "45", "status": "arrived"}, headers=H).json()
    assert r["changed"] == 3 and r["stats"]["arrived"] == 3
    msgs = [p["text"] for m, p in sent if m == "sendMessage" and p.get("chat_id") == "9101"]
    assert len(msgs) == 1 and "Душанбе" in msgs[0] and "4.1" in msgs[0]
    sent.clear()
    client.post("/api/cargo/status", json={"account_id": acc, "batch": "45", "status": "arrived"}, headers=H)
    assert not [m for m, _ in sent if m == "sendMessage"]  # o'zgarmadi — qayta xabar yo'q

    items = client.get(f"/api/cargo/parcels?account_id={acc}&q=ds1001", headers=H).json()
    assert items["total"] == 2 and items["items"][0]["contact"]["name"] == "Karim" and items["items"][0]["notified"]
    assert items["client"]["code"] == "DS-1001" and items["client"]["stats"]["arrived"] == 2 and items["client"]["weights"]["arrived"] == 4.1
    part = client.get(f"/api/cargo/parcels?account_id={acc}&q=YT12&offset=0&limit=1", headers=H).json()
    assert part["total"] == 1 and part["client"] is None
    # mijozga hammasini berish (faqat kelganlari)
    r = client.post("/api/cargo/status", json={"account_id": acc, "client_code": "DS-1001", "from_status": "arrived",
                                               "status": "delivered"}, headers=H).json()
    assert r["changed"] == 2 and r["stats"]["delivered"] == 2
    pid = items["items"][0]["id"]
    assert client.delete(f"/api/cargo/parcels/{pid}", headers=H).json()["ok"]
    assert client.get(f"/api/cargo/parcels?account_id={acc}", headers=H).json()["total"] == 2
    client.put("/api/cargo/settings", json={"account_id": acc, "enabled": False}, headers=H)
    client.delete(f"/api/accounts/{acc}/tg-channel", headers=H)


def test_phone_and_big_catalog():
    """Telefon: trek raqamlari va uzun raqamlar telefon emas. Katta katalog: tavsif faqat kerakli mahsulotlarga."""
    from types import SimpleNamespace
    from app import catalog, crm
    assert crm.plausible_phone("+992 90 123 45 67") and crm.plausible_phone("901234567") and crm.plausible_phone("992901234567")
    assert not crm.plausible_phone("438922148811787") and not crm.plausible_phone("YT1234567890") and not crm.plausible_phone("12345")
    small = [SimpleNamespace(id=i, name=f"Kurs {i}", price="10$", description="uzun tavsif") for i in range(5)]
    assert catalog.catalog_text(small).count("uzun tavsif") == 5
    big = [SimpleNamespace(id=i, name=f"Mahsulot{i}", price="10$", description="uzun tavsif") for i in range(40)]
    big.append(SimpleNamespace(id=99, name="Python kursi", price="1200 TJS", description="2 oylik, mentor bilan"))
    txt = catalog.catalog_text(big, "python kurslari haqida ayting")
    assert txt.count("uzun tavsif") == 0 and "Python kursi — 1200 TJS: 2 oylik, mentor bilan" in txt and "[id 7] Mahsulot7 — 10$" in txt


def test_cargo_clients(client, monkeypatch):
    """Kargo mijozlari: eski mijozlarni import, telefon bo'yicha tanish, qo'lda qo'shish, ro'yxat."""
    from app import services
    from app.config import settings
    _login(client, "a@b.tj", "newpass123")
    acc = S["acc"]
    sent = []
    monkeypatch.setattr(services, "_tg", lambda token, method, **p: sent.append((method, p)) or (
        {"id": 46, "username": "cl_bot", "first_name": "C"} if method == "getMe" else {"message_id": 1}))
    monkeypatch.setattr(settings, "APP_URL", "https://insta.test")
    client.post(f"/api/accounts/{acc}/tg-channel", json={"bot_token": "46:C"}, headers=H)
    secret = next(p for m, p in sent if m == "setWebhook")["secret_token"]
    client.put("/api/cargo/settings", json={"account_id": acc, "enabled": True, "prefix": "KG", "address": "Guangzhou {code}"}, headers=H)

    csv_data = "Код;ФИО;Телефон\nKG-0500;Зарина;+992 93 500 00 05\nkg501;Бахром;935000006\n"
    files = {"file": ("old.csv", csv_data.encode(), "text/csv")}
    wrong = client.post("/api/cargo/import", data={"account_id": acc}, files=files, headers=H).json()
    assert wrong["looks_clients"] is True  # mijozlar fayli posilka importiga tashlandi
    bad = client.post("/api/cargo/import", data={"account_id": acc, "mapping": json.dumps({"track": 1, "code": 0})},
                      files=files, headers=H).json()
    assert bad["error"] == "cargo_not_tracks"
    pre = client.post("/api/cargo/import", data={"account_id": acc, "kind": "clients"}, files=files, headers=H).json()
    assert pre["guess"] == {"code": 0, "name": 1, "phone": 2}
    r = client.post("/api/cargo/import", data={"account_id": acc, "kind": "clients", "mapping": json.dumps(pre["guess"])},
                    files=files, headers=H).json()
    assert r["created"] == 2 and r["settings"]["next"] >= 502
    nxt = r["settings"]["next"]
    lst = client.get(f"/api/cargo/clients?account_id={acc}", headers=H).json()
    assert {c["code"] for c in lst["items"]} >= {"KG-0500", "KG-501"}
    assert client.get(f"/api/cargo/clients?account_id={acc}&q=935000006", headers=H).json()["items"][0]["name"] == "Бахром"

    # eski mijoz botga raqamini yuboradi -> kod unga o'tadi (yangi kod berilmaydi)
    client.put(f"/api/accounts/{acc}/integrations", json={"ai_enabled": False}, headers=H)
    u = {"id": 9301, "is_bot": False, "first_name": "Bahrom"}
    client.post(f"/tgc/{acc}", json={"update_id": 1, "message": {"message_id": 1, "from": u, "chat": {"id": 9301, "type": "private"},
                "contact": {"phone_number": "992935000006", "first_name": "Bahrom", "user_id": 9301}}},
                headers={"X-Telegram-Bot-Api-Secret-Token": secret})
    with SessionLocal() as db:
        c = db.query(Contact).filter_by(account_id=acc, igsid="tg:9301").one()
        assert c.fields["cargo_code"] == "KG-501"
        assert not [x for x in db.query(Contact).filter_by(account_id=acc) if x.igsid.startswith("manual:")
                    and x.fields.get("cargo_code") == "KG-501"]

    # begona raqamni qo'lda yozdi (tasdiqlanmagan) -> kod darhol berilmaydi, menejer tasdiqlaydi
    def tg(i, uid, text):
        client.post(f"/tgc/{acc}", json={"update_id": i, "message": {"message_id": i, "chat": {"id": uid, "type": "private"},
                    "from": {"id": uid, "is_bot": False, "first_name": "X"}, "text": text}},
                    headers={"X-Telegram-Bot-Api-Secret-Token": secret})

    def last(uid):
        return [p for m, p in sent if m == "sendMessage" and p.get("chat_id") == str(uid)][-1]
    tg(2, 9302, "Zarina +992 93 500 00 05")
    with SessionLocal() as db:
        z = db.query(Contact).filter_by(account_id=acc, igsid="tg:9302").one()
        assert z.fields.get("cargo_pending") == "KG-0500" and not z.fields.get("cargo_code")
        zid = z.id
    tg(3, 9302, "KG-0500")  # begona kod — posilkalar ko'rsatilmaydi
    assert "🔒" in last(9302)["text"]
    lst = client.get(f"/api/cargo/clients?account_id={acc}", headers=H).json()
    assert lst["pending"] == [{"id": zid, "name": "X", "phone": "+992 93 500 00 05", "channel": "tg", "code": "KG-0500",
                               "owner": "Зарина"}]
    r = client.post(f"/api/cargo/clients/{zid}/confirm", json={"account_id": acc, "ok": True}, headers=H).json()
    assert r["result"] == "KG-0500" and r["pending"] == [] and "KG-0500" in last(9302)["text"]
    with SessionLocal() as db:
        assert db.get(Contact, zid).fields["cargo_code"] == "KG-0500"
    # /start: ro'yxatdan o'tmagan mijozga «Raqamni yuborish» tugmasi
    tg(4, 9303, "/start")
    assert last(9303)["reply_markup"]["keyboard"][0][0]["request_contact"] is True

    # qo'lda qo'shish
    bad = client.post("/api/cargo/clients", json={"account_id": acc, "name": "X", "phone": "12"}, headers=H).json()
    assert bad["error"] == "cargo_client"
    dup = client.post("/api/cargo/clients", json={"account_id": acc, "name": "Y", "phone": "+992935000005"}, headers=H).json()
    assert dup["error"] == "cargo_phone_taken"
    r = client.post("/api/cargo/clients", json={"account_id": acc, "name": "Сино", "phone": "+992 90 777 77 77"}, headers=H).json()
    assert r["code"] == f"KG-{nxt}"
    client.put("/api/cargo/settings", json={"account_id": acc, "enabled": False}, headers=H)
    client.delete(f"/api/accounts/{acc}/tg-channel", headers=H)


def test_claude_prompt_cache_and_cost(monkeypatch):
    """Claude: o'zgarmas qism keshlanadi, oddiy chatda o'ylash o'chiq, narx kesh bilan hisoblanadi."""
    from types import SimpleNamespace
    from app import services
    from app.models import AiUsage
    seen = {}

    class FakeClient:
        def __init__(self, **kw):
            self.messages = self

        def create(self, **params):
            seen.update(params)
            usage = SimpleNamespace(input_tokens=200, output_tokens=100, cache_creation_input_tokens=0,
                                    cache_read_input_tokens=1000)
            return SimpleNamespace(usage=usage, stop_reason="end_turn", content=[SimpleNamespace(type="text", text="ok")])
    monkeypatch.setattr(services.anthropic, "Anthropic", FakeClient)
    with SessionLocal() as db:
        text, err = services._claude(db, "QOIDALAR" + services.CACHE_BREAK + "vazifa", [{"role": "user", "content": "hi"}])
        assert text == "ok" and err is None
        assert seen["system"][0] == {"type": "text", "text": "QOIDALAR", "cache_control": {"type": "ephemeral"}}
        assert seen["system"][1]["text"] == "vazifa" and seen["thinking"] == {"type": "disabled"}
        row = db.query(AiUsage).order_by(AiUsage.id.desc()).first()
        # 200*0.10 + 1000*0.10*0.1 + 100*0.50 = 20 + 10 + 50 = 80 mikro-dollar
        assert row.cost_micro == 80 and row.input_tokens == 1200
        seen.clear()
        services._claude(db, "X", [{"role": "user", "content": "hi"}], task="creative")
        # bir martalik so'rov (kontent): kesh yozilmaydi (1.25x behuda), o'ylash ham o'chiq
        assert seen["thinking"] == {"type": "disabled"} and seen["system"] == [{"type": "text", "text": "X"}]


def test_content_chat_refine_and_limits(client, monkeypatch):
    from app import services
    import app.main as main_mod
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(main_mod, "content_limit", lambda u: None)
    monkeypatch.setattr(main_mod, "chat_limit", lambda u: None)
    monkeypatch.setattr(services, "ai_complete", lambda db, s, t, **k: (json.dumps(
        {"title": "H", "hooks": [{"text": "Birinchi hook", "type": "q", "why": "w"}]}), None))
    d = client.post("/api/content/generate", json={"account_id": acc, "kind": "hooks", "topic": "Sumka"}, headers=H).json()
    seen = {}

    def conv(db, system, history, json_mode=True, max_tokens=1200, task="chat", prefer_backup=False):
        seen["system"], seen["history"] = system, history
        if "Current JSON" in system:
            return json.dumps({"reply": "Qisqartirdim", "data": {"title": "H", "hooks": [{"text": "Qisqa hook"}]}}), None
        return json.dumps({"reply": "Mana g'oya", "action": {"kind": "carousel", "topic": "Yangi yil"}}), None
    monkeypatch.setattr(services, "ai_converse", conv)
    r = client.post("/api/content/chat", json={"account_id": acc, "draft_id": d["id"], "text": "qisqaroq qil"}, headers=H).json()
    assert r["draft"]["data"]["hooks"][0]["text"] == "Qisqa hook" and "Birinchi hook" in seen["system"]
    assert [m["role"] for m in r["messages"]] == ["user", "assistant"] and r["messages"][1]["changed"]
    # erkin suhbat: yangi "chat" qoralama, action qaytadi, generatsiya hisobiga kirmaydi
    used = client.get(f"/api/content?account_id={acc}", headers=H).json()["used_today"]
    c = client.post("/api/content/chat", json={"account_id": acc, "text": "Ertaga nima joylay?"}, headers=H).json()
    assert c["draft"]["kind"] == "chat" and c["messages"][1]["action"] == {"kind": "carousel", "topic": "Yangi yil"}
    assert "only help" in seen["system"]
    lst = client.get(f"/api/content?account_id={acc}", headers=H).json()
    assert lst["used_today"] == used and lst["chat_used"] >= 2
    # tezlik va uzunlik cheklovi
    assert client.post("/api/content/chat", json={"account_id": acc, "draft_id": c["draft"]["id"], "text": "yana"},
                       headers=H).json()["error"] == "too_fast"
    assert client.post("/api/content/chat", json={"account_id": acc, "text": "x" * 1001}, headers=H).json()["error"] == "too_long"
    # kunlik limit
    monkeypatch.setattr(main_mod, "chat_limit", lambda u: 2)
    assert client.post("/api/content/chat", json={"account_id": acc, "text": "salom"}, headers=H).json()["error"] == "chat_limit"
    monkeypatch.setattr(main_mod, "chat_limit", lambda u: 0)
    assert client.post("/api/content/chat", json={"account_id": acc, "text": "salom"}, headers=H).json()["error"] == "plan_locked"
    assert len(client.get(f"/api/content/{c['draft']['id']}/chat", headers=H).json()["messages"]) == 2
    assert client.delete(f"/api/content/{c['draft']['id']}", headers=H).json()["ok"]


def test_content_ask_router(client, monkeypatch):
    from app import services
    import app.main as main_mod
    acc = S["acc"]
    monkeypatch.setattr(services, "ai_available", lambda db: True)
    monkeypatch.setattr(main_mod, "content_limit", lambda u: None)
    monkeypatch.setattr(main_mod, "chat_limit", lambda u: None)
    calls = []

    def conv(db, system, history, json_mode=True, max_tokens=1200, task="chat", prefer_backup=False):
        calls.append(system)
        if "Current JSON" in system:
            return json.dumps({"reply": "Qisqartirdim", "data": {"title": "H", "hooks": [{"text": "Qisqa"}]}}), None
        msg = history[-1]["content"]
        if "hook" in msg:
            return json.dumps({"intent": "hooks", "topic": "sumkalar", "lang": "uz", "reply": "Hook'lar yozyapman"}), None
        if "qisqa" in msg:
            return json.dumps({"intent": "edit", "reply": "ok"}), None
        return json.dumps({"intent": "chat", "reply": "Ertaga karusel joylang"}), None
    monkeypatch.setattr(services, "ai_converse", conv)
    seen = {}

    def gen(db, system, text, **k):
        seen["system"] = system
        return json.dumps({"title": "Sumka", "hooks": [{"text": "Birinchi hook"}]}), None
    monkeypatch.setattr(services, "ai_complete", gen)
    r = client.post("/api/content/ask", json={"account_id": acc, "text": "sumkalar uchun hook yoz"}, headers=H).json()
    th = r["thread"]["id"]
    card = r["messages"][1]
    assert card["draft"]["kind"] == "hooks" and card["draft"]["data"]["hooks"][0]["text"] == "Birinchi hook"
    assert card["draft"]["params"]["thread_id"] == th and "Previous result in this conversation: none" in calls[0]
    import time
    time.sleep(3.1)
    r2 = client.post("/api/content/ask", json={"account_id": acc, "thread_id": th, "text": "qisqaroq qil"}, headers=H).json()
    assert r2["messages"][-1]["changed"] and r2["messages"][-1]["draft"]["data"]["hooks"][0]["text"] == "Qisqa"
    assert "hooks: Sumka" in calls[1]
    time.sleep(3.1)
    r3 = client.post("/api/content/ask", json={"account_id": acc, "thread_id": th, "text": "ertaga nima joylay"}, headers=H).json()
    assert r3["messages"][-1]["text"] == "Ertaga karusel joylang" and r3["messages"][-1]["draft"] is None
    # video talab qilinadi, lekin biriktirilmagan
    monkeypatch.setattr(services, "ai_converse", lambda db, s, h, **k: (json.dumps({"intent": "review", "reply": "x"}), None))
    r4 = client.post("/api/content/ask", json={"account_id": acc, "text": "videomga baho ber", "lang": "uz"}, headers=H).json()
    assert "📎" in r4["messages"][-1]["text"]
