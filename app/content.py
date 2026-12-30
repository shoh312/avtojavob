"""AI kontent yordamchi: hook'lar, reels ssenariysi va karusel matni.

Manba: biznes haqida ma'lumot (AI sotuvchi prompti), mahsulot katalogi va akkauntning so'nggi post matnlari.
Hozircha Instagram statistikasi (insights) ishlatilmaydi — buning uchun alohida ruxsat kerak.
plan — N kunlik kontent reja, audit — profil va postlar (layk/komment) tahlili, review — videoga baho (kadrlar rasm bo'lib keladi).
"""

import json
import re

from .catalog import LANG_NAMES

KINDS = ("hooks", "reels", "carousel", "plan", "audit", "review")
GOALS = {
    "sell": "sell a product or service — lead the viewer to write in Direct / order",
    "engage": "maximize engagement: comments, shares and saves",
    "expert": "show expertise: teach something useful so people save and follow",
    "story": "tell a short relatable story (problem → turning point → result)",
}

HOOK_RULES = """What a strong hook is (first 1-2 seconds / first slide):
- Short: max ~12 words, spoken in under 2 seconds. Concrete, no greetings, no "in this video".
- Uses one trigger: a pain the viewer feels, a surprising number, a mistake, a secret/insider, a contrast (before/after),
  a direct question, a bold claim, or curiosity gap ("nobody tells you…").
- Speaks to ONE specific audience of THIS business, not to everyone.
- Never clickbait that the content can't deliver."""


def _context(business: str, catalog: str, captions: list[str], username: str, product: str) -> str:
    parts = [f"Instagram account: @{username}" if username else ""]
    parts.append("About the business:\n" + (business.strip()[:2500] or "(not provided — infer from the posts and products)"))
    if catalog and not product:  # mahsulot tanlangan bo'lsa — butun katalog kerak emas
        parts.append("Products:\n" + catalog[:1500])
    if product:
        parts.append("FOCUS PRODUCT for this piece:\n" + product[:800])
    if captions:
        parts.append("Recent post captions of this account (to match its voice and avoid repeating topics):\n"
                     + "\n".join(f"- {c[:200]}" for c in captions[:6]))
    return "\n\n".join(p for p in parts if p)


# Karusel dizayni: AI shu ro'yxatlardan tanlaydi, chizish brauzerda (Content.tsx) — sifat doim barqaror bo'ladi
PALETTES = {
    "brand": "bold red & white — energetic, sales, promo",
    "midnight": "dark navy-violet with pink accent — premium, tech, night",
    "cream": "warm cream with red accent — cozy, food, handmade, cafe",
    "mint": "fresh mint with dark green — health, cosmetics, eco, medicine",
    "ocean": "deep blue with yellow accent — services, education, finance, trust",
    "sunset": "orange-to-pink gradient — fashion, beauty, lifestyle, young audience",
    "mono": "black & white minimal — luxury, design, clothing, expert",
    "lavender": "light lavender with deep purple — kids, gifts, flowers, courses, gentle",
    "royal": "light airy background with royal blue — education, IT, courses, clinics, corporate",
    "forest": "light background with deep green — courses, finance, eco, agro, premium calm",
    "teal": "light background with teal — medicine, tech, AI, science",
}
FONTS = {
    "modern": "Montserrat — clean and confident (default choice)",
    "bold": "Unbounded — loud, wide, youthful",
    "elegant": "Playfair Display serif — premium, beauty, fashion",
    "playful": "Rubik rounded — friendly, kids, food",
}
DECORS = ("blobs", "halftone", "grid", "lines", "none")
BGS = ("gradient", "solid", "glow", "split", "mesh", "photo")
BG_IMAGE = re.compile(r"^(https?://[^\s\"'<>]+)?/uploads/[\w.-]+$")
LAYOUTS = ("poster", "hero", "cover", "text", "list", "steps", "features", "number", "quote", "compare", "photo", "cta")
# AI va foydalanuvchiga taklif qilinadigan qisqa ro'yxat (tanlov ko'p bo'lmasin; qolganlari eski qoralamalar uchun)
OFFER_PALETTES = ("royal", "forest", "teal", "lavender", "brand", "midnight")
OFFER_FONTS = ("modern", "bold", "elegant")
# Har bir slaydda ikonka bo'ladi: AI bermasa — shablonga mos standart ikonka
DEFAULT_ICON = {"hero": "sparkles", "cover": "sparkles", "poster": "sparkles", "photo": "star", "features": "badge-check",
                "list": "check", "steps": "rocket", "text": "lightbulb", "number": "trending-up", "quote": "message-circle",
                "compare": "scale", "cta": "send"}
# Ikonkalar (frontend/src/pages/icons.ts bilan bir xil ro'yxat)
ICONS = tuple("""check shield-check lock monitor laptop code database rocket target trophy award graduation-cap book-open
calendar-clock clock users user briefcase trending-up chart-column brain cpu sparkles heart star gift truck package
shopping-bag credit-card wallet percent tag phone message-circle send map-pin house wrench leaf zap smile camera scissors
utensils coffee baby dumbbell stethoscope globe lightbulb thumbs-up badge-check headphones car plane palette shirt gem
flower-2 pill syringe hammer building-2 school calculator languages music video mic pen-tool scale hand-heart shield
thermometer droplet sun""".split())


