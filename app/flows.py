"""Ssenariy grafi: tekshiruv (validatsiya) va tayyor shablonlar.

Graf formati (React Flow bilan bir xil):
  {"nodes": [{"id", "type", "position": {"x", "y"}, "data": {...}}],
   "edges": [{"id", "source", "sourceHandle", "target"}]}

Blok turlari va chiqishlari (sourceHandle):
  trigger    data: kind(comment|dm|story_reply|story_mention|tg_start), keywords, match(contains|exact|any),
                   media_id, media_caption, comment_replies                      -> "out"
  message    data: text, buttons[{id, title, kind(url|flow), url}]              -> "out", "btn:<id>"
  question   data: text, field(phone|email|name|custom), custom_key,
                   validate(any|phone|email|number), error_text                   -> "out"
  condition  data: check(follows|tg_member|has_tag|has_field), tag, field, tg_chat -> "yes", "no"

Ssenariy kanali (Flow.channel): ig | tg | all. Instagram'ga xos triggerlar (izoh, story) va "follows" sharti
faqat ig'da; Telegram /start triggeri va "tg_member" (kanalga obuna) sharti faqat tg'da.
  action     data: op(add_tag|remove_tag|set_field|notify|webhook), tag, field, value, text, url -> "out"
  delay      data: amount, unit(minutes|hours)                                    -> "out"
"""

import re
import uuid

NODE_TYPES = {"trigger", "message", "question", "condition", "action", "delay", "webhook"}
TRIGGER_KINDS = {"comment", "dm", "story_reply", "story_mention", "tg_start"}
CHANNELS = ("ig", "tg", "all")
IG_ONLY_TRIGGERS = {"comment", "story_reply", "story_mention"}
CONDITION_CHECKS = ("follows", "tg_member", "has_tag", "has_field")
TG_CHAT = re.compile(r"^(@[A-Za-z][A-Za-z0-9_]{3,31}|-100\d{5,20})$")


def norm_tg_chat(value: str) -> str:
    """t.me/kanal, @kanal yoki kanal -> @kanal (yopiq kanal uchun -100... id qoladi)."""
    v = str(value or "").strip()
    for p in ("https://", "http://", "t.me/", "telegram.me/"):
        if v.lower().startswith(p):
            v = v[len(p):]
    v = v.split("?")[0].strip("/")
    if v and not v.startswith(("@", "-")):
        v = "@" + v
    return v
MATCH_MODES = {"contains", "exact", "any"}
FIELD_KEY = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
WEBHOOK_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,39}$")
MAX_NODES = 120


def field_key(data: dict) -> str:
    field = data.get("field") or "custom"
    if field in ("phone", "email", "name"):
        return field
    return (data.get("custom_key") or "").strip().lower()


