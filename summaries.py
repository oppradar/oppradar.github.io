#!/usr/bin/env python3
"""One-line summaries for Radar leads. Python 3.9, standard library only.

A small local model writes the sentence. Categories, flags, budgets, ranking
and filtering are untouched. Any failure is logged and ignored so the site
still builds.

Model: Qwen2.5-1.5B-Instruct, Q4_K_M GGUF, Apache-2.0.
Llama 3.2 was not used: its community licence requires a "Built with Llama"
credit on a product or service that contains the model materials.
"""
import argparse
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import rank

ROOT = Path(__file__).resolve().parent

# Qwen2.5-1.5B-Instruct Q4_K_M. Apache-2.0. Pinned llama.cpp build b13265.
PROMPT_VER = "v3"
MAX_NEW = 40                  # new leads inferred per run
PER_LEAD_TIMEOUT = 25         # seconds for one completion
WALL_BUDGET = 200             # seconds of inference, then stop and keep the site
SERVER_START_TIMEOUT = 60
SOURCE_CHARS = 1600
MAX_WORDS = 24                # drop anything clearly over "about 20 words"
MAX_CHARS = 140
FALLBACK_CHARS = 90
PORT = 8099

SYSTEM = (
    "Name the deliverable in a short noun phrase. Put the deliverable first. "
    "Add only specifics written in the post: platform, scope, and a budget if one is stated. "
    "Do not start with They, I, or We. Do not say want, need, or looking for. "
    "Do not answer the client. No marketing words. No emoji. "
    "One line, at most 16 words. Output the phrase only."
)
STRICT = (
    "Reply with one noun phrase of at most 8 words. "
    "The first word is the thing to build or fix. "
    "Do not repeat the title. Use only words from the post. "
    "No They, I, or We. Output the phrase only."
)
EXAMPLES = (
    ("Title: Looking to hire a consultant\n\nPost:\n"
     "Looking to hire a consultant to audit and clean up our data and workflows in Airtable.",
     "Airtable audit and clean-up of data and workflows"),
    ("Title: Revamp my Squarespace site\n\nPost:\n"
     "Looking for someone to revamp my janky Squarespace site for the rock choir.",
     "Squarespace site revamp for a rock choir"),
    ("Title: E-commerce site for taxidermy displays\n\nPost:\n"
     "Create a Shopify store to sell taxidermy plaques and displays. Budget $250 - $750.",
     "Shopify store for taxidermy plaques and displays"),
    ("Title: Customer support chatbot\n\nPost:\n"
     "I need an AI chatbot that answers customer support messages on our website.",
     "AI chatbot for customer support messages"),
)

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
# Longer currency prefixes first so C$ is not read as $.
CUR = re.compile(
    r"(?i)(us\$|nz\$|a\$|c\$|[$£€₹])\s*(\d[\d,]*(?:\.\d+)?)\s*([kK])?"
    r"|(\d[\d,]*(?:\.\d+)?)\s*([kK])?\s*"
    r"(usd|gbp|eur|inr|cad|aud|nzd|dollars?|pounds?|euros?|rupees?)\b"
)
FAMILY = {
    "$": "usd", "us$": "usd", "usd": "usd", "dollar": "usd", "dollars": "usd",
    "£": "gbp", "gbp": "gbp", "pound": "gbp", "pounds": "gbp",
    "€": "eur", "eur": "eur", "euro": "eur", "euros": "eur",
    "₹": "inr", "inr": "inr", "rupee": "inr", "rupees": "inr",
    "c$": "cad", "cad": "cad",
    "a$": "aud", "aud": "aud",
    "nz$": "nzd", "nzd": "nzd",
}


def canon(raw):
    raw = raw.replace(",", "")
    if "." in raw:
        whole, frac = raw.split(".", 1)
        frac = frac.rstrip("0")
        raw = whole if not frac else whole + "." + frac
    return raw


def _digits(text):
    return re.sub(r"(?<=\d),(?=\d)", "", text or "")


def number_present(token, source):
    """True when this numeric token appears in the source text."""
    src = _digits(source)
    if re.search(r"(?<!\d)" + re.escape(token) + r"(?!\d)", src):
        return True
    try:
        want = float(token)
    except ValueError:
        return False
    for match in re.finditer(r"\d+(?:\.\d+)?", src):
        try:
            if float(match.group()) == want:
                return True
        except ValueError:
            continue
    return False


def currency_amounts(text):
    found = set()
    for match in CUR.finditer(text or ""):
        if match.group(1):
            family = FAMILY[match.group(1).lower()]
            number, kilo = match.group(2), match.group(3)
        else:
            family = FAMILY[match.group(6).lower()]
            number, kilo = match.group(4), match.group(5)
        found.add((family, canon(number), bool(kilo)))
    return found


def has_emoji(text):
    for ch in text:
        code = ord(ch)
        if (0x1F000 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF
                or 0x2300 <= code <= 0x23FF or 0x2B00 <= code <= 0x2BFF
                or code in (0xFE0F, 0x200D) or 0x1F1E6 <= code <= 0x1F1FF):
            return True
    return False