# Premium shablonlar: 10 dizayn × 5 rang mavzusi (frontend/src/pages/premium.ts bilan bir xil).
# Foydalanuvchi shablonni o'zi tanlaydi, AI faqat matnni to'ldiradi. (tavsif, ichki slaydlar tartibi, muqova maydonlari)
T_DESIGNS = {
    "face": ("personal brand: the owner's photo with a giant headline", ("text", "list", "text", "steps", "stat"),
             '"kicker" (brand or niche, max 3 words), "title" (max 6 words), "body" (a promise, max 10 words), '
             '"items": [ONE short result line, max 4 words, e.g. "+38 orders"]'),
    "story": ("storytelling: hook → tension → turning point → result", ("text", "text", "text", "quote", "text"),
              '"kicker" (e.g. "Part 1", max 2 words), "title" (intriguing, max 8 words), "body" (max 10 words)'),
    "sales": ("selling: problem → solution → proof → offer", ("compare", "text", "stat", "list", "quote"),
              '"title" (the pain as a question, max 6 words), "items": [the problem, max 6 words; the solution, max 6 words], '
              '"big": price or offer (max 14 characters)'),
    "edu": ("educational, built on real numbers", ("stat", "list", "steps", "text", "stat"),
            '"title" (max 6 words), "body" (max 6 words), "big": a key number (max 6 characters, e.g. "87%", "3x"), '
            '"items": [label of that number, max 2 words; label of a second number, max 2 words], "kicker": the second number (max 6 characters)'),
    "bold": ("one giant word on the cover, minimal punchy slides", ("text", "text", "list", "text", "text"),
             '"title" (a small line above, max 5 words), "big": ONE huge word (max 10 letters), "body" (max 12 words)'),
    "glass": ("modern glass cards in a chat / notification look", ("list", "text", "list", "stat", "text"),
              '"title" (max 7 words), "body" (max 5 words), "items": [2 short notification-like lines, max 6 words each]'),
    "spheres": ("light and soft, expert tips", ("text", "steps", "list", "text", "stat"),
                '"title" (a question or a promise, max 7 words), "body" (max 10 words)'),
    "stickers": ("playful, ideas and checklists", ("list", "text", "list", "text", "steps"),
                 '"title" (e.g. "7 ideas for…", max 6 words), "body" (max 6 words)'),
    "compare": ("before / after, myth vs fact, wrong vs right", ("compare", "compare", "compare", "text", "list"),
                '"title" (max 6 words), "items": [the wrong / before, max 5 words; the right / after, max 5 words]'),
    "promo": ("a discount / sale announcement", ("list", "stat", "text", "quote", "steps"),
              '"title" (max 5 words), "big": the discount or price (max 8 characters, e.g. "-30%"), "body" (max 8 words), '
              '"kicker": the deadline (max 4 words)'),
}
T_THEMES = ("neon", "ocean", "sunset", "candy", "clean")
T_LAYOUTS = ("cover", "text", "list", "steps", "stat", "compare", "quote", "cta")
STICKERS = tuple("""fire rocket chart chat star sparkles money gem bulb target trophy gift bags phone clock hundred check cross heart
party crown megaphone camera books grad warning eyes lock calendar bell package cash bolt pin magnet key brain hourglass house car""".split())


def template_id(v) -> str:
    d, _, t = str(v or "").partition("-")
    return f"{d}-{t}" if d in T_DESIGNS and t in T_THEMES else ""


def template_layouts(tid: str, slides: int) -> list[str]:
    """Shablon bo'yicha slaydlar tartibi: muqova, o'rtadagilar (takrorlanadi), oxirida CTA."""
    if slides == 1:
        return ["cover"]
    core = T_DESIGNS[tid.split("-")[0]][1]
    return ["cover", *[core[i % len(core)] for i in range(max(0, slides - 2))], "cta"]


def template_prompt(head: str, tid: str, slides: int) -> str:
    design, order, cover = T_DESIGNS[tid.split("-")[0]][0], template_layouts(tid, slides), T_DESIGNS[tid.split("-")[0]][2]
    return head + f"""
Task: write the text of an Instagram {"post (1 image)" if slides == 1 else f"carousel of exactly {slides} slides"}. The design is a FIXED premium
template ({design}); you only write the words. Use exactly this order of layouts: {json.dumps(order)}.
Fields per layout:
- "cover" (slide 1, the hook — it must make people swipe): {cover}
- "text": "kicker" (max 3 words), "title" (max 7 words), "body" (max 28 words)
- "list": "title" (max 7 words), "items": 3-5 points (max 7 words each), "tone": "pos" (benefits ✓), "neg" (mistakes ✕) or "" (numbered)
- "steps": "title" (max 7 words), "items": 3-4 steps (max 7 words each)
- "stat": "big" — a striking number (max 7 characters, e.g. "87%", "3x", "24/7"), "title" (max 7 words), "body" (max 20 words)
- "compare": "title" (max 6 words), "items": exactly 2 — [the wrong / before, the right / after], max 10 words each
- "quote": "body" — a customer review or a strong quote (max 25 words), "title" — who said it (max 4 words)
- "cta": "title" (max 6 words), "body" (max 14 words), "big" — the action or keyword to comment (max 2 words)
Every slide also gets: "highlight" — 1-2 words copied from its title (painted with a gradient), and "sticker" — one 3D sticker name
from: {" ".join(STICKERS)}.
Copy quality: every title is a complete punchy thought; one idea per slide; no filler, no exclamation spam; numbers must be realistic
(never invent statistics about this business — use general, honest numbers or tips).
Caption: 2-5 short lines ending with the CTA. Exactly 5 relevant hashtags (no spaces) ONLY in the "hashtags" field.
JSON: {{"title": "...", "slides": [{{"layout": "...", "title": "...", "highlight": "...", "kicker": "...", "body": "...",
"items": ["..."], "tone": "", "big": "...", "sticker": "..."}}], "caption": "...", "hashtags": ["#..."]}}"""


