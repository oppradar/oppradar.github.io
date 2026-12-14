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
        self.assertEqual(text, "Website for the shop.")

    def test_strips_a_label_and_uses_the_first_line(self):
        raw = "Summary: They want a website for the shop.\nThe budget is $99999."
        text, reason = summaries.accept(raw, TITLE, POST)
        self.assertEqual(reason, "")
        self.assertEqual(text, "Website for the shop.")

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
        self.assertNotIn("$", text)
        self.assertIn("Phase 1", text)
        self.assertIn("24.04", text)

    def test_comma_grouped_money_matches(self):
        source = "The contract value is $100000."
        text, reason = summaries.accept("The contract value is $100,000.", "CRM platform", source)
        self.assertNotIn("$", text)
        self.assertNotIn("100", text)

    def test_drops_an_invented_currency_amount(self):
        text, reason = summaries.accept("They want a portfolio site for $500.", "Portfolio",
                                        "Need a portfolio website to show my work.")
        self.assertNotIn("$", text)
        self.assertNotIn("500", text)

    def test_drops_a_currency_symbol_the_post_does_not_use(self):
        text, reason = summaries.accept("They want a £400 website.", "Shop project", "Budget $400 for the website build.")
        self.assertNotIn("£", text)
        self.assertNotIn("400", text)
        self.assertIn("website", text.lower())
        # The digit is in the post, but not as a price. The price is removed.
        text, reason = summaries.accept("They want a $5 website.", "Shop project", "I need 5 pages on the website.")
        self.assertNotIn("$", text)
        self.assertNotIn("5", text)
        self.assertIn("website", text.lower())

    def test_a_number_in_the_title_counts(self):
        text, reason = summaries.accept("They want phase 1 of the clinic website audit.", "Phase 1 kickoff",
                                        "Build the audit for the clinic website.")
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
        text, reason = summaries.accept("They want web designers for the clinic website.", "Clinic project",
                                        "Need a web designer for the clinic website.")
        self.assertEqual(reason, "")
        self.assertEqual(text, "Web designers for the clinic website.")
        text, reason = summaries.accept("They want a website designed and developing.", "Website",
                                        "Please design and develop a website.")
        self.assertEqual(reason, "")

    def test_copied_example_is_dropped(self):
        text, reason = summaries.accept("They want customers to book a table.", TITLE, POST)
        self.assertEqual(text, "")
        self.assertIn("not in the post", reason)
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
        self.assertNotIn("Tender:", rows[0]["summary"])
        self.assertIn("CRM", rows[0]["summary"])
        self.assertNotIn("CA18812", rows[0]["summary"])
        agri = dict(title="Request for Tenders for a website",
                    text="An Rialálaí Agraibhia - Agri-Food Regulator requires a new website.",
                    countries=["Ireland"], amounts=["€100,000"], deadline="2026-01-09T00:00:00Z",
                    source="TED", kind="ted")
        self.assertEqual(summaries.tender_summary(agri)[0],
                         "Agri-Food Regulator, Ireland · €100,000 · closes 9 Jan")
        partial = dict(title="Town hall website", text="Tender from Lowestoft Town Council in United Kingdom.",
                       countries=["UK"], amounts=[], deadline="", source="FreeTender", kind="freetender")
        self.assertEqual(summaries.tender_summary(partial)[0], "Lowestoft Town Council, UK")
        bare = dict(title="Need help with a booking website for the clinic",
                    text="See the notice for eligibility and submission details.",
                    countries=[], amounts=[], deadline="", source="TED", kind="ted")
        line, via = summaries.tender_summary(bare)
        self.assertNotIn("Tender:", line)
        self.assertIn("booking website", line.lower())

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
        self.assertTrue(cache["r"]["summary"])
        self.assertIn(cache["r"]["reason"], ("fallback", "title"))
        self.assertNotIn("join our team", cache["r"]["summary"].lower())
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
        self.assertEqual(rows[0]["summary"], "Website for the shop.")
        cache, stats, rows = summaries.fill([lead()], cache, infer)
        self.assertEqual(calls, ["a"])
        self.assertEqual(stats["cached"], 1)
        self.assertEqual(stats["new"], 0)
        self.assertEqual(rows, [])

    def test_a_drop_is_cached_and_a_failure_is_not(self):
        def copy_title(item):
            return item["title"]

        cache, stats, rows = summaries.fill([lead()], {}, copy_title)
        self.assertEqual(rows[0]["dropped"], "fallback")
        self.assertIn("website", rows[0]["summary"].lower())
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
        self.assertFalse(cache["b"].get("done"))
        self.assertTrue(rows[0]["summary"])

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
        self.assertIn("a", cache)
        self.assertIn("b", cache)
        self.assertFalse(cache["a"].get("done"))
        self.assertTrue(any(row["id"] == "b" and row["summary"] for row in rows))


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
            self.assertTrue(got["items"][0].get("summary"))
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