def unwrap_summary(raw):
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text:
        return ""
    line = text.splitlines()[0].strip()
    line = re.sub(r"^(?:summary|sentence)\s*:\s*", "", line, flags=re.I)
    if len(line) >= 2 and line[0] == line[-1] and line[0] in "\"'`*":
        line = line[1:-1].strip()
    return re.sub(r"\s+", " ", line).strip()


def strip_opener(line):
    line = re.sub(
        r"^(?:(?:they|we|i)(?:'m|'re|\s+am|\s+are)?\s+)?"
        r"(?:am\s+looking\s+for|are\s+looking\s+for|looking\s+for(?:\s+someone\s+to)?|"
        r"looking\s+to(?:\s+hire)?|want|wants|need|needs|please)\s+(?:to\s+)?(?:(?:a|an|the)\s+)?",
        "",
        line or "",
        flags=re.I,
    ).strip()
    line = re.sub(
        r"(?i)^(?:experienced|skilled)\s+(?:(?:web|wordpress|ios|senior|a|an)\s+)?"
        r"(?:developer|designer|engineer)s?\s+to\s+",
        "",
        line,
    ).strip()
    line = re.sub(r"(?i)^help(?:ing)?(?:\s+with)?\s+", "", line).strip()
    line = re.sub(r"(?i)^(?:my|some)\s+", "", line).strip()
    if line[:1].isalpha() and line[:1].islower():
        line = line[0].upper() + line[1:]
    return line


def clean_summary(raw):
    return strip_opener(unwrap_summary(raw))


def _plain(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).split())


# Words that may appear in a summary even when the post does not say them.
# Everything else has to be in the title or the body, after light stemming.
FRAME = {
    "a", "an", "the", "they", "them", "their", "to", "for", "of", "and", "or",
    "with", "on", "in", "into", "from", "at", "by", "as", "is", "are", "be",
    "want", "wants", "need", "needs", "needed", "help", "helps", "someone",
    "somebody", "this", "that", "it", "its", "who", "tender",
    "like", "using", "via", "across", "within", "without", "over", "under",
    "between", "about", "per", "also", "just", "more", "other", "both", "your",
    "our", "than", "then", "up", "out", "all", "any", "each", "where", "when",
    "while", "plus", "including", "such", "same", "another", "through", "around",
    "after", "before",
}
# Irregular pairs. Each side is grounded when the other is in the post.
IRREGULAR = {"built": "build", "made": "make", "paid": "pay"}
# A platform named in the title must stay in the model line. "make" alone is a verb.
TOOL_RE = re.compile(
    r"(?i)\b(n8n|shopify|wordpress|webflow|bubble|zapier|airtable|kajabi|opencart|"
    r"squarespace|woocommerce|wix|hubspot|elementor|gohighlevel|integromat|make\.com)\b"
)
PRICE_RE = re.compile(
    r"(?i)(?:us\$|nz\$|a\$|c\$|[$£€₹])\s*\d[\d,]*(?:\.\d+)?(?:\s*[kK])?"
    r"(?:\s*(?:[-–—]|to)\s*(?:(?:us\$|nz\$|a\$|c\$|[$£€₹])\s*)?\d[\d,]*(?:\.\d+)?(?:\s*[kK])?)?"
    r"(?:\s*/\s*(?:hr|hour))?"
    r"(?:\s*(?:usd|gbp|eur|aud|cad|nzd|inr))?"
    r"|\b\d[\d,]*(?:\.\d+)?(?:\s*[kK])?(?:\s*(?:[-–—]|to)\s*\d[\d,]*(?:\.\d+)?)?(?:\s*/\s*(?:hr|hour))?\s*"
    r"(?:usd|gbp|eur|aud|cad|nzd|inr|dollars?|pounds?|euros?)\b"
    r"|[$£€]\s*/\s*(?:hr|hour)"
)
TENDER_SOURCES = {"contracts finder", "find a tender", "ted", "freetender", "canadabuys"}