def validate_graph(graph: dict, channel: str = "ig") -> list[dict]:
    """Xatolar ro'yxati: [{"node": id|None, "code": "..."}]. Kodlar frontendda tarjima qilinadi."""
    errors: list[dict] = []
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return [{"node": None, "code": "bad_graph"}]
    if len(nodes) > MAX_NODES:
        errors.append({"node": None, "code": "too_many_nodes"})

    ids = set()
    triggers = 0
    handles: dict[str, set] = {}
    for e in edges:
        handles.setdefault(e.get("source"), set()).add(e.get("sourceHandle") or "out")
    for n in nodes:
        nid, ntype, d = n.get("id"), n.get("type"), n.get("data") or {}
        if not nid or ntype not in NODE_TYPES:
            errors.append({"node": nid, "code": "bad_node"})
            continue
        ids.add(nid)
        err = lambda code: errors.append({"node": nid, "code": code})  # noqa: E731

        if ntype == "trigger":
            triggers += 1
            kind = d.get("kind")
            if kind not in TRIGGER_KINDS:
                err("trigger_kind")
            elif (kind in IG_ONLY_TRIGGERS and channel != "ig") or (kind == "tg_start" and channel != "tg"):
                err("trigger_channel")
            match = d.get("match") or "contains"
            if match not in MATCH_MODES:
                err("trigger_match")
            kws = [k for k in (d.get("keywords") or "").split(",") if k.strip()]
            if kind != "story_mention" and match != "any" and not kws:
                err("trigger_keywords")
        elif ntype == "message":
            text = (d.get("text") or "").strip()
            buttons = d.get("buttons") or []
            if not text:
                err("message_text")
            if len(buttons) > 3:
                err("message_buttons_max")
            if len(text) > (640 if buttons else 1000):
                err("message_text_long")
            for b in buttons:
                title = (b.get("title") or "").strip()
                if not title or len(title) > 20:
                    err("button_title")
                if b.get("kind") == "url" and not str(b.get("url") or "").startswith(("https://", "http://")):
                    err("button_url")
                if b.get("kind") != "url" and f"btn:{b.get('id')}" not in handles.get(nid, set()):
                    err("button_unconnected")
        elif ntype == "question":
            if not (d.get("text") or "").strip():
                err("question_text")
            if not FIELD_KEY.match(field_key(d)):
                err("question_field")
        elif ntype == "condition":
            check = d.get("check")
            if check not in CONDITION_CHECKS:
                err("condition_check")
            elif (check == "follows" and channel != "ig") or (check == "tg_member" and channel != "tg"):
                err("condition_channel")
            elif check == "tg_member" and not TG_CHAT.match(norm_tg_chat(d.get("tg_chat") or "")):
                err("condition_tg_chat")
            elif check == "has_tag" and not (d.get("tag") or "").strip():
                err("condition_tag")
            elif check == "has_field" and not FIELD_KEY.match((d.get("field") or "").strip().lower()):
                err("condition_field")
        elif ntype == "action":
            op = d.get("op")
            if op not in ("add_tag", "remove_tag", "set_field", "notify", "webhook", "set_stage"):
                err("action_op")
            elif op == "set_stage" and not str(d.get("stage") or "").strip():
                err("action_stage")
            elif op == "webhook" and not str(d.get("url") or "").startswith(("https://", "http://")):
                err("action_url")
            elif op in ("add_tag", "remove_tag") and not (d.get("tag") or "").strip():
                err("action_tag")
            elif op == "set_field" and not FIELD_KEY.match((d.get("field") or "").strip().lower()):
                err("action_field")
        elif ntype == "webhook":
            if not str(d.get("url") or "").strip().startswith(("https://", "http://")):
                err("action_url")
            elif not isinstance(d.get("extra") or [], list) or len(d.get("extra") or []) > 20 or any(
                    not WEBHOOK_KEY.match(str((r or {}).get("key") or "")) for r in d.get("extra") or []):
                err("webhook_key")
        elif ntype == "delay":
            try:
                amount = int(d.get("amount") or 0)
            except (TypeError, ValueError):
                amount = 0
            minutes = amount * (60 if d.get("unit") == "hours" else 1)
            if minutes < 1 or minutes > 23 * 60:
                err("delay_range")

    if triggers != 1:
        errors.append({"node": None, "code": "trigger_count"})
    for e in edges:
        if e.get("source") not in ids or e.get("target") not in ids:
            errors.append({"node": None, "code": "bad_edge"})
            break
    return errors


def trigger_of(graph: dict) -> dict | None:
    for n in graph.get("nodes") or []:
        if n.get("type") == "trigger":
            return n
    return None


# ---------------------------------------------------------------- shablonlar

def _id() -> str:
    return uuid.uuid4().hex[:8]


