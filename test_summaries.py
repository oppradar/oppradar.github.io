"""Post-check, cache and fail-open behaviour for one-line lead summaries."""
import json
import tempfile
import unittest
from pathlib import Path

import summaries


POST = "Please build a website for the shop."
TITLE = "Need a website"


def lead(ident="a", title=TITLE, text=POST):
    return dict(id=ident, title=title, text=text)


class PostCheck(unittest.TestCase):
    def test_empty(self):
        for raw in ("", "   ", "---", "123", None):
            text, reason = summaries.accept(raw, TITLE, POST)
            self.assertEqual(text, "", raw)
            self.assertEqual(reason, "empty")

    def test_keeps_a_plain_sentence(self):
        text, reason = summaries.accept("They want a website for the shop.", TITLE, POST)
        self.assertEqual(reason, "")
        self.assertEqual(text, "They want a website for the shop.")

    def test_strips_a_label_and_uses_the_first_line(self):
        raw = "Summary: They want a website for the shop.\nThe budget is $99999."
        text, reason = summaries.accept(raw, TITLE, POST)
        self.assertEqual(reason, "")
        self.assertEqual(text, "They want a website for the shop.")

    def test_too_long(self):
        text, reason = summaries.accept(" ".join(["word"] * 30), TITLE, POST)
        self.assertEqual(text, "")
        self.assertEqual(reason, "too long")
        long_chars = "They want " + ("a" * 200)
        self.assertEqual(summaries.accept(long_chars, TITLE, POST)[1], "too long")

    def test_repeats_the_title(self):
        for raw in (TITLE, TITLE.upper() + "!", "  need   a website. "):
            text, reason = summaries.accept(raw, TITLE, POST)
            self.assertEqual(text, "", raw)
            self.assertEqual(reason, "repeats the title")

    def test_drops_a_number_that_is_not_in_the_post(self):
        text, reason = summaries.accept("They want 12 pages built for the shop.", TITLE, POST)
        self.assertEqual(text, "")
        self.assertIn("number", reason)
        self.assertIn("12", reason)

    def test_keeps_numbers_and_money_that_are_in_the_post(self):
        title = "Phase 1 audit"
        source = "Deploy Phase 1 on Ubuntu 24.04. Budget $200 to $300."
        line = "They want phase 1 deployed on Ubuntu 24.04 for $200 to $300."
        text, reason = summaries.accept(line, title, source)
        self.assertEqual(reason, "")
        self.assertEqual(text, line)

    def test_comma_grouped_money_matches(self):
        source = "The contract value is $100000."
        text, reason = summaries.accept("The contract value is $100,000.", "CRM platform", source)
        self.assertEqual(reason, "")
        self.assertTrue(text)

    def test_drops_an_invented_currency_amount(self):
        text, reason = summaries.accept("They want a portfolio site for $500.", "Portfolio",
                                        "Need a portfolio website to show my work.")
        self.assertEqual(text, "")
        self.assertIn("number", reason)

    def test_drops_a_currency_symbol_the_post_does_not_use(self):
        text, reason = summaries.accept("They want a £400 website.", "Website", "Budget $400 for the website build.")
        self.assertEqual(text, "")
        self.assertIn("currency", reason)
        # The digit is in the post, but not as a price.
        text, reason = summaries.accept("They want a $5 website.", "Website", "I need 5 pages on the website.")
        self.assertEqual(text, "")
        self.assertIn("currency", reason)

    def test_a_number_in_the_title_counts(self):
        text, reason = summaries.accept("They want phase 1 of the audit.", "Phase 1 audit", "Build the audit.")
        self.assertEqual(reason, "")
        self.assertTrue(text)

    def test_emoji_and_questions_are_dropped(self):
        self.assertEqual(summaries.accept("They want a website built. ✨", TITLE, POST)[1], "emoji")
        self.assertEqual(summaries.accept("Can you build the website?", TITLE, POST)[1], "asks a question")

    def test_drops_a_word_the_post_does_not_say(self):
        hiring = "Hiring Now! Investment Banking Analyst 100 USD/hr. Remote contract with Turing."
        text, reason = summaries.accept("They want an Investment Banking Analyst position.", "Investment Banking Analyst", hiring)
        self.assertEqual(text, "")
        self.assertIn("position", reason)
        notice = "Tender from Financial Services Compensation Scheme in United Kingdom."
        text, reason = summaries.accept("They need to submit a tender for a Legal LLM AI solution.",
                                        "FSCS586 Legal LLM AI Solution", notice)
        self.assertEqual(text, "")
        self.assertIn("submit", reason)
        post = ("give some young folks some paid opportunities. "
                "Anyone got a web developer they'd recommend? Need to make a site for")
        text, reason = summaries.accept(
            "They need a web developer recommendation for a site for young people to get paid work.",
            "Anyone got a web developer they'd recommend?", post)
        self.assertEqual(text, "")
        self.assertTrue("people" in reason or "work" in reason or "recommendation" in reason)

    def test_stemming_keeps_plurals_and_endings(self):
        text, reason = summaries.accept("They want web designers.", "Web designer", "Need a web designer.")
        self.assertEqual(reason, "")
        self.assertEqual(text, "They want web designers.")
        text, reason = summaries.accept("They want a website designed and developing.", "Website",
                                        "Please design and develop a website.")
        self.assertEqual(reason, "")

    def test_copied_example_is_dropped(self):
        text, reason = summaries.accept("They want customers to book a table.", TITLE, POST)
        self.assertEqual(text, "")
        self.assertEqual(reason, "not from the post")
        # The same words are fine when the post actually says them.
        source = "Customers should book a table online."
        text, reason = summaries.accept("They want customers to book a table.", "Booking", source)
        self.assertEqual(reason, "")