def stem(word):
    """Case-folded stem: plural, -ing and -ed only."""
    w = (word or "").casefold()
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
        if len(w) > 2 and w[-1] == w[-2]:
            w = w[:-1]
        return w
    if len(w) > 4 and w.endswith("ied"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
        if len(w) > 2 and w[-1] == w[-2]:
            w = w[:-1]
        return w
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def content_words(text):
    return re.findall(r"[a-z0-9]+", (text or "").casefold())


def word_forms(word):
    """Spelling variants of one word: plurals, -ing/-ed, -er, and -ion."""
    w = (word or "").casefold()
    forms = {w, stem(w)}
    if w in IRREGULAR:
        forms.add(IRREGULAR[w])
    if len(w) > 6 and w.endswith("ion"):
        root = w[:-3]
        forms.add(root)
        if root.endswith("t"):
            forms.add(root + "e")
        else:
            forms.add(root + "t")
            if root.endswith("s") and len(root) > 4:
                forms.add(root[:-1] + "t")
    for suf, extra in (("ing", "e"), ("ed", "e"), ("er", ""), ("or", ""), ("ment", "")):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            root = w[:-len(suf)]
            forms.add(root)
            forms.add(stem(root))
            if extra:
                forms.add(root + extra)
    return {form for form in forms if form}


def known_forms(source):
    text = source or ""
    words = set(content_words(text))
    words.update(content_words(text.replace("-", "")))
    known = set()
    for word in words:
        known.update(word_forms(word))
    return known


def ungrounded(summary, source):
    """First content word in the summary whose stem is not in the post, or ''."""
    known = known_forms(source)
    for word in content_words(summary):
        if word.isdigit() or len(word) <= 1 or word in FRAME or stem(word) in FRAME:
            continue
        if not (word_forms(word) & known):
            return word
    return ""


def named_tools(text):
    return {match.group(1).casefold() for match in TOOL_RE.finditer(text or "")}


def tool_problem(line, title, body):
    """A platform named in the title has to appear in the model line."""
    if named_tools(title) - named_tools(line):
        return "dropped a named tool"
    return ""


def strip_prices(text):
    """Remove currency amounts. Phase numbers and versions stay."""
    original = text or ""
    cleaned = PRICE_RE.sub(" ", original)
    if cleaned == original:
        return re.sub(r"\s+", " ", original).strip()
    cleaned = re.sub(r"\(\s*\)", " ", cleaned)
    cleaned = re.sub(r"\(\s*,\s*", "(", cleaned)
    cleaned = re.sub(r",\s*\)", ")", cleaned)
    cleaned = re.sub(r",\s*,", ",", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = cleaned.strip(" ,;:.-–—")
    cleaned = re.sub(r"(?i)\s+for$", "", cleaned)
    return cleaned.strip(" ,;:.-–—")


def role_blocked(kind, title, body):
    """True when rank.assess would drop this as a staffing or role post.

    Same patterns and the same one-off exception. Tenders are exempt there too.
    """
    if kind in rank.TENDER_KINDS:
        return False
    title = title or ""
    body = body or ""
    content = body if body.startswith(title) else title + " " + body
    folded = content.casefold().replace("’", "'")
    head = title.casefold()
    words = rank.NEGATED.sub(" ", rank.TAGS.sub(")", folded))
    if rank.ONE_OFF.search(words):
        return False
    return bool(
        rank.PROJECTS_TITLE.search(head)
        or (rank.ROLE_TITLE.search(head) and rank.ROLE_EVIDENCE.search(words[:700]))
        or rank.STAFFING_WORDS.search(words[:600]))


def is_tender(lead):
    if (lead.get("kind") or "") in rank.TENDER_KINDS:
        return True
    source = (lead.get("source") or "").split(" / ")[0].casefold()
    return source in TENDER_SOURCES


def _clip(text, words=MAX_WORDS, chars=MAX_CHARS):
    parts = (text or "").split()
    if len(parts) > words:
        text = " ".join(parts[:words])
    text = text.strip()
    if len(text) > chars:
        cut = text[:chars - 1]
        text = cut.rsplit(" ", 1)[0] if " " in cut else cut
        text = text.rstrip(" ,;:-") + "…"
    return text.strip()


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
DELIVERABLE = re.compile(
    r"(?i)\b(?:websites?|sites?|apps?|applications?|stores?|shops?|shopify|wordpress|squarespace|"
    r"woocommerce|elementor|crms?|workflows?|automations?|chatbots?|pages?|systems?|platforms?|"
    r"integrations?|bots?|portals?|dashboards?|bookings?|forms?|n8n|airtable|hubspot|gohighlevel|"
    r"migrations?|redesigns?|revamps?|storefronts?|ivrs?|landings?|designs?)\b"
)
CHATTER = re.compile(
    r"(?i)\b(?:repost(?:ing|ed)?|as i now have|thank(?:s| you)|dm me|please help|"
    r"anyone (?:know|got)|^(?:hi|hello|hey)\b)"
)


def short_date(value):
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", value or "")
    if not match:
        return ""
    month = int(match.group(2))
    if not 1 <= month <= 12:
        return ""
    return "%d %s" % (int(match.group(3)), MONTHS[month - 1])


def parse_buyer(title, body):
    """Buyer name when the notice states one. Empty when it does not."""
    text = body or ""
    match = re.search(r"(?i)\btender from\s+(.+?)\s+in\s+[A-Za-z]", text)
    if match:
        return match.group(1).strip(" .")
    match = re.search(
        r"[-–—]\s*([A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){0,5})\s+requires\b", text)
    if match:
        return match.group(1).strip()
    match = re.search(
        r"\b([A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){1,5})\s+requires\b", text)
    if match and match.group(1).lower() not in ("an", "the"):
        return match.group(1).strip()
    return ""


def tender_summary(lead):
    """Buyer, country, stated value and closing date. Never 'Tender: <title>'."""
    title = lead.get("title") or ""
    body = lead.get("text") or ""
    buyer = (lead.get("buyer") or "").strip() or parse_buyer(title, body)
    countries = lead.get("countries") or []
    country = countries[0] if countries else ""
    amounts = lead.get("amounts") or []
    value = (amounts[0] or "").strip() if amounts else ""
    when = short_date(lead.get("deadline") or "")
    bits = []
    who = ", ".join(part for part in (buyer, country) if part)
    if who and (buyer or country):
        bits.append(who)
    if value:
        bits.append(value)
    if when:
        bits.append("closes " + when)
    if buyer or value or when:
        return " · ".join(bits), "tender"
    sentence, via = choose_fallback(title, body)
    if via == "fallback":
        return sentence, "fallback"
    return title_deliverable(title), "title"


def _emoji_char(ch):
    code = ord(ch)
    return (0x1F000 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF
            or 0x2300 <= code <= 0x23FF or 0x2B00 <= code <= 0x2BFF
            or code in (0xFE0F, 0x200D) or 0x1F1E6 <= code <= 0x1F1FF)


def _scrub(text):
    text = text or ""
    text = re.sub(r"(?i)\btender from\b[^.]*\.\s*see the notice\b[^.]*\.?", " ", text)
    text = re.sub(r"(?i)\bsee the notice for eligibility and submission details\.?", " ", text)
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)
    text = re.sub(r"(?:^|\s)#\w+", " ", text)
    text = "".join(ch for ch in text if not _emoji_char(ch))
    text = re.sub(r"!+", "", text)
    text = re.sub(
        r"(?i)^(?:hi all|hello all|hello|hi there|hey there|hey everyone|hi everyone|"
        r"hi folks|hey folks|hi everyone|dear all|good morning|good afternoon)\b[,!.\s]*",
        "",
        text.strip(),
    )
    return re.sub(r"\s+", " ", text).strip(" -–—")


def content_count(sentence):
    skip = FRAME | {"i", "im", "am", "we", "my", "our", "me", "just", "really", "very", "so",
                    "also", "now", "have", "has", "had", "more", "time", "after", "been", "able",
                    "only", "here", "there", "please", "thanks", "thank", "this", "that"}
    count = 0
    for word in content_words(sentence):
        if word.isdigit() or word in skip or stem(word) in skip:
            continue
        count += 1
    return count


def is_chatter(sentence):
    """Skip greetings, meta, thin lines, and first person with no deliverable."""
    if not (sentence or "").strip():
        return True
    if CHATTER.search(sentence):
        return True
    if re.search(r"(?i)\b(i|i'm|i am|my|we|we're|we are|our)\b", sentence) and not DELIVERABLE.search(sentence):
        return True
    if content_count(sentence) < 5 and not DELIVERABLE.search(sentence):
        return True
    return False


def clip_fallback(text):
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if len(text) <= FALLBACK_CHARS:
        return text
    cut = text[:FALLBACK_CHARS - 1]
    cut = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return cut.rstrip(" ,;:-") + "…"


# Backup lines written by the title-first rule. Model and tender rows omit this,
# so a warm v3 cache keeps those lines and only old body backups are rewritten.
BACKUP_MARK = "t1"
# A cleaned title this short, or one of these leftovers, is not a useful backup.
VAGUE_TITLES = {"need help", "project", "website", "help needed", "small job"}
_TITLE_FILLER = re.compile(
    r"(?i)^(?:need help with|looking for(?:\s+(?:a|an|someone to))?|i need|we need|urgent)\b[:\s,.-]*"
)


def title_deliverable(title):
    """Cleaned title: filler, trailing !!! and bracketed asides removed, then sentence-cased."""
    text = _scrub(title)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"(?i)\((?:e\.g\.|i\.e\.|eg\.|ie\.)[^)]*\)", " ", text)
    text = re.sub(r"\(([^)]{0,40})\)", r" \1 ", text)
    text = re.sub(r"\([^)]+\)", " ", text)
    text = re.sub(r"\b[A-Z]{1,10}\d{2,}\b", " ", text)
    text = re.sub(r"^[A-Z]{2,5}\s*[-–—]\s*", "", text.strip())
    for _ in range(4):
        nxt = _TITLE_FILLER.sub("", text).strip()
        if nxt == text:
            break
        text = nxt
    text = strip_opener(text)
    text = re.sub(r"\s+", " ", text).strip(" -–—,.:;")
    if text[:1].isalpha() and text[:1].islower():
        text = text[0].upper() + text[1:]
    return text