def normalize_template(data: dict, slides: int, tid: str) -> dict:
    title = _s(data.get("title"), 120)
    out = []
    for sl in data.get("slides") or []:
        if not isinstance(sl, dict):
            continue
        items = [_s(x, 120) for x in (sl.get("items") or []) if isinstance(x, (str, int, float)) and _s(x, 120)][:6]
        row = {"layout": sl.get("layout") if sl.get("layout") in T_LAYOUTS else "", "title": _s(sl.get("title"), 120),
               "body": _s(sl.get("body"), 400), "items": items, "big": _s(sl.get("big"), 20), "highlight": _s(sl.get("highlight"), 60),
               "kicker": _s(sl.get("kicker"), 40), "tone": sl.get("tone") if sl.get("tone") in ("pos", "neg") else "",
               "sticker": sl.get("sticker") if sl.get("sticker") in STICKERS else ""}
        if row["title"] or row["body"] or items or row["big"]:
            out.append(row)
    if not out:
        raise ValueError("no slides")
    out = out[:1] if slides == 1 else out[:max(2, min(slides + 2, 12))]
    order = template_layouts(tid, len(out))
    for i, sl in enumerate(out):
        lay = sl["layout"]
        if i == 0:
            lay = "cover"
        elif i == len(out) - 1:
            lay = "cta"
        elif lay in ("", "cover", "cta"):
            lay = order[i]
        if lay in ("list", "steps") and len(sl["items"]) < 2 or lay == "compare" and len(sl["items"]) < 2 \
                or lay == "stat" and not sl["big"] or lay == "quote" and not (sl["body"] or sl["title"]):
            lay = "text"
        if lay == "compare":
            sl["items"] = sl["items"][:2]
        sl["layout"] = lay
    style = {"palette": "brand", "font": "modern", "decor": "none", "bg": "gradient", "template": tid}
    return {"title": title, "style": style, "slides": out, "caption": _caption(data)[0], "hashtags": _caption(data)[1]}