class TendersAndRoles(unittest.TestCase):
    def test_tender_title_is_a_template_and_skips_the_model(self):
        calls = []

        def infer(item):
            calls.append(item["id"])
            return "They need to submit a tender."

        item = dict(id="t", title="CA18812 - Customer Relationship Management Platform (CRM)",
                    text="Appoint a supplier to design a CRM.", source="Contracts Finder", kind="tenders")
        cache, stats, rows = summaries.fill([item], {}, infer)
        self.assertEqual(calls, [])
        self.assertEqual(rows[0]["summary"], "They want Customer Relationship Management Platform (CRM).")
        self.assertLessEqual(len(rows[0]["summary"].split()), 24)
        self.assertNotIn("CA18812", rows[0]["summary"])
        self.assertEqual(stats["kept"], 1)
        code = summaries.tender_line("FSCS586 Legal LLM AI Solution")
        self.assertEqual(code, "They want Legal LLM AI Solution.")
        contract = summaries.tender_line(
            "Contract for the Design, Development, Migration, Hosting and Support for Visit County Durham")
        self.assertTrue(contract.startswith("They want Design, Development"))
        self.assertLessEqual(len(contract.split()), 24)
        long = summaries.tender_line(" ".join(["website"] * 40))
        self.assertLessEqual(len(long.split()), 24)
        self.assertTrue(long.endswith("."))

    def test_role_posts_are_skipped_and_one_offs_are_not(self):
        calls = []

        def infer(item):
            calls.append(item["id"])
            return "They want a website for the shop."

        role = dict(id="r", title="Automation Specialist",
                    text="We are looking for an experienced specialist to join our team.",
                    kind="freelancer", source="Freelancer.com")
        cache, stats, _rows = summaries.fill([role], {}, infer)
        self.assertEqual(calls, [])
        self.assertEqual(cache["r"]["summary"], "")
        self.assertEqual(cache["r"]["reason"], "role")
        self.assertEqual(stats["dropped"], 1)
        one = dict(id="o", title="Automation Specialist",
                   text="One-off fixed-price website for the shop. We are looking for an experienced specialist.",
                   kind="freelancer", source="Freelancer.com")
        summaries.fill([one], {}, infer)
        self.assertEqual(calls, ["o"])
        tender = dict(id="ted", title="Lowestoft Town Hall Website Design and Development",
                      text="Tender from the council.", kind="ted", source="TED")
        self.assertFalse(summaries.role_blocked("ted", tender["title"], tender["text"]))


class Cache(unittest.TestCase):
    def test_round_trip_and_a_bad_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary_cache.json"
            summaries.save_cache(path, {"a": {"v": summaries.PROMPT_VER, "summary": "They want a website.", "reason": ""}})
            self.assertEqual(summaries.load_cache(path)["a"]["summary"], "They want a website.")
            path.write_text("{", encoding="utf8")
            self.assertEqual(summaries.load_cache(path), {})
            self.assertEqual(summaries.load_cache(path.with_name("missing.json")), {})

    def test_a_lead_is_summarised_once(self):
        calls = []

        def infer(item):
            calls.append(item["id"])
            return "They want a website for the shop."

        cache, stats, rows = summaries.fill([lead()], {}, infer)
        self.assertEqual(calls, ["a"])
        self.assertEqual(stats["kept"], 1)
        self.assertEqual(rows[0]["summary"], "They want a website for the shop.")
        cache, stats, rows = summaries.fill([lead()], cache, infer)
        self.assertEqual(calls, ["a"])
        self.assertEqual(stats["cached"], 1)
        self.assertEqual(stats["new"], 0)
        self.assertEqual(rows, [])

    def test_a_drop_is_cached_and_a_failure_is_not(self):
        def copy_title(item):
            return item["title"]

        cache, stats, _rows = summaries.fill([lead()], {}, copy_title)
        self.assertEqual(stats["dropped"], 1)
        self.assertEqual(cache["a"]["summary"], "")
        self.assertEqual(cache["a"]["reason"], "repeats the title")
        again = []

        def infer(item):
            again.append(item["id"])
            return "They want a website for the shop."

        summaries.fill([lead()], cache, infer)
        self.assertEqual(again, [])

        def boom(item):
            raise TimeoutError("slow")

        cache, stats, rows = summaries.fill([lead("b")], {}, boom)
        self.assertEqual(stats["failed"], 1)
        self.assertNotIn("b", cache)
        self.assertEqual(rows, [])

    def test_cap_and_time_budget(self):
        calls = []

        def infer(item):
            calls.append(item["id"])
            return "They want a website for the shop."

        leads = [lead(str(i)) for i in range(5)]
        summaries.fill(leads, {}, infer, max_new=2)
        self.assertEqual(calls, ["0", "1"])
        calls.clear()
        summaries.fill(leads, {}, infer, wall=-1)
        self.assertEqual(calls, [])

    def test_one_failure_does_not_stop_the_next_lead(self):
        def infer(item):
            if item["id"] == "a":
                raise RuntimeError("down")
            return "They want a website for the shop."

        cache, stats, rows = summaries.fill([lead("a"), lead("b")], {}, infer)
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(stats["kept"], 1)
        self.assertEqual(list(cache), ["b"])
        self.assertEqual(rows[0]["id"], "b")