def title_is_vague(text):
    """True when the cleaned title is too thin to stand in for a summary."""
    plain = re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).strip()
    if not plain or plain in VAGUE_TITLES:
        return True
    words = [word for word in content_words(text) if word not in FRAME and not word.isdigit()]
    return len(words) < 3


def body_sentence(title, body):
    """A cleaned sentence from the post, when the title itself says too little."""
    text = _scrub(body)
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        sentence = re.sub(r"(?i)^(however|also|and)\b[, ]*", "", sentence).strip()
        if not sentence or is_chatter(sentence):
            continue
        line = naturalise(strip_opener(sentence), (title or "") + "\n" + (body or ""))
        if not line or is_chatter(line) or not DELIVERABLE.search(line):
            continue
        if overlaps_title(line, title):
            continue
        return clip_fallback(line)
    return ""


def overlaps_title(summary, title):
    """True when more than 80% of the summary's content words are in the title."""
    words = [word for word in content_words(summary) if word not in FRAME and not word.isdigit()]
    if not words:
        return False
    title_words = set(content_words(title))
    title_stems = {stem(word) for word in title_words}
    hits = sum(1 for word in words if word in title_words or stem(word) in title_stems)
    return hits / float(len(words)) > 0.8


def naturalise(line, source):
    """Turn 'migrate my X to Y' into a noun phrase when those words are in the post."""
    match = re.match(r"(?i)^migrate (?:my|our|a) (.+?) to (.+?)\.?$", line or "")
    if match:
        noun = "%s migration to %s" % (match.group(1).strip(), match.group(2).strip(" ."))
        extra = ungrounded(noun, source)
        if extra in ("", "migration"):
            return noun[0].upper() + noun[1:]
        return "Migrate a %s to %s" % (match.group(1).strip(), match.group(2).strip(" ."))
    return re.sub(r"(?i)\b(?:my|our)\b", "a", line or "")