def system_prompt(kind: str, lang: str, goal: str, *, slides: int = 7, seconds: int = 30, has_photo: bool = False, template: str = "") -> str:
    """slides == 1 — bitta reklama posti (poster)."""
    language = LANG_NAMES.get(lang, "Russian")
    goal_text = GOALS.get(goal, GOALS["sell"])
    head = f"""You are a senior Instagram content strategist and copywriter for small businesses in Central Asia.
Goal of this content: {goal_text}.
Write EVERYTHING the audience sees or hears in {language}. Natural spoken language, no bureaucratic phrases, emojis only where they help.
{HOOK_RULES}
Return ONLY a JSON object, no markdown."""
    if kind == "carousel" and template_id(template):
        return template_prompt(head, template_id(template), slides)
    if kind == "hooks":
        return head + """
Task: write 10 different hooks for Reels on the given topic, each using a different trigger.
JSON: {"title": "short topic name", "hooks": [{"text": "the hook", "type": "pain|number|mistake|secret|contrast|question|claim|curiosity|story", "why": "one short sentence why it works (in the same language)"}]}"""
    if kind == "reels":
        return head + f"""
Task: write a Reels script of about {seconds} seconds.
- 3 alternative hooks; the script itself starts with the first one.
- Scenes of 2-6 seconds each. For every scene: what is on screen (shot / action, simple enough to film on a phone), the voiceover line, and a SHORT on-screen text (max 6 words).
- Retain attention: a change every few seconds, a payoff before the end, then a clear CTA that fits the goal (e.g. "write PRICE in comments" or "DM us").
- Caption: 2-5 short lines, ends with the CTA. Exactly 5 relevant hashtags (local + niche, no spaces) ONLY in the "hashtags" field — never put hashtags inside the caption.
JSON: {{"title": "...", "duration": "{seconds} s", "hooks": ["...", "...", "..."],
"scenes": [{{"time": "0-3 s", "visual": "...", "voice": "...", "text": "..."}}],
"cta": "...", "caption": "...", "hashtags": ["#..."], "tips": ["2-3 short filming tips"]}}"""
    palettes = "\n".join(f'  - "{k}": {PALETTES[k]}' for k in OFFER_PALETTES)
    fonts = "\n".join(f'  - "{k}": {FONTS[k]}' for k in OFFER_FONTS)
    icons = " ".join(ICONS)
    style_rules = f"""Overall style — pick what fits this business, niche and mood:
- "palette", one of:
{palettes}
- "font", one of:
{fonts}
- "decor", one of: "halftone" (dotted corner, modern ad look — best default), "blobs" (soft circles), "none".
- "bg" (background), one of: "gradient" (smooth two-tone), "solid" (flat, minimal).
Icons: wherever a field asks for an icon, use one of: {icons}"""
    if slides == 1:
        return head + f"""
Task: write AND design ONE Instagram advertising post (a single image) like a professional agency poster. You are also the art director.
It uses layout "poster": big headline at the top, a colored panel on the left with the program/offer, a {"photo of a person or product" if has_photo else "large icon illustration"} on the right with up to 4 icon badges.
Fields:
- "title": the offer / course / product name, max 6 words (rendered in CAPITALS). "highlight": 1-3 key words of it to paint in the accent color.
- "body": a punchy subtitle / promise, max 7 words.
- "kicker": heading of the panel list (e.g. "Course program", "What you get"), max 3 words. "icon": an icon for it.
- "items": 4-6 points of the program / offer, max 5 words each.
- "note": one practical line (schedule, duration, address, price, delivery…), max 12 words. "note_icon": an icon for it.
- "big": call to action button text, max 5 words (e.g. "Start today", "Write to Direct").
- "badges": 3-4 benefits, each {{"icon": "...", "text": "max 2 words"}}.
- Caption: 3-6 short lines selling the offer and ending with the CTA. Exactly 5 relevant hashtags (local + niche, no spaces) ONLY in the "hashtags" field — never put hashtags inside the caption.
Light palettes (royal, forest, teal, lavender) with decor "halftone" look most like professional ads.
{style_rules}
JSON: {{"title": "...", "style": {{"palette": "...", "font": "...", "decor": "...", "bg": "..."}},
"slides": [{{"layout": "poster", "title": "...", "highlight": "...", "body": "...", "kicker": "...", "icon": "...", "items": ["..."],
"note": "...", "note_icon": "...", "big": "...", "badges": [{{"icon": "...", "text": "..."}}]}}],
"caption": "...", "hashtags": ["#..."]}}"""
    return head + f"""
Task: write AND design an Instagram carousel of exactly {slides} slides. You are also the art director.
Content rules:
- Slide 1 = the hook (title max 8 words). It must make people swipe.
- Middle slides: ONE idea per slide, logical progression. Title max 7 words, body max 30 words, list items max 8 words each.
- Last slide = CTA that fits the goal (save / share / comment a keyword / DM).
- Caption: 2-5 short lines ending with the CTA. Exactly 5 relevant hashtags (local + niche, no spaces) ONLY in the "hashtags" field — never put hashtags inside the caption.
Design rules — the owner's photo and logo are placed automatically. Use ONLY these layouts, VARY them (never 3 identical in a row):
  - "hero": slide 1 only. Title, short subtitle in "body", 2-4 "badges" (icon + max 3 words) shown next to the photo.
  - "photo": the photo + title + short body. Use it once in the middle.
  - "features": a title and 3-4 "badges" ({{"icon": "...", "text": "max 6 words"}}) — benefits, what's included, why us.
  - "list": a title and 3-5 short "items" (tips, reasons, steps). Set "tone": "pos" for benefits/advantages (✓),
    "neg" for mistakes/problems/myths (✕), or "" for neutral tips and steps (numbered 01, 02…).
  - "text": a title and a short paragraph.
  - "cta": last slide only. Title, short body, and the keyword to comment / action in "big" (max 2 words).
- "highlight": 1-2 words from the title to paint in the accent color.
- "icon": EVERY slide gets a fitting icon name from the list below; never invent names. No emojis on slides.
- Copy quality: every title is a complete, punchy thought (not a label like "Tips"); list items are parallel in form;
  no filler words, no exclamation spam, don't repeat the title's words in the body.
{style_rules}
JSON: {{"title": "...", "style": {{"palette": "...", "font": "...", "decor": "...", "bg": "..."}},
"slides": [{{"layout": "...", "title": "...", "body": "...", "items": ["..."], "big": "...", "highlight": "...", "tone": "",
"icon": "...", "badges": [{{"icon": "...", "text": "..."}}]}}],
"caption": "...", "hashtags": ["#..."]}}"""


# ---------------------------------------------------------------- chat

CHAT_MAX_CHARS = 1000       # bitta xabar uzunligi
CHAT_HISTORY = 10           # modelga yuboriladigan oxirgi xabarlar
CHAT_THREAD_MAX = 40        # bitta suhbatdagi foydalanuvchi xabarlari (keyin — yangi suhbat)
CHAT_COOLDOWN = 3           # soniya: ketma-ket xabarlar orasida
ACTION_KINDS = ("hooks", "reels", "carousel", "plan")
LANG_NAME = {"uz": "Uzbek (Latin)", "ru": "Russian", "tj": "Tajik (Cyrillic)", "en": "English"}


def chat_prompt(lang: str, business: str, catalog: str, username: str) -> str:
    return f"""You are the Instagram content assistant inside ChatFlow for one business (@{username or "account"}).
You help ONLY with this business's Instagram/TikTok content and marketing: ideas, hooks, Reels scripts, captions,
carousels, content plans, profile tips, analysing what works, answering questions about their posts.
If the user asks about anything unrelated (homework, code, general chat, other businesses' tasks, politics, etc.),
politely say in one sentence that you only help with Instagram content for their business, and offer a content idea instead.
Reply in the language the user writes in (default {LANG_NAME.get(lang, "Russian")}). Be concise and practical:
at most ~150 words, short lines or a short list, no long introductions.
When a ready tool would serve the user better (they want hooks, a full Reels script, a carousel or a content plan),
answer briefly and add an action so the app can open that tool with the topic filled in.

About the business:
{business or "(not provided)"}

Products (may be empty):
{catalog or "(none)"}

Answer with ONE JSON object only:
{{"reply": "your answer (plain text, may use - bullets)", "action": null or {{"kind": "hooks|reels|carousel|plan", "topic": "short topic"}}}}"""