T = {
    "price_name": {"tj": "Нарх пурсиданд", "ru": "Спросили цену", "uz": "Narx so'raganlar", "en": "Price requests"},
    "price_desc": {"tj": "Ба шарҳ «нарх» — ҷавоб дар шарҳ ва паём дар Direct бо тугмаҳо",
                   "ru": "Комментарий «цена» → ответ под постом и сообщение в Direct с кнопками",
                   "uz": "Izohda «narx» → izohga javob va tugmali Direct xabar",
                   "en": "Comment “price” → public reply and a Direct message with buttons"},
    "price_kw": {"tj": "нарх, чанд, narx, цена", "ru": "цена, сколько, прайс, price",
                 "uz": "narx, qancha, нарх, цена", "en": "price, cost, how much"},
    "price_reply": {"tj": "Ба Direct навиштем 📩\nМаълумот дар Direct ✅",
                    "ru": "Написали вам в Direct 📩\nОтветили в Direct ✅",
                    "uz": "Direct'ga yozdik 📩\nMa'lumot Direct'da ✅",
                    "en": "Sent you a DM 📩\nCheck your Direct ✅"},
    "price_text": {"tj": "Салом, {username}! 👋 Нархҳо ва каталог дар зер:",
                   "ru": "Привет, {username}! 👋 Цены и каталог ниже:",
                   "uz": "Salom, {username}! 👋 Narxlar va katalog quyida:",
                   "en": "Hi {username}! 👋 Prices and catalog below:"},
    "catalog": {"tj": "Каталог", "ru": "Каталог", "uz": "Katalog", "en": "Catalog"},
    "order": {"tj": "Фармоиш додан", "ru": "Заказать", "uz": "Buyurtma berish", "en": "Order"},

    "gift_name": {"tj": "Тӯҳфа + санҷиши обуна", "ru": "Подарок + проверка подписки",
                  "uz": "Sovg'a + obuna tekshiruvi", "en": "Gift + follow check"},
    "gift_desc": {"tj": "Ҳавола танҳо ба обуначиён фиристода мешавад",
                  "ru": "Ссылка на подарок — только подписчикам",
                  "uz": "Sovg'a havolasi faqat obunachilarga beriladi",
                  "en": "The gift link goes to followers only"},
    "gift_kw": {"tj": "тӯҳфа, совға, gift", "ru": "подарок, хочу, gift", "uz": "sovg'a, sovga, gift",
                "en": "gift, free, want"},
    "gift_text": {"tj": "Салом, {username}! 🎁 Тӯҳфаи шумо омода аст.",
                  "ru": "Привет, {username}! 🎁 Ваш подарок готов.",
                  "uz": "Salom, {username}! 🎁 Sovg'angiz tayyor.",
                  "en": "Hi {username}! 🎁 Your gift is ready."},
    "get": {"tj": "Гирифтан", "ru": "Получить", "uz": "Olish", "en": "Get it"},
    "gift_ok": {"tj": "Ташаккур барои обуна! Инак тӯҳфаи шумо 👇", "ru": "Спасибо за подписку! Держите подарок 👇",
                "uz": "Obuna uchun rahmat! Mana sovg'angiz 👇", "en": "Thanks for following! Here’s your gift 👇"},
    "download": {"tj": "Боргирӣ", "ru": "Скачать", "uz": "Yuklab olish", "en": "Download"},
    "gift_no": {"tj": "Аввал ба саҳифаи мо обуна шавед, баъд тугмаро пахш кунед 🙏",
                "ru": "Сначала подпишитесь на нашу страницу, затем нажмите кнопку 🙏",
                "uz": "Avval sahifamizga obuna bo'ling, keyin tugmani bosing 🙏",
                "en": "Please follow our page first, then tap the button 🙏"},
    "followed": {"tj": "Обуна шудам ✅", "ru": "Я подписался ✅", "uz": "Obuna bo'ldim ✅", "en": "I followed ✅"},

    "lead_name": {"tj": "Ҷамъоварии рақами телефон", "ru": "Сбор телефона (лид)",
                  "uz": "Telefon raqam yig'ish (lid)", "en": "Collect phone (lead)"},
    "lead_desc": {"tj": "Рақами телефонро мепурсад, нигоҳ медорад ва барчасп мегузорад",
                  "ru": "Спрашивает телефон, сохраняет и ставит тег",
                  "uz": "Telefon raqamni so'raydi, saqlaydi va teg qo'yadi",
                  "en": "Asks for a phone number, saves it and adds a tag"},
    "lead_kw": {"tj": "фармоиш, заказ, buyurtma", "ru": "заказ, купить, хочу", "uz": "buyurtma, olaman, заказ",
                "en": "order, buy"},
    "lead_q": {"tj": "Барои фармоиш рақами телефони худро нависед 📞",
               "ru": "Чтобы оформить заказ, напишите ваш номер телефона 📞",
               "uz": "Buyurtma uchun telefon raqamingizni yozing 📞",
               "en": "To place an order, please send your phone number 📞"},
    "lead_err": {"tj": "Лутфан рақами дурустро нависед, масалан +992 90 123 45 67",
                 "ru": "Пожалуйста, напишите корректный номер, например +7 900 123-45-67",
                 "uz": "Iltimos, to'g'ri raqam yozing, masalan +998 90 123 45 67",
                 "en": "Please send a valid number, e.g. +1 555 123 4567"},
    "lead_ok": {"tj": "Ташаккур! Менеҷер ба зудӣ занг мезанад ✅", "ru": "Спасибо! Менеджер скоро перезвонит ✅",
                "uz": "Rahmat! Menejer tez orada qo'ng'iroq qiladi ✅", "en": "Thanks! A manager will call you soon ✅"},

    "story_name": {"tj": "Ҷавоб ба сторис", "ru": "Ответ на сторис", "uz": "Story'ga javob", "en": "Story reply"},
    "story_desc": {"tj": "Ба ҳар касе, ки ба сторис ҷавоб медиҳад", "ru": "Каждому, кто ответил на сторис",
                   "uz": "Story'ga javob yozgan har bir kishiga", "en": "Everyone who replies to your story"},
    "story_text": {"tj": "Ташаккур барои ҷавоб! 🔥 Ин ҳам пешниҳоди махсус:",
                   "ru": "Спасибо за ответ! 🔥 Специальное предложение для вас:",
                   "uz": "Javobingiz uchun rahmat! 🔥 Siz uchun maxsus taklif:",
                   "en": "Thanks for the reply! 🔥 A special offer for you:"},
    "offer": {"tj": "Пешниҳод", "ru": "Предложение", "uz": "Taklif", "en": "Offer"},

    "tg_welcome_name": {"tj": "Telegram: хуш омадед + меню", "ru": "Telegram: приветствие + меню",
                        "uz": "Telegram: salomlashuv + menyu", "en": "Telegram: welcome + menu"},
    "tg_welcome_desc": {"tj": "Вақте ботро оғоз мекунанд — салом ва тугмаҳо: нарх, фармоиш, тамос",
                        "ru": "При запуске бота — приветствие и кнопки: цены, заказ, контакты",
                        "uz": "Botni ishga tushirganda — salom va tugmalar: narx, buyurtma, aloqa",
                        "en": "When the bot is started — greeting and buttons: prices, order, contacts"},
    "tg_welcome_text": {"tj": "Ассалому алейкум! 👋 Хуш омадед. Чӣ лозим аст?", "ru": "Здравствуйте! 👋 Добро пожаловать. Что вас интересует?",
                        "uz": "Assalomu alaykum! 👋 Xush kelibsiz. Sizni nima qiziqtiradi?", "en": "Hello! 👋 Welcome. What are you interested in?"},
    "tg_menu_price": {"tj": "💰 Нархҳо", "ru": "💰 Цены", "uz": "💰 Narxlar", "en": "💰 Prices"},
    "tg_menu_order": {"tj": "🛒 Фармоиш", "ru": "🛒 Заказать", "uz": "🛒 Buyurtma", "en": "🛒 Order"},
    "tg_menu_contact": {"tj": "📍 Тамос", "ru": "📍 Контакты", "uz": "📍 Aloqa", "en": "📍 Contacts"},
    "tg_contact_text": {"tj": "📍 Суроға: ...\n📞 Телефон: ...\n🕘 Соати корӣ: 9:00–18:00",
                        "ru": "📍 Адрес: ...\n📞 Телефон: ...\n🕘 Время работы: 9:00–18:00",
                        "uz": "📍 Manzil: ...\n📞 Telefon: ...\n🕘 Ish vaqti: 9:00–18:00",
                        "en": "📍 Address: ...\n📞 Phone: ...\n🕘 Hours: 9:00–18:00"},
    "tg_sub_name": {"tj": "Telegram: тӯҳфа барои обуначиён", "ru": "Telegram: подарок за подписку на канал",
                    "uz": "Telegram: kanalga obuna uchun sovg'a", "en": "Telegram: gift for channel subscribers"},
    "tg_sub_desc": {"tj": "Тафтиш мекунад, ки мизоҷ ба канали Telegram обуна аст", "ru": "Проверяет подписку клиента на ваш Telegram-канал",
                    "uz": "Mijoz Telegram kanalingizga obuna bo'lganini tekshiradi", "en": "Checks that the customer follows your Telegram channel"},
    "tg_sub_text": {"tj": "🎁 Тӯҳфа барои обуначиёни канали мо! Обуна шавед ва «Обуна шудам»-ро пахш кунед.",
                    "ru": "🎁 Подарок для подписчиков нашего канала! Подпишитесь и нажмите «Я подписался».",
                    "uz": "🎁 Kanalimiz obunachilari uchun sovg'a! Obuna bo'ling va «Obuna bo'ldim» tugmasini bosing.",
                    "en": "🎁 A gift for our channel subscribers! Subscribe and tap «I subscribed»."},
    "tg_sub_btn": {"tj": "📢 Обуна шудан", "ru": "📢 Подписаться", "uz": "📢 Obuna bo'lish", "en": "📢 Subscribe"},
    "tg_sub_no": {"tj": "Шумо ҳоло обуна нашудаед 🙂 Обуна шавед ва боз пахш кунед.",
                  "ru": "Вы ещё не подписаны 🙂 Подпишитесь на канал и нажмите ещё раз.",
                  "uz": "Siz hali obuna bo'lmagansiz 🙂 Kanalga obuna bo'ling va yana bosing.",
                  "en": "You're not subscribed yet 🙂 Subscribe to the channel and tap again."},
}