def choose_fallback(title, body):
    """Cleaned title, or a body sentence when that title is vague.

    A near-copy of the title is allowed here. The model path still rejects one.
    """
    cleaned = clip_fallback(title_deliverable(title))
    if cleaned and not title_is_vague(cleaned):
        return cleaned, "title"
    sentence = body_sentence(title, body)
    if sentence:
        return sentence, "fallback"
    if cleaned:
        return cleaned, "title"
    return "Project", "title"


def fallback_summary(title, body):
    return choose_fallback(title, body)[0]


def settle(lead):
    """A summary that does not need the model, or None when the model should write it."""
    title = lead.get("title") or ""
    text = lead.get("text") or ""
    if is_tender(lead):
        return tender_summary(lead)
    if role_blocked(lead.get("kind") or "", title, text):
        line, via = choose_fallback(title, text)
        return line, via
    return None


def accept(summary, title, source):
    """Return (sentence, '') to show, or ('', reason) to show nothing."""
    plain = unwrap_summary(summary)
    if _plain(plain) and _plain(plain) == _plain(title):
        return "", "repeats the title"
    blob = (title or "") + "\n" + (source or "")
    line = naturalise(strip_opener(plain), blob)
    if not line or not re.search(r"[A-Za-z]", line):
        return "", "empty"
    if not any(word not in FRAME and stem(word) not in FRAME and not word.isdigit()
               for word in content_words(line)):
        return "", "empty"
    if has_emoji(line):
        return "", "emoji"
    if "?" in line:
        return "", "asks a question"
    if len(line.split()) > MAX_WORDS or len(line) > MAX_CHARS:
        return "", "too long"
    if _plain(line) == _plain(title) or overlaps_title(line, title):
        return "", "repeats the title"
    line = strip_prices(line)
    if not line or not re.search(r"[A-Za-z]", line):
        return "", "empty"
    if _plain(line) == _plain(title) or overlaps_title(line, title):
        return "", "repeats the title"
    for match in NUM.finditer(line):
        token = canon(match.group())
        if not number_present(token, blob):
            return "", "number %s not in the post" % match.group()
    missing = ungrounded(line, blob)
    # "migration" is the noun form of "migrate" when the post already says migrate.
    if missing == "migration" and re.search(r"(?i)\bmigrat", blob):
        missing = ""
    if missing:
        return "", "word %s not in the post" % missing
    problem = tool_problem(line, title, source)
    if problem:
        return "", problem
    return line, ""