def refine_prompt(kind: str, lang: str) -> str:
    return f"""You edit an existing Instagram content result of type "{kind}" (JSON below) for the user.
Apply the user's instruction exactly and keep everything else unchanged: same JSON structure, same keys, same
number of items unless the user asks otherwise. Keep the content language unless asked to translate
(default {LANG_NAME.get(lang, "Russian")}). Keep texts as short as the original.
If the user only asks a question or for an explanation (no change needed), answer it and return "data": null.
Never answer unrelated requests: reply in one sentence that you only edit this content.
Answer with ONE JSON object only:
{{"reply": "one short sentence in the user's language about what you changed (or the answer)", "data": null or {{...full updated object...}}}}"""


ROUTE_INTENTS = ("chat", "hooks", "reels", "carousel", "plan", "audit", "review", "edit")
DEFAULT_TEMPLATE = {"sell": "sales-neon", "engage": "bold-candy", "expert": "edu-ocean", "story": "story-sunset"}
NEED_VIDEO = {"uz": "Videoga baho berishim uchun videoni 📎 tugmasi orqali biriktiring.",
              "ru": "Чтобы разобрать видео, прикрепите его кнопкой 📎.",
              "tj": "Барои баҳо додан видеоро бо тугмаи 📎 замима кунед.",
              "en": "Attach the video with the 📎 button and I'll review it."}


def route_prompt(lang: str, business: str, catalog: str, username: str, last: str, attached: str) -> str:
    return f"""You are the brain of an Instagram content assistant inside ChatFlow for one business (@{username or "account"}).
Read the user's latest message (with the conversation) and decide what to do. Answer with ONE JSON object only:
{{"intent": "chat|hooks|reels|carousel|plan|audit|review|edit",
 "topic": "brief for the generator in the user's words (hooks/reels/carousel/plan), else empty",
 "lang": "uz|ru|tj|en — language the content must be written in: an explicit request wins, else the language of the user's message",
 "goal": "sell|engage|expert|story",
 "slides": number 1-10 (carousel only; 1 = single post; default 7),
 "seconds": 15|30|60 (reels only; default 30),
 "days": 7|14|30 (plan only; default 30),
 "reply": "intent chat: your full answer (≤150 words, user's language, practical, short lines or - bullets); other intents: ONE short sentence saying what you are creating"}}
Intents: hooks = opening lines / hooks; reels = a video or Reels script; carousel = a carousel, slides or an image post;
plan = a content plan / calendar for days; audit = analyse or check their own profile/account;
review = evaluate their video (only when a video is attached); edit = change the previous result
(shorter, translate, replace slide 3, another variant, stronger hook...) — only when a previous result exists;
chat = advice, questions, ideas, captions, bio texts, explanations, anything else about their Instagram/TikTok content.
If the request is vague, still pick the most likely tool with sensible defaults — never ask clarifying questions.
Anything unrelated to this business's content (homework, code, politics, other topics) → intent "chat" with a
one-sentence polite refusal and an offer of a content idea.

Previous result in this conversation: {last or "none"}
Attached by the user: {attached or "nothing"}
Interface language: {LANG_NAME.get(lang, "Russian")}

About the business:
{business or "(not provided)"}

Products (may be empty):
{catalog or "(none)"}"""


def parse_route(text: str) -> dict:
    obj = parse_json(text)
    intent = obj.get("intent") if obj.get("intent") in ROUTE_INTENTS else "chat"
    def num(k, allowed, default):
        try:
            v = int(obj.get(k))
        except (TypeError, ValueError):
            return default
        return v if v in allowed else default
    return {"intent": intent, "topic": _s(obj.get("topic"), 1500), "reply": _s(obj.get("reply"), 2000),
            "lang": obj.get("lang") if obj.get("lang") in LANG_NAME else "",
            "goal": obj.get("goal") if obj.get("goal") in GOALS else "sell",
            "slides": num("slides", range(1, 11), 7), "seconds": num("seconds", (15, 30, 60), 30),
            "days": num("days", (7, 14, 30), 30)}


def parse_chat(text: str) -> tuple[str, dict | None, dict | None]:
    """Chat javobi: (reply, data, action)."""
    obj = parse_json(text)
    reply = _s(obj.get("reply"), 2000)
    data = obj.get("data") if isinstance(obj.get("data"), dict) else None
    act = obj.get("action") if isinstance(obj.get("action"), dict) else None
    action = None
    if act and act.get("kind") in ACTION_KINDS and _s(act.get("topic"), 300):
        action = {"kind": act["kind"], "topic": _s(act.get("topic"), 300)}
    if not reply and data is None:
        raise ValueError("empty reply")
    return reply, data, action


FORMATS = ("reels", "carousel", "stories", "post")
PRIORITIES = ("high", "medium", "low")