def _t(key: str, lang: str) -> str:
    return T[key].get(lang) or T[key]["en"]


def _node(ntype: str, x: int, y: int, data: dict) -> dict:
    return {"id": _id(), "type": ntype, "position": {"x": x, "y": y}, "data": data}


def _edge(src: dict, dst: dict, handle: str = "out") -> dict:
    return {"id": _id(), "source": src["id"], "sourceHandle": handle, "target": dst["id"]}


def _btn(title: str, kind: str = "flow", url: str = "") -> dict:
    return {"id": _id(), "title": title, "kind": kind, "url": url}


def blank_graph(channel: str = "ig") -> dict:
    kind = {"ig": "comment", "tg": "tg_start"}.get(channel, "dm")
    trig = _node("trigger", 0, 0, {"kind": kind, "keywords": "", "match": "any" if kind == "tg_start" else "contains",
                                   "media_id": None, "media_caption": "", "comment_replies": ""})
    return {"nodes": [trig], "edges": []}


def build_template(key: str, lang: str) -> tuple[str, dict]:
    t = lambda k: _t(k, lang)  # noqa: E731
    if key == "price":
        trig = _node("trigger", 0, 0, {"kind": "comment", "keywords": t("price_kw"), "match": "contains",
                                       "media_id": None, "media_caption": "", "comment_replies": t("price_reply")})
        msg = _node("message", 380, 0, {"text": t("price_text"), "buttons": [
            _btn(t("catalog"), "url", "https://example.com"), _btn(t("order"), "url", "https://t.me/")]})
        return t("price_name"), {"nodes": [trig, msg], "edges": [_edge(trig, msg)]}

    if key == "gift":
        trig = _node("trigger", 0, 60, {"kind": "comment", "keywords": t("gift_kw"), "match": "contains",
                                        "media_id": None, "media_caption": "", "comment_replies": t("price_reply")})
        get = _btn(t("get"))
        msg = _node("message", 380, 40, {"text": t("gift_text"), "buttons": [get]})
        cond = _node("condition", 760, 40, {"check": "follows"})
        ok = _node("message", 1140, -80, {"text": t("gift_ok"), "buttons": [
            _btn(t("download"), "url", "https://example.com/gift.pdf")]})
        again = _btn(t("followed"))
        no = _node("message", 1140, 200, {"text": t("gift_no"), "buttons": [again]})
        return t("gift_name"), {"nodes": [trig, msg, cond, ok, no], "edges": [
            _edge(trig, msg), _edge(msg, cond, f"btn:{get['id']}"), _edge(cond, ok, "yes"),
            _edge(cond, no, "no"), _edge(no, cond, f"btn:{again['id']}")]}

    if key == "lead":
        trig = _node("trigger", 0, 0, {"kind": "dm", "keywords": t("lead_kw"), "match": "contains",
                                       "media_id": None, "media_caption": "", "comment_replies": ""})
        q = _node("question", 380, 0, {"text": t("lead_q"), "field": "phone", "custom_key": "",
                                       "validate": "phone", "error_text": t("lead_err")})
        tag = _node("action", 760, 0, {"op": "add_tag", "tag": "lead"})
        ok = _node("message", 1140, 0, {"text": t("lead_ok"), "buttons": []})
        return t("lead_name"), {"nodes": [trig, q, tag, ok], "edges": [
            _edge(trig, q), _edge(q, tag), _edge(tag, ok)]}

    if key == "story":
        trig = _node("trigger", 0, 0, {"kind": "story_reply", "keywords": "", "match": "any",
                                       "media_id": None, "media_caption": "", "comment_replies": ""})
        msg = _node("message", 380, 0, {"text": t("story_text"), "buttons": [
            _btn(t("offer"), "url", "https://example.com")]})
        return t("story_name"), {"nodes": [trig, msg], "edges": [_edge(trig, msg)]}

    if key == "tg_welcome":
        trig = _node("trigger", 0, 0, {"kind": "tg_start", "keywords": "", "match": "any",
                                       "media_id": None, "media_caption": "", "comment_replies": ""})
        b1, b2, b3 = _btn(t("tg_menu_price")), _btn(t("tg_menu_order")), _btn(t("tg_menu_contact"))
        msg = _node("message", 380, 0, {"text": t("tg_welcome_text"), "buttons": [b1, b2, b3]})
        price = _node("message", 760, -160, {"text": t("price_text"), "buttons": []})
        q = _node("question", 760, 40, {"text": t("lead_q"), "field": "phone", "custom_key": "",
                                        "validate": "phone", "error_text": t("lead_err")})
        ok = _node("message", 1140, 40, {"text": t("lead_ok"), "buttons": []})
        contact = _node("message", 760, 240, {"text": t("tg_contact_text"), "buttons": []})
        return t("tg_welcome_name"), {"nodes": [trig, msg, price, q, ok, contact], "edges": [
            _edge(trig, msg), _edge(msg, price, f"btn:{b1['id']}"), _edge(msg, q, f"btn:{b2['id']}"),
            _edge(q, ok), _edge(msg, contact, f"btn:{b3['id']}")]}

    if key == "tg_sub":
        trig = _node("trigger", 0, 60, {"kind": "tg_start", "keywords": "", "match": "any",
                                        "media_id": None, "media_caption": "", "comment_replies": ""})
        sub_btn = _btn(t("tg_sub_btn"), "url", "https://t.me/your_channel")
        check = _btn(t("followed"))
        msg = _node("message", 380, 40, {"text": t("tg_sub_text"), "buttons": [sub_btn, check]})
        cond = _node("condition", 760, 40, {"check": "tg_member", "tg_chat": "@your_channel"})
        ok = _node("message", 1140, -80, {"text": t("gift_ok"), "buttons": [
            _btn(t("download"), "url", "https://example.com/gift.pdf")]})
        again = _btn(t("followed"))
        no = _node("message", 1140, 200, {"text": t("tg_sub_no"), "buttons": [again]})
        return t("tg_sub_name"), {"nodes": [trig, msg, cond, ok, no], "edges": [
            _edge(trig, msg), _edge(msg, cond, f"btn:{check['id']}"), _edge(cond, ok, "yes"),
            _edge(cond, no, "no"), _edge(no, cond, f"btn:{again['id']}")]}

    raise KeyError(key)