def load_cache(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf8"))
        leads = data.get("leads") if isinstance(data, dict) else None
        return leads if isinstance(leads, dict) else {}
    except Exception:
        return {}


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf8")
    tmp.replace(path)


def save_cache(path, leads):
    atomic_write(path, json.dumps({"v": PROMPT_VER, "leads": leads}, ensure_ascii=False, indent=1))


def cached(entry):
    """A finished attempt. An unfinished fallback is shown but tried again next run.

    Model and tender lines from the v3 cache stay. A body backup from before the
    title-first rule does not, so it can be rewritten without a new cache key.
    """
    if not (isinstance(entry, dict) and entry.get("v") == PROMPT_VER and "summary" in entry):
        return False
    if not entry.get("done", True):
        return False
    if entry.get("reason") in ("fallback", "title") and entry.get("backup") != BACKUP_MARK:
        return False
    return True


def visible(entry):
    if isinstance(entry, dict) and entry.get("v") == PROMPT_VER and (entry.get("summary") or "").strip():
        return entry["summary"].strip()
    return ""


def _remember(cache, stats, rows, lead, shown, reason, seconds, done=True):
    shown = (shown or "").strip() or fallback_summary(lead.get("title") or "", lead.get("text") or "")
    entry = dict(v=PROMPT_VER, summary=shown, reason=reason, done=done, at=int(time.time()))
    if reason in ("fallback", "title"):
        entry["backup"] = BACKUP_MARK
    cache[lead["id"]] = entry
    stats["new"] += 1
    if reason == "fallback":
        stats["fallback"] = stats.get("fallback", 0) + 1
        print("summary %s fallback %.2fs %s" % (lead["id"], seconds, shown), flush=True)
    elif reason == "tender":
        stats["kept"] += 1
        print("summary %s tender %.2fs %s" % (lead["id"], seconds, shown), flush=True)
    elif reason == "title":
        stats["title"] = stats.get("title", 0) + 1
        print("summary %s title %.2fs %s" % (lead["id"], seconds, shown), flush=True)
    else:
        stats["kept"] += 1
        print("summary %s kept %.2fs %s" % (lead["id"], seconds, shown), flush=True)
    rows.append(dict(id=lead["id"], title=lead.get("title") or "", post=(lead.get("text") or "")[:500],
                     summary=shown, dropped="" if reason in ("", "model", "tender") else reason, seconds=seconds,
                     via=reason or "model"))


def fill(leads, cache, infer, max_new=MAX_NEW, wall=WALL_BUDGET):
    """Summarise leads that are not cached yet. Never raises.

    infer(lead) returns the raw model text, or raises on a timeout or error.
    Pass infer=None to settle tenders and role posts without calling a model.
    A raised error is not cached, so the next run can try that lead again.
    A dropped sentence is cached, so a bad line is not retried every run.
    """
    stats = dict(new=0, kept=0, dropped=0, failed=0, cached=0, pending=0)
    rows = []
    model_queue = []
    for lead in leads:
        if cached(cache.get(lead["id"])):
            stats["cached"] += 1
            continue
        settled = settle(lead)
        if settled is None:
            model_queue.append(lead)
            continue
        _remember(cache, stats, rows, lead, settled[0], settled[1], 0.0)
    todo = model_queue[:max_new]
    rest = model_queue[max_new:]
    stats["pending"] = len(rest)
    for lead in rest:
        line, via = choose_fallback(lead.get("title") or "", lead.get("text") or "")
        _remember(cache, stats, rows, lead, line, via, 0.0, done=False)
    if infer is None:
        for lead in todo:
            line, via = choose_fallback(lead.get("title") or "", lead.get("text") or "")
            _remember(cache, stats, rows, lead, line, via, 0.0, done=False)
        return cache, stats, rows
    started = time.monotonic()
    for lead in todo:
        if wall is not None and time.monotonic() - started > wall:
            print("Summaries stopped: time budget reached", flush=True)
            line, via = choose_fallback(lead.get("title") or "", lead.get("text") or "")
            _remember(cache, stats, rows, lead, line, via, 0.0, done=False)
            continue
        t0 = time.perf_counter()
        try:
            raw = infer(lead)
        except Exception as err:
            stats["failed"] += 1
            print("summary %s failed: %s" % (lead["id"], err), flush=True)
            _remember(cache, stats, rows, lead, fallback_summary(lead.get("title") or "", lead.get("text") or ""),
                      "fallback", 0.0, done=False)
            continue
        seconds = round(time.perf_counter() - t0, 2)
        shown, reason = accept(raw, lead.get("title") or "", lead.get("text") or "")
        if not shown:
            lead["strict"] = True
            try:
                raw = infer(lead)
                seconds = round(time.perf_counter() - t0, 2)
                shown, reason = accept(raw, lead.get("title") or "", lead.get("text") or "")
            except Exception as err:
                print("summary %s retry failed: %s" % (lead["id"], err), flush=True)
                shown = ""
        if shown:
            _remember(cache, stats, rows, lead, shown, "model", seconds)
        else:
            line, via = choose_fallback(lead.get("title") or "", lead.get("text") or "")
            _remember(cache, stats, rows, lead, line, via, seconds)
    return cache, stats, rows


def embed(data):
    """JSON for a script element. Same escaping as publish.publish."""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for ch in "<>&":
        payload = payload.replace(ch, "\\u%04x" % ord(ch))
    return payload


def revalidate_cached(cache, feed, texts=None):
    """Fix stored model lines in place. Prices are cut. A dropped tool becomes the title."""
    texts = texts or {}
    for item in feed.get("items") or []:
        entry = cache.get(item.get("id"))
        if not isinstance(entry, dict) or entry.get("reason") != "model":
            continue
        title = item.get("title") or ""
        body = (texts.get(item.get("id")) or item.get("excerpt") or "")
        text = strip_prices(entry.get("summary") or "")
        if (not text or not re.search(r"[A-Za-z]", text) or tool_problem(text, title, body)
                or _plain(text) == _plain(title) or overlaps_title(text, title)):
            line, via = choose_fallback(title, body)
            entry["summary"] = line
            entry["reason"] = via
            entry["backup"] = BACKUP_MARK
            entry["done"] = True
            continue
        entry["summary"] = text


def apply_cache(feed, cache):
    """Set or clear item['summary'] from the cache. Returns how many are shown."""
    shown = 0
    for item in feed.get("items") or []:
        entry = cache.get(item.get("id"))
        summary = visible(entry)
        if summary:
            item["summary"] = summary
            shown += 1
        elif "summary" in item:
            del item["summary"]
    return shown


def patch_page(html, feed):
    marker = "const data="
    start_at = html.find(marker)
    if start_at < 0:
        raise ValueError("page has no feed payload")
    start = start_at + len(marker)
    _data, end = json.JSONDecoder().raw_decode(html, start)
    if html[end:end + 1] != ";":
        raise ValueError("feed payload was not a statement")
    return html[:start] + embed(feed) + html[end:]


def source_text(item, texts):
    body = (texts.get(item["id"]) or item.get("excerpt") or "").strip()
    if len(body) > SOURCE_CHARS:
        cut = body[:SOURCE_CHARS]
        body = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return body


def stored_posts(db_path):
    found = {}
    db_path = Path(db_path)
    if not db_path.is_file():
        return found
    try:
        uri = "file:%s?mode=ro" % db_path.resolve().as_posix()
        con = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            for row in con.execute("SELECT id, data FROM posts"):
                try:
                    post = json.loads(row[1])
                    found[row[0]] = dict(text=post.get("text") or "", kind=post.get("kind") or "")
                except Exception:
                    continue
        finally:
            con.close()
    except Exception as err:
        print("Summaries: could not read stored posts (%s); using excerpts" % err, flush=True)
    return found


def server_ready(binary, model):
    if not model or not os.path.isfile(model):
        return False
    return os.path.isfile(binary) or shutil_which(binary)


def shutil_which(binary):
    from shutil import which
    return which(binary)


def stop_server(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=8)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass


def make_infer(port):
    def infer(lead):
        user = "Title: %s\n\nPost:\n%s" % (lead.get("title") or "", lead.get("text") or "")
        messages = [{"role": "system", "content": STRICT if lead.get("strict") else SYSTEM}]
        if not lead.get("strict"):
            for sample, answer in EXAMPLES:
                messages.append({"role": "user", "content": sample})
                messages.append({"role": "assistant", "content": answer})
        messages.append({"role": "user", "content": user})
        body = {
            "messages": messages,
            "temperature": 0,
            "top_k": 1,
            "max_tokens": 48,
            "seed": 1,
            "cache_prompt": True,
        }
        req = urllib.request.Request(
            "http://127.0.0.1:%d/v1/chat/completions" % port,
            json.dumps(body).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=PER_LEAD_TIMEOUT) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        return out["choices"][0]["message"].get("content") or ""
    return infer


def _skipped(cache, server_seconds=None):
    stats = dict(new=0, kept=0, dropped=0, failed=0,
                 cached=sum(1 for entry in cache.values() if cached(entry)),
                 pending=0, skipped=True)
    if server_seconds is not None:
        stats["server_seconds"] = server_seconds
    return cache, stats, []


def summarise_with_model(leads, cache, binary, model, port, max_new):
    """Start llama.cpp, fill the cache, and always stop the server.

    Tenders and role posts are settled without the model. The server starts
    only when a lead still needs a sentence.
    """
    needs = [lead for lead in leads if not cached(cache.get(lead["id"])) and settle(lead) is None][:max_new]
    if not needs:
        print("Summaries: no model calls", flush=True)
        return fill(leads, cache, None, max_new=max_new)
    if not server_ready(binary, model):
        print("Summaries skipped: llama.cpp binary or model file is missing", flush=True)
        return fill(leads, cache, None, max_new=max_new)
    threads = os.environ.get("LLAMA_THREADS", "4")
    log_path = os.environ.get("LLAMA_LOG", os.devnull)
    cmd = [binary, "-m", model, "--host", "127.0.0.1", "--port", str(port),
           "-t", threads, "-c", "2048", "-np", "1", "--no-webui", "-lv", "1"]
    proc = None
    try:
        log = open(log_path, "ab") if log_path != os.devnull else subprocess.DEVNULL
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=log)
        finally:
            if log is not subprocess.DEVNULL:
                log.close()
        t0 = time.perf_counter()
        up = False
        while time.perf_counter() - t0 < SERVER_START_TIMEOUT and proc.poll() is None:
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2).read()
            except Exception:
                time.sleep(0.4)
                continue
            # Ignore a health response if this process has already exited (the port
            # belonged to something else).
            if proc.poll() is None:
                up = True
                break
        started = round(time.perf_counter() - t0, 2)
        if not up:
            print("Summaries skipped: llama.cpp did not become ready (%.2fs)" % started, flush=True)
            cache, stats, rows = fill(leads, cache, None, max_new=max_new)
            stats["server_seconds"] = started
            return cache, stats, rows
        print("Summaries: model ready in %.2fs" % started, flush=True)
        cache, stats, rows = fill(leads, cache, make_infer(port), max_new=max_new)
        stats["server_seconds"] = started
        return cache, stats, rows
    except Exception as err:
        print("Summaries skipped: %s" % err, flush=True)
        return _skipped(cache)
    finally:
        stop_server(proc)