def plan_prompt(lang: str, goal: str, days: int) -> str:
    language = LANG_NAMES.get(lang, "Russian")
    return f"""You are a senior Instagram content strategist for small businesses in Central Asia.
Goal: {GOALS.get(goal, GOALS["sell"])}.
Write everything in {language}. Natural spoken language.
{HOOK_RULES}
Task: a {days}-day Instagram content plan for THIS business (one item per day).
- Mix formats sensibly: mostly "reels", some "carousel", some "stories", rarely "post". Never the same topic twice.
- Mix purposes: reach (new people), trust (expertise, reviews, behind the scenes) and sales (offer, product, price) —
  about 40% / 35% / 25%, sales posts never 3 days in a row.
- Every day: a concrete topic (not a category like "tips"), a ready hook for it, and a short CTA.
- "strategy": 2-3 sentences explaining the logic of the plan.
Return ONLY JSON, no markdown:
{{"title": "...", "strategy": "...", "days": [{{"day": 1, "format": "reels|carousel|stories|post",
"purpose": "reach|trust|sales", "topic": "...", "hook": "...", "cta": "..."}}]}}"""


def audit_prompt(lang: str) -> str:
    language = LANG_NAMES.get(lang, "Russian")
    return f"""You are a senior Instagram growth consultant auditing a small business account.
You get the profile (name, bio, website, counts) and the latest posts with likes and comments.
Write everything in {language}. Be specific and practical: refer to real posts and numbers you see, no generic advice.
Engagement = (likes + comments) / followers per post; judge it for the account size.
Return ONLY JSON, no markdown:
{{"title": "Audit @username", "score": 0-100, "summary": "3-4 sentences: overall state and the main opportunity",
"stats": {{"avg_likes": number, "avg_comments": number, "engagement": "x.x%", "posts_per_week": number}},
"strengths": ["3-5 short points"],
"issues": [{{"problem": "...", "fix": "a concrete action", "priority": "high|medium|low"}}],
"bio": ["3 improved bio variants, max 150 characters each, with a clear offer and call to action"],
"best": [{{"post": "short quote of the caption or its type/date", "why": "why it worked"}}],
"next_steps": ["5 actions for the next 2 weeks, most important first"]}}"""


def review_prompt(lang: str) -> str:
    language = LANG_NAMES.get(lang, "Russian")
    return f"""You are a senior Reels editor and content strategist for small businesses in Central Asia.
You see several frames of the owner's video in order (first frame = first second) and, if given, the script/voiceover and caption.
Write everything in {language}. Be honest and specific; refer to what is actually visible in the frames.
{HOOK_RULES}
Judge: hook (first 1-2 seconds: does it stop the scroll?), structure and pacing, visual quality (light, framing,
text on screen, readability), emotion/value, and the CTA. Scores are 0-10.
Return ONLY JSON, no markdown:
{{"title": "short name of the video", "score": 0-100,
"summary": "2-3 sentences: overall verdict",
"parts": [{{"name": "Hook|Structure|Visual|Value|CTA (in the output language)", "score": 0-10, "comment": "..."}}],
"improvements": ["4-6 concrete changes, most important first"],
"hooks": ["3 stronger hooks for this video"],
"script": [{{"time": "0-3 s", "visual": "...", "voice": "...", "text": "on-screen text, max 6 words"}}],
"caption": "improved caption, 2-5 short lines", "hashtags": ["#..."]}}"""


def profile_text(profile: dict, media: list[dict]) -> str:
    lines = [f"Username: @{profile.get('username', '')}", f"Name: {profile.get('name', '')}",
             f"Bio: {profile.get('biography') or '(not available)'}", f"Website: {profile.get('website') or '-'}",
             f"Followers: {profile.get('followers_count', 0)}, following: {profile.get('follows_count', 0)}, "
             f"posts: {profile.get('media_count', 0)}", "", "Latest posts (newest first):"]
    for m in media[:25]:
        cap = " ".join((m.get("caption") or "").split())[:160]
        kind = m.get("media_product_type") or m.get("media_type") or ""
        lines.append(f"- {str(m.get('timestamp', ''))[:10]} {kind}: likes {m.get('like_count', '?')}, "
                     f"comments {m.get('comments_count', '?')} — {cap or '(no caption)'}")
    return "\n".join(lines)


def _num(v, lo: float = 0, hi: float = 100):
    try:
        return max(lo, min(hi, round(float(v), 1)))
    except (TypeError, ValueError):
        return None


def _strs(v, n: int, k: int) -> list[str]:
    return [_s(x, n) for x in (v if isinstance(v, list) else []) if isinstance(x, (str, int, float)) and _s(x, n)][:k]