class Fallback(unittest.TestCase):
    def test_cleans_and_cuts_the_first_sentence(self):
        body = ("Hi all 🎉 look at https://example.com/job #hiring. "
                "Tender from Somewhere in Canada. See the notice for eligibility and submission details. "
                "Please build a booking website for the clinic.")
        # The greeting is first, then boilerplate. What remains should not keep the URL or the notice line.
        text = summaries.fallback_summary("Clinic website", body)
        self.assertNotIn("http", text)
        self.assertNotIn("#", text)
        self.assertNotIn("See the notice", text)
        self.assertNotIn("Tender from", text)
        self.assertIn("booking website", text.lower())
        long = "Please build a website for the shop " + ("with extra pages and forms " * 20)
        cut = summaries.fallback_summary("Shop website", long)
        self.assertLessEqual(len(cut), 90)
        self.assertTrue(cut.endswith("…"))
        self.assertNotIn("  ", cut)
        short, _via = summaries.choose_fallback("Clinic website", "Please build a booking website for the clinic.")
        self.assertFalse(short.endswith("…"))
        self.assertLessEqual(len(short), 90)

    def test_backup_is_the_cleaned_title_not_a_body_sentence(self):
        body = "Please build a booking website for the clinic and ship it this month."
        text, via = summaries.choose_fallback(
            "Need help with finishing app and bringing it to market!!!", body)
        self.assertEqual(via, "title")
        self.assertEqual(text, "Finishing app and bringing it to market")
        self.assertNotIn("booking", text.lower())
        text, via = summaries.choose_fallback(
            "[Hiring] Airtable process automation and agent integration (e.g. Make-API)",
            "Hey Folks, I am looking for some freelance support on my small company called FallLine.")
        self.assertEqual(via, "title")
        self.assertEqual(text, "Airtable process automation and agent integration")
        self.assertNotIn("Make-API", text)
        # The title backup may repeat the title. The model path still rejects that.
        text, via = summaries.choose_fallback(
            "Airtable process automation and agent integration", body)
        self.assertEqual(via, "title")
        self.assertEqual(text, "Airtable process automation and agent integration")

    def test_a_vague_title_uses_the_body_sentence(self):
        body = "Please build a booking website for the clinic."
        for title in ("Website", "Need help", "Project", "Help needed", "Small job", "Shop site", "Urgent!!!"):
            text, via = summaries.choose_fallback(title, body)
            self.assertEqual(via, "fallback", title)
            self.assertIn("booking website", text.lower())

    def test_model_lines_stay_cached_and_old_body_backups_do_not(self):
        model = {"v": summaries.PROMPT_VER, "summary": "Airtable audit.", "reason": "model", "done": True}
        tender = {"v": summaries.PROMPT_VER, "summary": "Agri-Food Regulator, Ireland", "reason": "tender", "done": True}
        old = {"v": summaries.PROMPT_VER, "summary": "I am reposting this.", "reason": "fallback", "done": True}
        fresh = dict(old, backup=summaries.BACKUP_MARK)
        self.assertTrue(summaries.cached(model))
        self.assertTrue(summaries.cached(tender))
        self.assertFalse(summaries.cached(old))
        self.assertTrue(summaries.cached(fresh))

    def test_drops_a_near_copy_of_the_title(self):
        text, reason = summaries.accept(
            "WordPress specific", "Gravity form specific and WordPress specific",
            "Gravity form specific and WordPress specific work.")
        self.assertEqual(text, "")
        self.assertIn("title", reason)

    def test_keeps_an_inflection_and_rejects_a_new_entity(self):
        text, reason = summaries.accept(
            "Web designer for the choir.", "Choir site",
            "Looking for someone to revamp my Squarespace site. Do you do web design?")
        self.assertEqual(reason, "")
        self.assertIn("designer", text.lower())
        text, reason = summaries.accept(
            "Full website recreation.", "Site rebuild",
            "I need an existing website recreated in full.")
        self.assertEqual(reason, "")
        self.assertIn("recreation", text.lower())
        text, reason = summaries.accept("Rodeo health tracker.", "Rodeo app",
                                        "An app for horse registration and health documents.")
        self.assertEqual(text, "")
        self.assertIn("tracker", reason)
        text, reason = summaries.accept("Matt", "Young folks site",
                                        "Need to make a site for young folks.")
        self.assertEqual(text, "")
        self.assertIn("matt", reason)

    def test_drops_a_model_line_that_loses_the_named_tool(self):
        text, reason = summaries.accept(
            "Secure Ubuntu VPS deployment.", "Secure n8n VPS Deployment",
            "Deploy n8n on an Ubuntu VPS.")
        self.assertEqual(text, "")
        self.assertIn("tool", reason)
        text, reason = summaries.accept(
            "n8n on an Ubuntu VPS.", "Secure n8n VPS Deployment",
            "Deploy n8n on an Ubuntu VPS.")
        self.assertEqual(reason, "")
        self.assertIn("n8n", text.lower())

    def test_a_cached_model_line_is_cleaned_without_a_new_key(self):
        cache = {
            "n8n": {"v": summaries.PROMPT_VER, "reason": "model", "done": True,
                    "summary": "Secure Ubuntu VPS Deployment"},
            "price": {"v": summaries.PROMPT_VER, "reason": "model", "done": True,
                      "summary": "Book and T-Shirt storefront with website, $10–30 USD"},
            "tender": {"v": summaries.PROMPT_VER, "reason": "tender", "done": True,
                       "summary": "Agri-Food Regulator, Ireland · €100,000 · closes 15 Jan"},
        }
        feed = {"items": [
            {"id": "n8n", "title": "Secure n8n VPS Deployment", "excerpt": "Deploy n8n on Ubuntu."},
            {"id": "price", "title": "Book and T-Shirt Storefront",
             "excerpt": "Build a storefront. Budget $10-30 USD."},
            {"id": "tender", "title": "Website CMS", "excerpt": "Agri-Food Regulator requires a website.",
             "source": "TED"},
        ]}
        summaries.revalidate_cached(cache, feed)
        self.assertEqual(cache["n8n"]["reason"], "title")
        self.assertIn("n8n", cache["n8n"]["summary"].lower())
        self.assertNotIn("Ubuntu", cache["n8n"]["summary"])
        self.assertEqual(cache["price"]["reason"], "model")
        self.assertNotIn("$", cache["price"]["summary"])
        self.assertIn("storefront", cache["price"]["summary"].lower())
        self.assertIn("€100,000", cache["tender"]["summary"])
        self.assertEqual(summaries.PROMPT_VER, "v3")

    def test_turns_migrate_my_store_into_a_noun_phrase(self):
        source = "Please migrate my WooCommerce store to Shopify."
        self.assertEqual(summaries.naturalise("migrate my WooCommerce store to Shopify", source),
                         "WooCommerce store migration to Shopify")
        kept, reason = summaries.accept("Migrate my WooCommerce store to Shopify.", "Store move", source)
        self.assertEqual(reason, "")
        self.assertEqual(kept, "WooCommerce store migration to Shopify")

    def test_strips_they_want(self):
        text, reason = summaries.accept("They are looking for a website for the shop.", TITLE, POST)
        self.assertEqual(reason, "")
        self.assertFalse(text.lower().startswith("they"))
        self.assertIn("website", text.lower())

    def test_flag_off_skips_the_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "settings.json"
            cfg.write_text(json.dumps({"site": {"summaries": False}}), encoding="utf8")
            data, out, _feed = FailOpen.page(self, tmp, [{"id": "a", "title": TITLE, "excerpt": POST}])
            before = (out / "feed.json").read_text(encoding="utf8")
            code = summaries.run(["--data", str(data), "--out", str(out), "--config", str(cfg),
                                  "--server", "/no/such/llama-server", "--model", "/no/such/model.gguf"])
            self.assertEqual(code, 0)
            self.assertEqual((out / "feed.json").read_text(encoding="utf8"), before)

    def test_every_lead_gets_a_summary(self):
        def infer(item):
            return "They want a position on the moon for $99999."

        leads = [
            dict(id="t", title="CA18812 - Customer Relationship Management Platform (CRM)",
                 text="Appoint a supplier.", source="Contracts Finder", kind="tenders"),
            dict(id="b", title="Need a website", text="Hi all https://example.com #web Please build a website for the shop."),
            dict(id="c", title="Mystery project", text="ok", source="X", kind="forum"),
        ]
        _cache, _stats, rows = summaries.fill(leads, {}, infer)
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertTrue(row["summary"].strip(), row["id"])
            self.assertLessEqual(len(row["summary"]), 140)
            self.assertLessEqual(len(row["summary"].split()), 24)
        self.assertNotIn("Tender:", rows[0]["summary"])
        self.assertTrue(rows[0]["summary"].strip())


if __name__ == "__main__":
    unittest.main()