def write_outputs(out_dir, cache, feed):
    out_dir = Path(out_dir)
    shown = apply_cache(feed, cache)
    feed_path = out_dir / "feed.json"
    page_path = out_dir / "index.html"
    atomic_write(feed_path, json.dumps(feed, ensure_ascii=False, indent=1))
    if page_path.is_file():
        atomic_write(page_path, patch_page(page_path.read_text(encoding="utf8"), feed))
    return shown


def summaries_enabled(path):
    """site.summaries in settings.json. Missing file or key leaves summaries on."""
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf8"))
    except Exception:
        return True
    return (cfg.get("site") or {}).get("summaries", True) is not False


def run(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--out", type=Path, default=ROOT / "public")
    parser.add_argument("--config", type=Path, default=ROOT / "settings.json")
    parser.add_argument("--max", type=int, default=MAX_NEW, help="new leads this run, never above MAX_NEW")
    parser.add_argument("--server", default=os.environ.get("LLAMA_SERVER", "llama-server"))
    parser.add_argument("--model", default=os.environ.get("LLM_MODEL", str(ROOT / "llm" / "model.gguf")))
    parser.add_argument("--port", type=int, default=int(os.environ.get("LLAMA_PORT", PORT)))
    args = parser.parse_args(argv)
    if not summaries_enabled(args.config):
        print("Summaries off (site.summaries is false).", flush=True)
        return 0
    max_new = MAX_NEW if args.max < 1 else min(args.max, MAX_NEW)
    cache_path = Path(os.environ.get("SUMMARY_CACHE") or (args.data / "summary_cache.json"))
    cache = load_cache(cache_path)
    feed_path = args.out / "feed.json"
    wall = time.perf_counter()
    try:
        if not feed_path.is_file():
            print("Summaries skipped: no feed.json", flush=True)
            return 0
        feed = json.loads(feed_path.read_text(encoding="utf8"))
        stored = stored_posts(args.data / "radar.sqlite")
        texts = {key: row["text"] for key, row in stored.items()}
        leads = []
        for item in feed.get("items") or []:
            if not item.get("id"):
                continue
            saved = stored.get(item["id"]) or {}
            leads.append(dict(id=item["id"], title=item.get("title") or "", text=source_text(item, texts),
                              kind=saved.get("kind") or "", source=item.get("source") or "",
                              buyer=item.get("buyer") or "", countries=item.get("countries") or [],
                              deadline=item.get("deadline") or "", amounts=item.get("amounts") or []))
        cache, stats, rows = summarise_with_model(leads, cache, args.server, args.model, args.port, max_new)
        revalidate_cached(cache, feed, texts)
        try:
            save_cache(cache_path, cache)
        except Exception as err:
            print("Could not save the summary cache: %s" % err, flush=True)
        try:
            shown = write_outputs(args.out, cache, feed)
        except Exception as err:
            print("Could not attach summaries: %s" % err, flush=True)
            shown = 0
        elapsed = round(time.perf_counter() - wall, 2)
        stats["shown"] = shown
        stats["elapsed"] = elapsed
        print("summaries kept=%s dropped=%s failed=%s cached=%s new=%s shown=%s in %.2fs"
              % (stats.get("kept", 0), stats.get("dropped", 0), stats.get("failed", 0),
                 stats.get("cached", 0), stats.get("new", 0), shown, elapsed), flush=True)
        try:
            report = args.data / "summary_report.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps(dict(model="Qwen2.5-1.5B-Instruct-Q4_K_M", licence="Apache-2.0",
                                               prompt=PROMPT_VER, stats=stats, leads=rows),
                                         ensure_ascii=False, indent=1), encoding="utf8")
        except Exception as err:
            print("Could not write the summary report: %s" % err, flush=True)
    except Exception as err:
        print("Summaries skipped: %s" % err, flush=True)
    return 0


