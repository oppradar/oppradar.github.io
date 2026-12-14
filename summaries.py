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
PROMPT_VER = "s2"
MAX_NEW = 40                  # new leads inferred per run
PER_LEAD_TIMEOUT = 25         # seconds for one completion
WALL_BUDGET = 200             # seconds of inference, then stop and keep the site
SERVER_START_TIMEOUT = 60
SOURCE_CHARS = 1600
MAX_WORDS = 24                # drop anything clearly over "about 20 words"
MAX_CHARS = 180
PORT = 8099

SYSTEM = (
    "Summarise a client's project post for a list of leads. "
    "Write one sentence of no more than 20 words saying what they want done. "
    "Do not answer the client, offer help, or ask a question. "
    "Say they or the client, never I, we or you. "
    "Use only facts written in the post. Do not add money, dates, names or places. "
    "Do not copy the title unchanged. Plain words. No emoji. "
    "Output the sentence only."
)
EXAMPLE_USER = (
    "Title: Cafe booking site\n\nPost:\n"
    "I need a simple website so customers can book a table at my cafe."
)
EXAMPLE_SUMMARY = "They want a simple website where customers can book a table."
# If the model copies the example onto an unrelated post, drop the sentence.
EXAMPLE_MARKS = ("book a table",)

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


def clean_summary(raw):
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


def _plain(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).split())


# Words that may appear in a summary even when the post does not say them.
# Everything else has to be in the title or the body, after light stemming.
FRAME = {
    "a", "an", "the", "they", "them", "their", "to", "for", "of", "and", "or",
    "with", "on", "in", "into", "from", "at", "by", "as", "is", "are", "be",
    "want", "wants", "need", "needs", "needed", "help", "helps", "someone",
    "somebody", "this", "that", "it", "its", "who",
}
TENDER_SOURCES = {"contracts finder", "find a tender", "ted", "freetender"}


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


def ungrounded(summary, source):
    """First content word in the summary whose stem is not in the post, or ''."""
    known = {stem(word) for word in content_words(source)}
    for word in content_words(summary):
        if word.isdigit() or word in FRAME or stem(word) in FRAME:
            continue
        if stem(word) not in known:
            return word
    return ""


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


def tender_line(title):
    """'They want <title>.' with reference codes and tender boilerplate removed."""
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]", " ", title or "")
    text = re.sub(r"\b[A-Z]{1,10}\d{2,}\b", " ", text)
    text = re.sub(r"\b\d{2,}[A-Z]{1,10}\b", " ", text)
    text = re.sub(r"^[A-Z]{2,5}\s*[-–—]\s*", "", text.strip())
    text = re.sub(
        r"(?i)\b(?:requests? for tenders?|invitations? to tender|tenders?|contracts?) for(?: the provision of)?(?: the)?\b",
        " ",
        text,
    )
    text = re.sub(r"\s+", " ", text).strip(" \t-–—:|/")
    words = text.split()[:22]  # "They want" makes 24
    thing = " ".join(words).strip(" .,;:-")
    if not thing:
        return ""
    return "They want %s." % thing


def settle(lead):
    """A summary that does not need the model, or None when the model should write it."""
    title = lead.get("title") or ""
    text = lead.get("text") or ""
    if role_blocked(lead.get("kind") or "", title, text):
        return "", "role"
    if is_tender(lead):
        return accept(tender_line(title), title, text)
    return None


def accept(summary, title, source):
    """Return (sentence, '') to show, or ('', reason) to show nothing."""
    line = clean_summary(summary)
    if not line or not re.search(r"[A-Za-z]", line):
        return "", "empty"
    if has_emoji(line):
        return "", "emoji"
    if "?" in line:
        return "", "asks a question"
    if len(line.split()) > MAX_WORDS or len(line) > MAX_CHARS:
        return "", "too long"
    if _plain(line) == _plain(title):
        return "", "repeats the title"
    folded = line.casefold()
    src_fold = ((title or "") + "\n" + (source or "")).casefold()
    for mark in EXAMPLE_MARKS:
        if mark in folded and mark not in src_fold:
            return "", "not from the post"
    blob = (title or "") + "\n" + (source or "")
    for match in NUM.finditer(line):
        token = canon(match.group())
        if not number_present(token, blob):
            return "", "number %s not in the post" % match.group()
    source_money = currency_amounts(blob)
    for amount in currency_amounts(line):
        if amount not in source_money:
            return "", "currency amount not in the post"
    missing = ungrounded(line, blob)
    if missing:
        return "", "word %s not in the post" % missing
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
    return isinstance(entry, dict) and entry.get("v") == PROMPT_VER and "summary" in entry


def _remember(cache, stats, rows, lead, shown, reason, seconds):
    cache[lead["id"]] = dict(v=PROMPT_VER, summary=shown, reason=reason, at=int(time.time()))
    stats["new"] += 1
    if shown:
        stats["kept"] += 1
        print("summary %s kept %.2fs %s" % (lead["id"], seconds, shown), flush=True)
    else:
        stats["dropped"] += 1
        print("summary %s dropped %.2fs %s" % (lead["id"], seconds, reason), flush=True)
    rows.append(dict(id=lead["id"], title=lead.get("title") or "", post=(lead.get("text") or "")[:500],
                     summary=shown, dropped=reason, seconds=seconds))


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
    stats["pending"] = max(0, len(model_queue) - len(todo))
    if infer is None:
        return cache, stats, rows
    started = time.monotonic()
    for lead in todo:
        if wall is not None and time.monotonic() - started > wall:
            print("Summaries stopped: time budget reached", flush=True)
            break
        t0 = time.perf_counter()
        try:
            raw = infer(lead)
        except Exception as err:
            stats["failed"] += 1
            print("summary %s failed: %s" % (lead["id"], err), flush=True)
            continue
        seconds = round(time.perf_counter() - t0, 2)
        shown, reason = accept(raw, lead.get("title") or "", lead.get("text") or "")
        _remember(cache, stats, rows, lead, shown, reason, seconds)
    return cache, stats, rows


def embed(data):
    """JSON for a script element. Same escaping as publish.publish."""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for ch in "<>&":
        payload = payload.replace(ch, "\\u%04x" % ord(ch))
    return payload


def apply_cache(feed, cache):
    """Set or clear item['summary'] from the cache. Returns how many are shown."""
    shown = 0
    for item in feed.get("items") or []:
        entry = cache.get(item.get("id"))
        summary = entry.get("summary") if cached(entry) else ""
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
        body = {
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": EXAMPLE_USER},
                {"role": "assistant", "content": EXAMPLE_SUMMARY},
                {"role": "user", "content": user},
            ],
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


def run(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--out", type=Path, default=ROOT / "public")
    parser.add_argument("--max", type=int, default=MAX_NEW, help="new leads this run, never above MAX_NEW")
    parser.add_argument("--server", default=os.environ.get("LLAMA_SERVER", "llama-server"))
    parser.add_argument("--model", default=os.environ.get("LLM_MODEL", str(ROOT / "llm" / "model.gguf")))
    parser.add_argument("--port", type=int, default=int(os.environ.get("LLAMA_PORT", PORT)))
    args = parser.parse_args(argv)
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
                              kind=saved.get("kind") or "", source=item.get("source") or ""))
        cache, stats, rows = summarise_with_model(leads, cache, args.server, args.model, args.port, max_new)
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
    """A missing model must leave the page unchanged and exit 0."""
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
    if code != 0 or "summary" in got["items"][0] or page.count("</script>") != 1:
        print("fail-open check failed", flush=True)
        return 1
    print("fail-open check: missing model left the site unchanged and exited 0", flush=True)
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