def normalize_extra(kind: str, data: dict) -> dict:
    title = _s(data.get("title"), 120)
    if kind == "plan":
        days = []
        for i, d in enumerate(data.get("days") or []):
            if isinstance(d, dict) and _s(d.get("topic"), 300):
                days.append({"day": i + 1, "format": d.get("format") if d.get("format") in FORMATS else "reels",
                             "purpose": d.get("purpose") if d.get("purpose") in ("reach", "trust", "sales") else "reach",
                             "topic": _s(d.get("topic"), 300), "hook": _s(d.get("hook"), 300), "cta": _s(d.get("cta"), 200)})
        if not days:
            raise ValueError("no days")
        return {"title": title, "strategy": _s(data.get("strategy"), 800), "days": days[:31]}
    if kind == "audit":
        issues = [{"problem": _s(x.get("problem"), 300), "fix": _s(x.get("fix"), 400),
                   "priority": x.get("priority") if x.get("priority") in PRIORITIES else "medium"}
                  for x in (data.get("issues") or []) if isinstance(x, dict) and _s(x.get("problem"), 300)][:10]
        best = [{"post": _s(x.get("post"), 200), "why": _s(x.get("why"), 300)}
                for x in (data.get("best") or []) if isinstance(x, dict) and _s(x.get("why"), 300)][:5]
        st = data.get("stats") if isinstance(data.get("stats"), dict) else {}
        out = {"title": title, "score": _num(data.get("score")), "summary": _s(data.get("summary"), 1000),
               "stats": {"avg_likes": _num(st.get("avg_likes"), 0, 10**7), "avg_comments": _num(st.get("avg_comments"), 0, 10**7),
                         "engagement": _s(st.get("engagement"), 12), "posts_per_week": _num(st.get("posts_per_week"), 0, 100)},
               "strengths": _strs(data.get("strengths"), 300, 6), "issues": issues, "bio": _strs(data.get("bio"), 220, 3),
               "best": best, "next_steps": _strs(data.get("next_steps"), 300, 7)}
        if not (out["summary"] or issues):
            raise ValueError("empty audit")
        return out
    # review
    parts = [{"name": _s(x.get("name"), 40), "score": _num(x.get("score"), 0, 10), "comment": _s(x.get("comment"), 500)}
             for x in (data.get("parts") or []) if isinstance(x, dict) and _s(x.get("name"), 40)][:6]
    script = [{"time": _s(x.get("time"), 20), "visual": _s(x.get("visual"), 300), "voice": _s(x.get("voice"), 400),
               "text": _s(x.get("text"), 80)} for x in (data.get("script") or []) if isinstance(x, dict)
              and (x.get("voice") or x.get("visual"))][:15]
    if not (parts or _s(data.get("summary"), 10)):
        raise ValueError("empty review")
    return {"title": title, "score": _num(data.get("score")), "summary": _s(data.get("summary"), 800), "parts": parts,
            "improvements": _strs(data.get("improvements"), 300, 8), "hooks": _strs(data.get("hooks"), 300, 5),
            "script": script, "caption": _caption(data)[0], "hashtags": _caption(data)[1]}


def user_prompt(topic: str, business: str, catalog: str, captions: list[str], username: str, product: str) -> str:
    return _context(business, catalog, captions, username, product) + "\n\nTopic / idea from the owner:\n" + (topic or "(choose the best topic yourself)")


LIST_KEY = {"hooks": "hooks", "reels": "scenes", "carousel": "slides"}