def fail_open_check():
    """A missing model still exits 0 and leaves every lead with a fallback line."""
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="radar-summary-"))
    data, out = tmp / "data", tmp / "public"
    data.mkdir()
    out.mkdir()
    feed = {"meta": {"title": "Radar"}, "items": [
        {"id": "a", "title": "Need a website", "excerpt": "Please build a website for the shop."}]}
    (out / "feed.json").write_text(json.dumps(feed), encoding="utf8")
    (out / "index.html").write_text("<script>\nconst data=%s;\n</script>\n" % embed(feed), encoding="utf8")
    code = run(["--data", str(data), "--out", str(out), "--server", "/no/such/llama-server",
                "--model", "/no/such/model.gguf"])
    page = (out / "index.html").read_text(encoding="utf8")
    got = json.loads((out / "feed.json").read_text(encoding="utf8"))
    summary = (got["items"][0].get("summary") or "").strip()
    if code != 0 or not summary or page.count("</script>") != 1 or "<script>alert" in page:
        print("fail-open check failed", flush=True)
        return 1
    print("fail-open check: missing model exited 0 with a fallback summary", flush=True)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--fail-open-check" in argv:
        try:
            return fail_open_check()
        except Exception as err:
            print("fail-open check error: %s" % err, file=sys.stderr)
            return 1
    try:
        return run(argv)
    except Exception as err:
        print("Summaries skipped: %s" % err, file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