TEMPLATE_KEYS = ("price", "gift", "lead", "story", "tg_welcome", "tg_sub")
TEMPLATE_CHANNEL = {"price": "ig", "gift": "ig", "lead": "all", "story": "ig", "tg_welcome": "tg", "tg_sub": "tg"}


def list_templates(lang: str) -> list[dict]:
    icons = {"price": "tag", "gift": "gift", "lead": "phone", "story": "circle-dot", "tg_welcome": "send",
             "tg_sub": "gift"}
    return [{"key": k, "icon": icons[k], "name": _t(f"{k}_name", lang), "description": _t(f"{k}_desc", lang),
             "channel": TEMPLATE_CHANNEL[k]} for k in TEMPLATE_KEYS]


# ---------------------------------------------------------------- AI ssenariy yaratish

LANG_NAMES = {"uz": "Uzbek (Latin)", "ru": "Russian", "tj": "Tajik (Cyrillic)", "en": "English"}


def generate_system(lang: str, stages: list[dict], products: list[str]) -> str:
    stage_ids = ", ".join(f'"{s["id"]}" ({s["name"]})' for s in stages)
    prods = ", ".join(products) if products else "none"
    return f"""You design Instagram Direct automation flows for a business. Return ONLY a JSON object:
{{"name": "short flow name", "nodes": [...], "edges": [...]}}

Node: {{"id": "n1", "type": "...", "data": {{...}}}}. Exactly ONE node of type "trigger". Types and data:
- trigger: {{"kind": "comment"|"dm"|"story_reply"|"story_mention", "keywords": "comma, separated, words", "match": "contains"|"exact"|"any", "comment_replies": "optional public replies to the comment, one per line"}}
- message: {{"text": "...", "buttons": [{{"id": "b1", "title": "max 20 chars", "kind": "flow"|"url", "url": "https://..."}}]}} (max 3 buttons; text max 640 chars with buttons)
- question: {{"text": "...", "field": "phone"|"email"|"name"|"custom", "custom_key": "latin_key", "validate": "any"|"phone"|"email"|"number", "error_text": "..."}}
- condition: {{"check": "follows"|"has_tag"|"has_field", "tag": "...", "field": "..."}}
- action: {{"op": "add_tag"|"remove_tag"|"set_field"|"set_stage"|"notify", "tag": "...", "field": "...", "value": "...", "stage": "<stage id>", "text": "notification title"}}
- delay: {{"amount": 10, "unit": "minutes"|"hours"}} (max 23 hours)

Edge: {{"source": "n1", "target": "n2", "sourceHandle": "out"|"btn:<button id>"|"yes"|"no"}}
- "out" = continue to the next block; "btn:<id>" = when that "flow" button is tapped; "yes"/"no" for conditions.
- A message that has "flow" buttons must NOT have an "out" edge — the flow continues from its buttons.
- After a COMMENT trigger Instagram allows only one message until the person taps a button, so the first message after a comment trigger should have a "flow" button.
- "follows" condition works only after the person tapped a button or wrote a message.
- Question blocks save the answer to the contact; use them to collect phone numbers.
- Use set_stage with one of these CRM stage ids: {stage_ids}.
- Products of the business: {prods}.
- Write ALL customer-facing texts in {LANG_NAMES.get(lang, "English")}. You may use the {{username}} placeholder.
- Keep it practical: 3-8 blocks."""


