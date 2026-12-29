import contextlib
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "tiktok-to-website", "scripts"))
import tiktok_to_website as t

TIKTOK = """User-agent: GPTBot
User-agent: OAI-SearchBot
User-agent: ChatGPT-User
User-agent: Claude-User
User-agent: Claude-SearchBot
User-agent: PerplexityBot
User-agent: Perplexity-User
Disallow: /

User-agent: *
Allow: /tag
Disallow: /search?
"""
VTT = """WEBVTT

00:00:00.100 --> 00:00:02.000
A small kitchen is
eighteen thousand dollars.

00:01:04.000 --> 00:01:06.000
It takes <b>six</b> weeks.
"""


def plan(**over):
    a = {"question": "How much is a small kitchen in Austin?", "answer": "A small kitchen is $18,000 and takes 6 weeks.", "videos": ["kitchen"]}
    a.update(over)
    return {"business": {"name": "Cedar & Stone", "url": "https://cedar.example"}, "answers": [a]}


class InFolder(unittest.TestCase):
    def setUp(self):
        self.old, self.tmp = os.getcwd(), tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        os.mkdir("v")

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def put(self, name, text):
        os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
        with open(name, "w", encoding="utf-8") as f:
            f.write(text)

    def get(self, name):
        with open(name, encoding="utf-8") as f:
            return f.read()

    def run_it(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = t.main(list(args))
        return code, out.getvalue()

    def kitchen(self, **over):
        self.put("v/kitchen.vtt", VTT)
        self.run_it("read", "v")
        self.put("tiktok-to-website/answers.json", json.dumps(plan(**over)))
        return self.run_it("build")


class Robots(unittest.TestCase):
    def test_tiktok_lets_google_in_and_nobody_else(self):
        self.assertEqual(t.readers_for(TIKTOK, "/@you/video/7"), {"Google": "yes", "ChatGPT": "no", "Claude": "no", "Perplexity": "no"})

    def test_search_yes_and_open_no_is_partly(self):
        self.assertEqual(t.readers_for("User-agent: ChatGPT-User\nDisallow: /\n", "/")["ChatGPT"], "partly")

    def test_no_file_means_everyone(self):
        self.assertEqual(set(t.readers_for("", "/").values()), {"yes"})

    def test_longest_rule_wins(self):
        g = t.parse_robots("User-agent: *\nDisallow: /\nAllow: /answers/\n")
        self.assertTrue(t.allowed(g, "Googlebot", "/answers/x"))
        self.assertFalse(t.allowed(g, "Googlebot", "/cart"))

    def test_own_group_beats_star(self):
        g = t.parse_robots("User-agent: *\nDisallow: /\n\nUser-agent: OAI-SearchBot\nAllow: /\n")
        self.assertTrue(t.allowed(g, "OAI-SearchBot", "/x"))
        self.assertFalse(t.allowed(g, "ChatGPT-User", "/x"))


class Numbers(unittest.TestCase):
    def same(self, a, b):
        self.assertEqual(set(t.numbers(a)), set(t.numbers(b)), (a, b))

    def test_words_and_digits_match(self):
        self.same("eighteen thousand dollars", "$18,000")
        self.same("eighteen thousand five hundred", "$18.5k")
        self.same("twenty-five hundred", "2,500")
        self.same("a hundred and fifty", "150")
        self.same("one point five million", "1.5 million")

    def test_range_in_thousands(self):
        self.assertIn(18000.0, t.numbers("18 to 32 thousand"))
        self.assertIn(18000.0, t.numbers("eighteen to thirty-two thousand"))

    def test_small_counts_in_words_are_not_facts(self):
        self.assertEqual(t.numbers("The two things to ask, one by one", True), {})
        self.assertEqual(set(t.numbers("It takes two weeks", True)), {2.0})

    def test_metres_are_not_millions(self):
        self.assertEqual(set(t.numbers("18 m")), {18.0})

    def test_addresses_are_not_facts(self):
        self.assertEqual(t.numbers("see https://x.com/a/2024 or 99designs.com/7"), {})


class Kinds(unittest.TestCase):
    def test_six_weeks_does_not_prove_six_dollars(self):
        seen = set()
        t.numbers("$18,000 and six weeks, or 20%", seen=seen)
        self.assertEqual({(v, k) for v, k, _ in seen}, {(18000.0, "money"), (6.0, "week"), (20.0, "%")})

    def test_the_right_price_only_above_the_other_one(self):
        plan = {"disagree": [{"fact": "Price", "use": "$18,000", "says": [{"video": "a", "value": "$18,000"}, {"video": "b", "value": "$21,000"}]}]}
        self.assertEqual((t.settled("a", plan), t.settled("b", plan)), ([], ["Price today: $18,000"]))


class Read(InFolder):
    def test_links_are_refused(self):
        with self.assertRaises(SystemExit) as e:
            t.main(["read", "https://www.tiktok.com/@me/video/7123456789012345678"])
        self.assertIn("video files", str(e.exception))

    def test_subtitles_keep_their_times(self):
        self.put("v/kitchen.vtt", VTT)
        self.run_it("read", "v")
        self.assertEqual(self.get("tiktok-to-website/words/kitchen.txt"),
                         "[0:00] A small kitchen is eighteen thousand dollars.\n[1:04] It takes six weeks.\n")

    def test_corrections_survive_a_second_read(self):
        self.put("v/a.txt", "It costs fifty dollars")
        self.run_it("read", "v")
        self.put("tiktok-to-website/words/a.txt", "It costs fifteen dollars\n")
        self.run_it("read", "v")
        self.assertIn("fifteen", self.get("tiktok-to-website/words/a.txt"))

    def test_text_next_to_a_video_wins(self):
        self.put("v/a.mp4", "not really a video")
        self.put("v/a.txt", "hello")
        code, out = self.run_it("read", "v")
        self.assertEqual((code, t.words_of("a")), (0, "hello"))

    def test_a_folder_of_pictures_is_a_carousel(self):
        for n in (1, 2):
            self.put(f"v/my-slides/{n}.jpg", "x")
        code, out = self.run_it("read", "v")
        self.assertIn("2 slides", out)

    def test_two_files_with_one_name_stop(self):
        self.put("v/My Deck.txt", "a")
        self.put("v/my-deck.txt", "b")
        with self.assertRaises(SystemExit):
            t.main(["read", "v"])


class Build(InFolder):
    def test_a_page_with_only_what_was_said(self):
        code, out = self.kitchen()
        page = self.get("tiktok-to-website/ready/pages/how-much-is-a-small-kitchen-in-austin.html")
        self.assertEqual(code, 0)
        self.assertIn("1 of 1 videos turned into 1 page", out)
        self.assertIn("eighteen thousand dollars", page)
        self.assertIn("Cedar &amp; Stone", page)

    def test_a_number_nobody_said_is_held_back(self):
        code, out = self.kitchen(answer="A small kitchen is $19,000.")
        self.assertEqual(code, 1)
        self.assertIn("$19,000, in the answer", out)
        self.assertFalse(os.path.exists("tiktok-to-website/ready/pages/how-much-is-a-small-kitchen-in-austin.html"))

    def test_an_old_good_page_goes_when_it_stops_being_true(self):
        self.kitchen()
        self.put("tiktok-to-website/answers.json", json.dumps(plan(caption="Only $17,000!")))
        self.run_it("build")
        self.assertFalse(os.path.exists("tiktok-to-website/ready/pages/how-much-is-a-small-kitchen-in-austin.html"))

    def two_prices(self, use):
        self.put("v/kitchen.txt", "A small kitchen is $18,000.")
        self.put("v/tour.txt", "This small kitchen was $21,000.")
        self.run_it("read", "v")
        p = plan(answer="A small kitchen in Austin comes with counters.", videos=["kitchen"])
        p["disagree"] = [{"fact": "Small kitchen", "says": [{"value": "$18,000", "video": "kitchen"}, {"value": "$21,000", "video": "tour"}], "use": use}]
        self.put("tiktok-to-website/answers.json", json.dumps(p))
        return self.run_it("build")

    def test_an_open_price_holds_the_page(self):
        code, out = self.two_prices("")
        self.assertEqual(code, 1)
        self.assertIn("Which is right today? Small kitchen: $18,000 or $21,000", " ".join(out.split()))
        self.assertEqual(self.files(), [])

    def test_a_settled_price_goes_above_the_old_words(self):
        self.assertEqual(self.two_prices("$21,000")[0], 0)
        page = self.get("tiktok-to-website/ready/pages/how-much-is-a-small-kitchen-in-austin.html")
        self.assertLess(page.index("Small kitchen today: $21,000"), page.index("A small kitchen is $18,000."))
        self.assertIn("Small kitchen today: $21,000", self.get("tiktok-to-website/ready/youtube/how-much-is-a-small-kitchen-in-austin.txt"))

    def files(self):
        return sorted(f for _, _, fs in os.walk("tiktok-to-website/ready") for f in fs)

    def test_an_answer_taken_out_leaves_nothing_behind(self):
        self.kitchen()
        self.assertEqual(len([f for f in self.files() if f.startswith("how-much")]), 5)
        self.put("tiktok-to-website/answers.json", json.dumps(plan(question="How long does a kitchen take?")))
        self.run_it("build")
        self.assertEqual([f for f in self.files() if f.startswith("how-much")], [])

    def test_slides_are_not_a_video(self):
        self.put("v/paint/1.jpg", "x")
        self.run_it("read", "v")
        self.put("tiktok-to-website/words/paint.txt", "Paint them. $3,500.\n")
        self.put("tiktok-to-website/answers.json", json.dumps(plan(answer="Painting costs $3,500.", videos=["paint"])))
        self.assertEqual(self.run_it("build")[0], 0)
        self.assertIn("What my slides say", self.get("tiktok-to-website/ready/pages/how-much-is-a-small-kitchen-in-austin.html"))
        self.assertFalse([f for f in os.listdir("tiktok-to-website/ready") if f == "youtube"])
        self.assertNotIn(">YouTube</a>", self.get("tiktok-to-website/report.html"))

    def test_headings_count_each_kind(self):
        v = {"a": {}, "b": {"slides": ["1.jpg"]}, "c": {}}
        a = {"videos": ["a", "b", "c"]}
        self.assertEqual([t.said_title(a, v, n) for n in (1, 2, 3)], ["What I say in video 1", "What my slides say", "What I say in video 2"])

    def test_index_links_work_at_their_address(self):
        self.kitchen()
        self.assertIn('href="how-much-is-a-small-kitchen-in-austin.html"', self.get("tiktok-to-website/ready/pages/index.html"))
        p = plan()
        p["business"]["pages_at"] = "https://cedar.example/answers/"
        self.put("tiktok-to-website/answers.json", json.dumps(p))
        self.run_it("build")
        self.assertIn('href="https://cedar.example/answers/how-much-is-a-small-kitchen-in-austin"', self.get("tiktok-to-website/ready/pages/index.html"))

    def test_the_owner_can_confirm_a_number(self):
        self.kitchen()
        p = plan(answer="A small kitchen is $18,000. The deposit is $500.")
        p["owner_facts"] = ["The deposit is $500"]
        self.put("tiktok-to-website/answers.json", json.dumps(p))
        self.assertEqual(self.run_it("build")[0], 0)

    def test_a_clean_copy_must_be_what_was_said(self):
        self.kitchen()
        self.put("tiktok-to-website/clean/kitchen.txt", "Our award winning team makes dreams come true for families all over Texas.")
        self.assertIn("wasn't used", self.run_it("build")[1])
        self.put("tiktok-to-website/clean/kitchen.txt", "A small kitchen is eighteen thousand dollars.\n\nIt takes six weeks.")
        self.assertNotIn("wasn't used", self.run_it("build")[1])

    def test_two_answers_to_one_question_stop(self):
        self.kitchen()
        p = plan()
        p["answers"] *= 2
        p["answers"][1] = dict(p["answers"][0])
        self.put("tiktok-to-website/answers.json", json.dumps(p))
        with self.assertRaises(SystemExit):
            t.main(["build"])

    def test_nothing_from_a_video_runs_as_code(self):
        self.put("v/x.txt", "<script>alert(1)</script> hello")
        self.run_it("read", "v")
        self.put("tiktok-to-website/videos.json", json.dumps({"x": {"link": "javascript:alert(1)", "caption": ""}}))
        self.put("tiktok-to-website/answers.json", json.dumps(plan(question="Is <b>it</b> safe?", answer="Yes.", videos=["x"])))
        self.run_it("build")
        page = self.get("tiktok-to-website/ready/pages/is-b-it-b-safe.html")
        self.assertNotIn("<script", page)
        self.assertNotIn("javascript:", page)

    def test_players(self):
        self.assertEqual(t.player("https://www.tiktok.com/@a.b/video/7714468331356572959?x=1")[0], "https://www.tiktok.com/player/v1/7714468331356572959")
        self.assertEqual(t.player("https://youtu.be/AGkRkNuhO_o")[0], "https://www.youtube-nocookie.com/embed/AGkRkNuhO_o")
        self.assertEqual(t.player("https://example.com/x"), (None, None))

    def test_youtube_fits(self):
        self.put("v/long.txt", "word " * 3000)
        self.run_it("read", "v")
        self.put("tiktok-to-website/answers.json", json.dumps(plan(answer="It is long.", videos=["long"])))
        self.run_it("build")
        self.assertLess(len(self.get("tiktok-to-website/ready/youtube/how-much-is-a-small-kitchen-in-austin.txt")), 5100)

    def test_the_date_moves_only_with_the_page(self):
        self.kitchen()
        d = json.loads(self.get("tiktok-to-website/dates.json"))
        k = next(iter(d))
        d[k]["date"] = "2026-01-05"
        self.put("tiktok-to-website/dates.json", json.dumps(d))
        self.run_it("build")
        self.assertIn("5 January 2026", self.get(f"tiktok-to-website/ready/pages/{k}.html"))

    def test_asked_is_counted(self):
        self.put("tiktok-to-website/asked.csv", "date,assistant,question,found_you\n2027-01-28,ChatGPT,q1,no\n2027-01-28,ChatGPT,q2,yes\n")
        self.assertIn("1 of 2 answers", self.kitchen()[1])


class Verify(InFolder):
    def serve(self, files):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = files.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                self.wfile.write((body or "").encode())

            def log_message(self, *a):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return f"http://127.0.0.1:{s.server_port}"

    def setUp(self):
        super().setUp()
        for k in ("no_proxy", "NO_PROXY"):
            os.environ[k] = "127.0.0.1"

    def test_the_built_page_passes(self):
        self.kitchen()
        name = "how-much-is-a-small-kitchen-in-austin"
        base = self.serve({f"/answers/{name}": self.get(f"tiktok-to-website/ready/pages/{name}.html"), "/robots.txt": "User-agent: *\nDisallow: /cart\n"})
        code, out = self.run_it("verify", f"{base}/answers/{name}")
        self.assertEqual((code, out.count("ok ")), (0, 5), out)

    def test_an_empty_javascript_page_fails(self):
        self.kitchen()
        name = "how-much-is-a-small-kitchen-in-austin"
        base = self.serve({f"/{name}": "<title>App</title><div id=root></div><script>render('A small kitchen is $18,000')</script>", "/robots.txt": TIKTOK})
        code, out = self.run_it("verify", f"{base}/{name}")
        self.assertEqual(code, 1)
        self.assertIn("keeps out ChatGPT, Claude, Perplexity", out)
        self.assertIn("JavaScript adds it later", out)


if __name__ == "__main__":
    unittest.main()