def parse_json(text: str, kind: str = "") -> dict:
    """Model javobidan JSON: ``` o'ramlari, oldi-ketidagi matn va satr ichidagi yangi qatorlarga chidamli."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
    starts = [i for i in (raw.find("{"), raw.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no json")
    start = min(starts)
    end = raw.rindex("}" if raw[start] == "{" else "]") + 1
    data = json.loads(raw[start:end], strict=False)
    if isinstance(data, list):  # ba'zan model faqat ro'yxatni qaytaradi
        data = {LIST_KEY.get(kind, "items"): data}
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _s(v, n: int) -> str:
    return str(v or "").strip()[:n]


MAX_TAGS = 5


def _tags(v, extra: list[str] | None = None) -> list[str]:
    items = v if isinstance(v, list) else str(v or "").replace(",", " ").split()
    out: list[str] = []
    for t in [*items, *(extra or [])]:
        t = "".join(str(t).split()).strip(",.")
        if not t.strip("#"):
            continue
        t = t if t.startswith("#") else "#" + t
        if t.lower() not in (x.lower() for x in out):  # takror (katta-kichik harfdan qat'i nazar) — bir marta
            out.append(t[:40])
    return out[:MAX_TAGS]


def _caption(data: dict) -> tuple[str, list[str]]:
    """Izohdan faqat heshteglardan iborat qatorlarni ajratadi — aks holda nusxalashda heshteglar 2 marta chiqadi."""
    keep, tags = [], []
    for line in str(data.get("caption") or "").splitlines():
        words = line.split()
        if words and all(w.startswith("#") for w in words):
            tags += words
        else:
            keep.append(line)
    return _s(chr(10).join(keep), 2200), _tags(data.get("hashtags"), tags)


def _icon(v) -> str:
    v = str(v or "").strip().lower()
    return v if v in ICONS else ""


def _img(v) -> str:
    v = str(v or "")
    return v if BG_IMAGE.match(v) else ""  # faqat serverimizga yuklangan rasm


def _badges(v) -> list[dict]:
    out = []
    for b in v if isinstance(v, list) else []:
        if isinstance(b, str):
            b = {"text": b}
        if isinstance(b, dict) and _s(b.get("text"), 60):
            out.append({"icon": _icon(b.get("icon")) or "check", "text": _s(b.get("text"), 60)})
    return out[:6]


def normalize(kind: str, data: dict, slides: int = 7, template: str = "") -> dict:
    """AI javobini xavfsiz va bir xil ko'rinishga keltiradi."""
    if kind == "carousel" and template_id(template):
        return normalize_template(data, slides, template_id(template))
    if kind in ("plan", "audit", "review"):
        return normalize_extra(kind, data)
    title = _s(data.get("title"), 120)
    if kind == "hooks":
        hooks = []
        for h in data.get("hooks") or []:
            h = h if isinstance(h, dict) else {"text": h}
            if _s(h.get("text"), 300):
                hooks.append({"text": _s(h.get("text"), 300), "type": _s(h.get("type"), 20), "why": _s(h.get("why"), 300)})
        if not hooks:
            raise ValueError("no hooks")
        return {"title": title, "hooks": hooks[:15]}
    if kind == "reels":
        scenes = []
        for sc in data.get("scenes") or []:
            if isinstance(sc, dict) and (sc.get("voice") or sc.get("visual")):
                scenes.append({"time": _s(sc.get("time"), 20), "visual": _s(sc.get("visual"), 400),
                               "voice": _s(sc.get("voice"), 600), "text": _s(sc.get("text"), 120)})
        if not scenes:
            raise ValueError("no scenes")
        hooks = [_s(h if not isinstance(h, dict) else h.get("text"), 300) for h in (data.get("hooks") or [])]
        return {"title": title, "duration": _s(data.get("duration"), 20), "hooks": [h for h in hooks if h][:5],
                "scenes": scenes[:20], "cta": _s(data.get("cta"), 300), "caption": _caption(data)[0],
                "hashtags": _caption(data)[1], "tips": [_s(x, 200) for x in (data.get("tips") or []) if _s(x, 200)][:5]}
    out = []
    for sl in data.get("slides") or []:
        if not isinstance(sl, dict):
            continue
        items = [_s(x, 160) for x in (sl.get("items") or []) if isinstance(x, (str, int, float)) and _s(x, 160)][:7]
        if not (sl.get("title") or sl.get("body") or items):
            continue
        layout = str(sl.get("layout") or "")
        row = {"layout": layout if layout in LAYOUTS else "", "title": _s(sl.get("title"), 120),
               "body": _s(sl.get("body"), 400), "items": items, "big": _s(sl.get("big"), 40 if layout == "poster" else 16),
               "highlight": _s(sl.get("highlight"), 60), "emoji": _s(sl.get("emoji"), 8),
               "tone": sl.get("tone") if sl.get("tone") in ("pos", "neg") else ""}
        # ixtiyoriy maydonlar — faqat qiymati borlari (JSON ixcham qolsin)
        extra = {"icon": _icon(sl.get("icon")), "image": _img(sl.get("image")), "kicker": _s(sl.get("kicker"), 40),
                 "note": _s(sl.get("note"), 160), "note_icon": _icon(sl.get("note_icon")), "badges": _badges(sl.get("badges"))}
        row.update({k: v for k, v in extra.items() if v})
        out.append(row)
    if not out:
        raise ValueError("no slides")
    single = len(out) == 1 or slides == 1
    out = out[:1] if single else out[:max(2, min(slides + 2, 12))]
    # yaroqsiz yoki bo'sh turlarni mazmunga qarab tuzatamiz
    for i, sl in enumerate(out):
        lay = sl["layout"]
        last = i == len(out) - 1
        if single:
            lay = lay if lay in ("poster", "hero", "cover", "photo") else "poster"
        elif i == 0 and lay not in ("hero", "photo", "poster"):
            lay = "hero"  # muqova doim rasm bilan
        elif last and i > 0 and lay not in ("cta", "poster"):
            lay = "cta"
        elif lay in ("list", "steps") and len(sl["items"]) < 2 or lay == "compare" and len(sl["items"]) != 2:
            lay = "text"
        elif lay == "number" and not sl["big"]:
            lay = "text"
        elif lay == "features" and len(sl.get("badges", [])) < 2:
            if len(sl["items"]) >= 2:  # bandlar bor — ikonkali kartochkaga aylantiramiz
                sl["badges"] = [{"icon": "check", "text": x[:60]} for x in sl["items"][:6]]
            else:
                lay = "text"
        elif lay in ("cover", "cta", "") and 0 < i and not last:
            lay = "list" if len(sl["items"]) >= 2 else "text"
        sl["layout"] = lay
        if not sl.get("icon"):
            sl["icon"] = DEFAULT_ICON.get(lay, "sparkles")
        sl["emoji"] = ""  # emoji o'rniga ikonka — toza, professional ko'rinish
    st = data.get("style") if isinstance(data.get("style"), dict) else {}
    style = {"palette": st.get("palette") if st.get("palette") in PALETTES else "brand",
             "font": st.get("font") if st.get("font") in FONTS else "modern",
             "decor": st.get("decor") if st.get("decor") in DECORS else "blobs",
             "bg": st.get("bg") if st.get("bg") in BGS else "gradient"}
    img = _img(st.get("bg_image"))
    if style["bg"] == "photo":
        if img:
            style["bg_image"] = img
        else:
            style["bg"] = "gradient"
    for k in ("photo", "logo"):  # umumiy rasm (odam / mahsulot) va logotip
        if _img(st.get(k)):
            style[k] = _img(st.get(k))
    return {"title": title, "style": style, "slides": out, "caption": _caption(data)[0],
            "hashtags": _caption(data)[1]}