class FailOpen(unittest.TestCase):
    def page(self, directory, items):
        out = Path(directory) / "public"
        data = Path(directory) / "data"
        out.mkdir()
        data.mkdir()
        feed = {"meta": {"title": "Radar"}, "items": items}
        (out / "feed.json").write_text(json.dumps(feed), encoding="utf8")
        html = "<script>\nconst data=%s;\n</script>\n" % summaries.embed(feed)
        (out / "index.html").write_text(html, encoding="utf8")
        return data, out, feed

    def test_missing_model_exits_zero_and_leaves_the_page(self):
        self.assertEqual(summaries.fail_open_check(), 0)
        with tempfile.TemporaryDirectory() as tmp:
            data, out, _feed = self.page(tmp, [{"id": "a", "title": TITLE, "excerpt": POST}])
            before = (out / "index.html").read_text(encoding="utf8")
            code = summaries.run(["--data", str(data), "--out", str(out),
                                  "--server", "/no/such/llama-server", "--model", "/no/such/model.gguf"])
            self.assertEqual(code, 0)
            got = json.loads((out / "feed.json").read_text(encoding="utf8"))
            self.assertNotIn("summary", got["items"][0])
            self.assertEqual((out / "index.html").read_text(encoding="utf8").count("</script>"), 1)
            self.assertNotIn("<script>alert", (out / "index.html").read_text(encoding="utf8"))
            self.assertIn("const data=", before)

    def test_a_full_cache_does_not_start_the_model(self):
        cache = {"a": {"v": summaries.PROMPT_VER, "summary": "They want a website for the shop.", "reason": ""}}
        _cache, stats, rows = summaries.summarise_with_model([lead()], cache, "/no/such/llama-server", "/no/such/model.gguf", 8099, 40)
        self.assertEqual((stats["cached"], stats["new"], rows), (1, 0, []))

    def test_a_cached_summary_is_still_applied_when_the_model_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, out, _feed = self.page(tmp, [{"id": "a", "title": TITLE, "excerpt": POST}])
            summaries.save_cache(data / "summary_cache.json", {
                "a": {"v": summaries.PROMPT_VER, "summary": "They want a website for the shop.", "reason": ""}})
            code = summaries.run(["--data", str(data), "--out", str(out),
                                  "--server", "/bin/false", "--model", "/bin/false"])
            # /bin/false is not a model file, so inference never starts.
            self.assertEqual(code, 0)
            got = json.loads((out / "feed.json").read_text(encoding="utf8"))
            self.assertEqual(got["items"][0]["summary"], "They want a website for the shop.")
            page = (out / "index.html").read_text(encoding="utf8")
            self.assertIn("They want a website for the shop.", page)
            self.assertEqual(page.count("</script>"), 1)

    def test_summary_text_cannot_close_the_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            _data, out, feed = self.page(tmp, [{"id": "a", "title": TITLE, "excerpt": POST}])
            cache = {"a": {"v": summaries.PROMPT_VER,
                           "summary": "They want a site </script><script>alert(1) & more", "reason": ""}}
            summaries.write_outputs(out, cache, feed)
            page = (out / "index.html").read_text(encoding="utf8")
            self.assertEqual(page.count("</script>"), 1)
            self.assertNotIn("<script>alert", page)
            self.assertIn("\\u003c", page)
            self.assertIn("\\u0026", page)
            loaded = json.loads((out / "feed.json").read_text(encoding="utf8"))
            self.assertIn("</script>", loaded["items"][0]["summary"])

    def test_main_swallows_a_broken_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "public"
            out.mkdir()
            (out / "feed.json").write_text("{", encoding="utf8")
            self.assertEqual(summaries.main(["--data", str(Path(tmp) / "data"), "--out", str(out),
                                             "--server", "/no/such/llama-server", "--model", "/no/such/model.gguf"]), 0)


if __name__ == "__main__":
    unittest.main()