def normalize_generated(data: dict, stage_ids: set[str]) -> tuple[str, dict]:
    """AI javobini ishonchli grafga aylantiradi: id'lar, tugmalar, chiziqlar, joylashuv."""
    raw_nodes = [n for n in (data.get("nodes") or []) if isinstance(n, dict) and n.get("type") in NODE_TYPES]
    triggers = [n for n in raw_nodes if n["type"] == "trigger"]
    if not triggers:
        raise ValueError("no trigger")
    raw_nodes = [triggers[0]] + [n for n in raw_nodes if n["type"] != "trigger"]
    id_map, nodes = {}, []
    for n in raw_nodes[:MAX_NODES]:
        nid = _id()
        id_map[str(n.get("id") or nid)] = nid
        d = n.get("data") if isinstance(n.get("data"), dict) else {}
        if n["type"] == "message":
            buttons = []
            for b in (d.get("buttons") or [])[:3]:
                if not isinstance(b, dict):
                    continue
                buttons.append({"id": str(b.get("id") or _id())[:20], "title": str(b.get("title") or "")[:20],
                                "kind": "url" if b.get("kind") == "url" else "flow", "url": str(b.get("url") or "")})
            d = {"text": str(d.get("text") or "")[:1000], "buttons": buttons}
        elif n["type"] == "trigger":
            d = {"kind": d.get("kind") if d.get("kind") in TRIGGER_KINDS else "dm", "keywords": str(d.get("keywords") or ""),
                 "match": d.get("match") if d.get("match") in MATCH_MODES else "contains", "media_id": None,
                 "media_caption": "", "comment_replies": str(d.get("comment_replies") or "")}
        elif n["type"] == "action" and d.get("op") == "set_stage" and d.get("stage") not in stage_ids:
            d = {**d, "stage": next(iter(stage_ids), "")}
        nodes.append({"id": nid, "type": n["type"], "data": d, "position": {"x": 0, "y": 0}})
    by_id = {n["id"]: n for n in nodes}

    def valid_handle(node: dict, handle: str) -> bool:
        if node["type"] == "condition":
            return handle in ("yes", "no")
        if node["type"] == "message":
            flow_btns = [b["id"] for b in node["data"]["buttons"] if b["kind"] == "flow"]
            return handle in [f"btn:{b}" for b in flow_btns] if flow_btns else handle == "out"
        return handle == "out"

    edges, used = [], set()
    for e in data.get("edges") or []:
        if not isinstance(e, dict):
            continue
        src, dst = id_map.get(str(e.get("source"))), id_map.get(str(e.get("target")))
        handle = str(e.get("sourceHandle") or "out")
        if not src or not dst or src == dst or by_id[dst]["type"] == "trigger":
            continue
        if not valid_handle(by_id[src], handle) or (src, handle) in used:
            continue
        used.add((src, handle))
        edges.append({"id": _id(), "source": src, "target": dst, "sourceHandle": handle})

    # Joylashuv: triggerdan chapdan o'ngga qatlamlar
    layer = {nodes[0]["id"]: 0}
    queue = [nodes[0]["id"]]
    while queue:
        cur = queue.pop(0)
        for e in edges:
            if e["source"] == cur and e["target"] not in layer:
                layer[e["target"]] = layer[cur] + 1
                queue.append(e["target"])
    max_layer = max(layer.values()) if layer else 0
    rows: dict[int, int] = {}
    for n in nodes:
        lv = layer.get(n["id"], max_layer + 1)
        n["position"] = {"x": lv * 380, "y": rows.get(lv, 0) * 240}
        rows[lv] = rows.get(lv, 0) + 1
    name = str(data.get("name") or "AI").strip()[:120] or "AI"
    return name, {"nodes": nodes, "edges": edges}
