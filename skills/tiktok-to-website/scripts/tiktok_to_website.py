#!/usr/bin/env python3
"""tiktok-to-website: turn your own videos into pages AI can read.

  python3 tiktok_to_website.py check  mystore.com     who lets ChatGPT, Claude and Google in: TikTok, YouTube, your site
  python3 tiktok_to_website.py setup                  install the free transcriber on this computer (once)
  python3 tiktok_to_website.py read   my-videos/      write down what you say in each video
  python3 tiktok_to_website.py build                  answers.json in, finished pages and posts out
  python3 tiktok_to_website.py verify https://...     is the page you published readable by AI?

Everything lands in ./tiktok-to-website/. Standard library only, except the optional
transcriber. The only things it opens online are robots.txt files and the pages
you pass to `verify`. It never downloads anything from TikTok, never logs in
and never uploads your videos.
"""
import argparse
import csv
import datetime
import difflib
import html
import json
import os
import re
import subprocess
import sys
import textwrap
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

VERSION = "1.0.1"
UA = "Mozilla/5.0 (compatible; tiktok-to-website/1.0)"
OUT = "tiktok-to-website"
# faster-whisper 1.2.1 can't open files with av 18 or newer (tested 28 December 2026)
PACKAGES = ("faster-whisper==1.2.1", "av<18")
VENV = os.path.join(os.path.expanduser("~"), ".tiktok-to-website")
MEDIA = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".mp3", ".m4a", ".wav")
TEXT = (".txt", ".srt", ".vtt", ".md")
IMAGES = (".jpg", ".jpeg", ".png", ".webp", ".heic")

# name shown, bots that decide whether it can show or open a page
READERS = [
    ("Google", ("Googlebot",)),
    ("ChatGPT", ("OAI-SearchBot", "ChatGPT-User")),
    ("Claude", ("Claude-SearchBot", "Claude-User")),
    ("Perplexity", ("PerplexityBot", "Perplexity-User")),
]
# where people post, and the path of a normal post there
PLACES = [
    ("TikTok", "https://www.tiktok.com", "/@you/video/7000000000000000000"),
    ("YouTube", "https://www.youtube.com", "/watch?v=abcdefghijk"),
    ("Instagram", "https://www.instagram.com", "/reel/abcdefghijk/"),
    ("LinkedIn", "https://www.linkedin.com", "/posts/you-activity-7000000000000000000"),
]


def die(msg):
    sys.exit(msg)


def path(*parts):
    return os.path.join(OUT, *parts)


def write(name, text):
    os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
    with open(name, "w", encoding="utf-8") as f:
        f.write(text)


def load(name, default=None):
    if not os.path.exists(name):
        return default
    try:
        with open(name, encoding="utf-8") as f:
            return json.load(f)
    except ValueError as e:
        die(f"{name} is not valid JSON: {e}")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:70].strip("-") or "video"


def today():
    return datetime.date.today()


def nice_date(d):
    return f"{d.day} {d:%B %Y}"


# ---------------------------------------------------------------- check

def fetch(url, ua=UA, limit=3_000_000):
    """GET one public page. Returns (status, body, final_url). Status None = no answer."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        return None, "only http and https addresses", url
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html,text/plain,*/*;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read(limit).decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        return e.code, "", url
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:120], url


def parse_robots(text):
    """[(set of agents in lower case, [(allow?, pattern)])]"""
    groups, agents, rules, open_group = [], set(), [], False
    for line in text.lstrip("\ufeff").splitlines():
        field = re.match(r"\s*([^:#]+?)\s*:([^#]*)", line)
        if not field:
            continue
        key, val = field[1].lower(), field[2].strip()
        if key == "user-agent":
            if not open_group:
                agents, rules = set(), []
                groups.append((agents, rules))
                open_group = True
            agents.add(val.lower())
        elif key in ("allow", "disallow"):
            open_group = False
            if groups and val:
                rules.append((key == "allow", val))
    return groups


def allowed(groups, bot, target):
    """Google's rules: the bot's own group beats *, the longest match wins, allow wins a tie."""
    mine = [r for a, r in groups if bot.lower() in a] or [r for a, r in groups if "*" in a]
    best = (-1, True)
    for allow, pat in (rule for rules in mine for rule in rules):
        rx = "".join(".*" if c == "*" else re.escape(c) for c in pat.rstrip("$")) + ("$" if pat.endswith("$") else "")
        if re.match(rx, target) and (len(pat), allow) > best:
            best = (len(pat), allow)
    return best[1]


def readers_for(robots, target):
    """{"ChatGPT": "yes", "no" or "partly"}. Partly: its search may show the page, or it may open it, not both."""
    groups, out = parse_robots(robots), {}
    for name, bots in READERS:
        ok = [allowed(groups, b, target) for b in bots]
        out[name] = "yes" if all(ok) else "partly" if any(ok) else "no"
    return out


def robots_of(base):
    status, body, _ = fetch(base + "/robots.txt")
    if status == 200:
        return body
    return "" if status in (404, 410) else None  # no file = everyone may come in


def site_base(site):
    site = site if "://" in site else "https://" + site
    p = urllib.parse.urlsplit(site)
    if not p.netloc:
        die(f"That's not a website address: {site}")
    return f"{p.scheme}://{p.netloc}"


def cmd_check(args):
    places = [(n, b, t) for n, b, t in PLACES]
    if args.site:
        places.append(("Your site", site_base(args.site), "/answers/example"))
    rows = []
    for name, base, target in places:
        robots = robots_of(base)
        rows.append({"place": name, "address": base,
                     "readers": readers_for(robots, target) if robots is not None else None})
        if name == "Your site" and robots:
            blocked = [b for _, bots in READERS for b in bots if not allowed(parse_robots(robots), b, target)]
            if blocked:
                write(path("ready", "robots-fix.txt"),
                      "# Add this to your robots.txt. It lets AI search open your public pages.\n"
                      "# Copy any private paths (/cart, /account) from your old rules under it as Disallow lines.\n"
                      + "".join(f"User-agent: {b}\n" for b in blocked) + "Allow: /\n")
    write(path("check.json"), json.dumps({"date": today().isoformat(), "site": args.site, "places": rows}, indent=1))
    print(check_text(load(path("check.json"))))
    return 0


def check_text(data):
    out = [f"WHO'S ALLOWED TO READ YOU   {nice_date(datetime.date.fromisoformat(data['date']))}",
           " " * 13 + "".join(f"{n:<12}" for n, _ in READERS)]
    for r in data["places"]:
        cells = "".join(f"{r['readers'][n].replace('no', 'NO') if r['readers'] else '?':<12}" for n, _ in READERS)
        out.append(f"{r['place']:<13}{cells}".rstrip())
    if any("partly" in (r["readers"] or {}).values() for r in data["places"]):
        out.append("partly = it can find you in search or open the page, not both.")
    if any(r["readers"] is None for r in data["places"]):
        out.append("? = I couldn't check this one. Open its address with /robots.txt at the end in your browser.")
    if any(r["place"] == "Your site" and r["readers"] and set(r["readers"].values()) != {"yes"} for r in data["places"]):
        out.append(f"Your own site is blocking AI. The fix: {path('ready', 'robots-fix.txt')}")
    return "\n".join(out)


# ---------------------------------------------------------------- read

def clock(sec):
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def seconds(stamp):
    total = 0.0
    for part in stamp.replace(",", ".").split(":"):
        total = total * 60 + float(part)
    return total


def from_subtitles(text):
    """.srt or .vtt to [(second, words)]"""
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        m = re.search(r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->", block)
        if m:
            words = re.sub(r"<[^>]+>", "", block[m.end():].split("\n", 1)[-1]).replace("\n", " ").strip()
            if words:
                out.append((seconds(m[1]), words))
    return out


def read_text_file(name):
    with open(name, encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    if name.lower().endswith((".srt", ".vtt")):
        return [f"[{clock(s)}] {w}" for s, w in from_subtitles(text)]
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


TRANSCRIBE = r"""
import json, sys
from faster_whisper import WhisperModel
try:
    model = WhisperModel(sys.argv[1], device="cpu", compute_type="int8")
except Exception as e:
    print(json.dumps({"no_model": f"{type(e).__name__}: {e}"[-200:]}), flush=True)
    sys.exit(3)
lang = sys.argv[2] or None
for name in sys.argv[3:]:
    try:
        parts, info = model.transcribe(name, language=lang, vad_filter=True)
        lines = [[round(p.start, 1), p.text.strip()] for p in parts if p.text.strip()]
        print(json.dumps({"file": name, "seconds": round(info.duration), "language": info.language, "lines": lines}), flush=True)
    except Exception as e:
        print(json.dumps({"file": name, "error": f"{type(e).__name__}: {e}"[:200]}), flush=True)
"""


def venv_python():
    return os.path.join(VENV, "Scripts" if os.name == "nt" else "bin", "python" + (".exe" if os.name == "nt" else ""))


def transcriber():
    """Only our own copy: another one on this computer may have versions that don't work together."""
    py = venv_python()
    ok = os.path.exists(py) and subprocess.run([py, "-c", "import faster_whisper"], capture_output=True).returncode == 0
    return py if ok else None


def cmd_setup(args):
    if transcriber():
        print("The transcriber is already here.")
        return 0
    print(f"Installing faster-whisper in {VENV} (free, about 380 MB, runs on this computer) ...", flush=True)
    r = subprocess.run([sys.executable, "-m", "venv", VENV])
    r = r if r.returncode else subprocess.run([venv_python(), "-m", "pip", "install", "-q", *PACKAGES])
    if r.returncode or not transcriber():
        die("That didn't work. Paste what you say in each video into .txt files instead, one per video.")
    print("Done. The first read downloads the speech model once (about 460 MB).")
    return 0


def find_videos(paths):
    """{id: {file, kind}}. A subtitle or text file with the same name as a video wins over transcribing it."""
    found, folders = {}, []

    def add(name):
        stem, ext = os.path.splitext(os.path.basename(name))
        kind = "media" if ext.lower() in MEDIA else "text" if ext.lower() in TEXT else None
        if not kind or stem.startswith(".") or stem.lower() in ("readme", "links"):
            return
        i = slug(stem)
        old = found.get(i)
        if old and old["kind"] == kind and old["file"] != name:
            die(f"Two files would get the same name: {old['file']} and {name}. Rename one.")
        if not old:
            found[i] = {"file": name, "kind": kind}
        elif kind == "text":
            found[i] = {"file": old["file"], "kind": "text", "text": name}
        else:
            found[i] = {"file": name, "kind": "text", "text": old["file"]}

    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != OUT)
                pics = sorted(f for f in files if f.lower().endswith(IMAGES) and not f.startswith("."))
                if pics and not any(f.lower().endswith(MEDIA) for f in files):
                    folders.append((root, pics))
                for f in sorted(files):
                    add(os.path.join(root, f))
        elif os.path.exists(p):
            add(p)
        else:
            die(f"I can't find {p}")
    for root, pics in folders:
        i = slug(os.path.basename(os.path.abspath(root)))
        found.setdefault(i, {"file": root, "kind": "carousel", "slides": [os.path.join(root, f) for f in pics]})
    return found


def cmd_read(args):
    for p in args.paths:
        if "://" in p:
            die("Give me the video files, not links. TikTok's terms don't let tools pull content from it,\n"
                "and the originals on your phone are better anyway. No files? Paste what you say into a .txt.")
    found = find_videos(args.paths)
    if not found:
        die("No videos, text files or slides in there.")
    videos = load(path("videos.json"), {})
    todo = []
    for i, v in found.items():
        entry = videos.setdefault(i, {"link": "", "caption": "", "posted": "", "views": None})
        entry["file"] = v["file"]
        words = path("words", i + ".txt")
        if os.path.exists(words) and not args.again:
            continue  # never overwrite words someone may have corrected
        if v["kind"] == "text":
            write(words, "\n".join(read_text_file(v.get("text", v["file"]))) + "\n")
            entry["words_from"] = "your text"
        elif v["kind"] == "carousel":
            entry["words_from"], entry["slides"] = "slides", v["slides"]
        else:
            todo.append((i, v["file"]))
    py, stopped, failed = transcriber() if todo else None, "", 0
    if py:
        by_file = {f: i for i, f in todo}
        print(f"Listening to {len(todo)} video{'s' if len(todo) > 1 else ''} on this computer. The first time, it downloads the speech model.", flush=True)
        p = subprocess.Popen([py, "-c", TRANSCRIBE, args.model, args.lang, *by_file], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        for line in p.stdout:
            r = json.loads(line)
            if "no_model" in r:
                stopped = f"The speech model didn't download ({r['no_model']}).\nTry again on another network, or put a .txt with the same name next to each video."
                break
            i = by_file[r["file"]]
            if r.get("error"):
                videos[i]["problem"] = "it didn't open: " + r["error"]
                failed += 1
                continue
            if not r["lines"]:
                videos[i]["problem"] = "nobody speaks in it"
                continue
            videos[i].pop("problem", None)
            videos[i].update(seconds=r["seconds"], language=r["language"], words_from=f"speech ({args.model})")
            write(path("words", i + ".txt"), "\n".join(f"[{clock(s)}] {w}" for s, w in r["lines"]) + "\n")
        if p.wait() and not stopped:
            stopped = "The transcriber stopped early. Run the same line again, it picks up where it stopped."
    write(path("videos.json"), json.dumps(videos, indent=1, ensure_ascii=False))
    print(f"{len(videos)} videos")
    for i, v in videos.items():
        n = len(words_of(i).split())
        note = f"{n} words" if n else v.get("problem") or (
            f"{len(v['slides'])} slides: read them, then write {path('words', i + '.txt')}" if v.get("slides") else "not read yet")
        print(f"  {i:<40} {note}")
    if stopped:
        print("\n" + stopped)
        return 1
    if todo and not py:
        print("\nNo transcriber on this computer yet. Run `setup`, or put a .txt with the same name next to each video.")
        return 1
    if failed:
        print(f"\n{failed} didn't open. Export them again as .mp4, or put a .txt with the same name next to each one.")
        return 1
    return 0


STAMP = re.compile(r"^\[(\d+:\d\d(?::\d\d)?)\]\s*", re.M)


def raw_words(i):
    name = path("words", i + ".txt")
    if not os.path.exists(name):
        return ""
    with open(name, encoding="utf-8") as f:
        return f.read()


def words_of(i):
    return STAMP.sub("", raw_words(i)).strip()


# ---------------------------------------------------------------- numbers

UNITS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALE = {"thousand": 1000, "grand": 1000, "k": 1000, "million": 1_000_000, "m": 1_000_000, "billion": 1_000_000_000, "bn": 1_000_000_000}
TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?|[a-z]+", re.I)


def kind(shown):
    """What a number counts: "money", "%", "week"... or None for a bare one."""
    s = shown.lower()
    if re.search(r"[$€£]|dollar|euro|pound", s):
        return "money"
    if re.search(r"%|percent", s):
        return "%"
    m = re.search(r"(second|minute|hour|day|week|month|year|star|feet|foot|inch|mile)\w*$", s)
    return m[1].replace("foot", "feet") if m else None


def numbers(text, facts_only=False, seen=None):
    """Every number in a text, written in digits or in English words: {18000.0: "$18,000", 6.0: "6 weeks"}

    facts_only leaves out small counts in words, like "the two things to ask".
    seen, if you pass a set, collects every (number, what it counts): $18,000 and 18,000 weeks are two things.
    """
    text = re.sub(r"https?://\S+|\b[\w-]+\.(?:com|ai|io|org|net|co)\b\S*", " ", text)
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text, flags=re.I)
    digit = "|".join(list(UNITS)[:10])
    text = re.sub(rf"\b({'|'.join(UNITS)}|\d+) point ((?:(?:{digit})\b ?)+)", lambda m: str(UNITS.get(m[1].lower(), m[1])) + "."
                  + "".join(str(UNITS[w]) for w in m[2].lower().split()) + " ", text, flags=re.I)
    toks = [(m[0].lower(), m.start(), m.end()) for m in TOKEN.finditer(text)]
    out, i, last = {}, 0, None

    def scale_at(j):
        """k and m only count when they touch the number: 18k, not 18 m."""
        if j >= len(toks) or toks[j][0] not in SCALE:
            return None
        return SCALE[toks[j][0]] if len(toks[j][0]) > 2 or toks[j][1] == toks[j - 1][2] else None

    while i < len(toks):
        tok, start, end = toks[i]
        if tok[0].isdigit():
            val, i, scaled = float(tok.replace(",", "")), i + 1, False
            if scale_at(i):
                val, end, i, scaled = val * scale_at(i), toks[i][2], i + 1, scale_at(i)
        elif tok in UNITS or tok in TENS or (tok == "a" and i + 1 < len(toks) and toks[i + 1][0] in ("hundred", "thousand", "million")):
            total, part, scaled, prev = 0, 0, False, None
            while i < len(toks):
                w = toks[i][0]
                if w in UNITS and prev in (None, "ten", "big", "and"):
                    part, prev = part + UNITS[w], "unit"
                elif w in TENS and prev in (None, "big", "and"):
                    part, prev = part + TENS[w], "ten"
                elif w == "a" and prev is None:
                    part, prev = 1, "unit"
                elif w == "hundred" and part:
                    part, prev = part * 100, "big"
                elif w in SCALE and len(w) > 2 and part:
                    total, part, scaled, prev = total + part * SCALE[w], 0, SCALE[w], "big"
                elif w == "and" and prev == "big" and i + 1 < len(toks) and (toks[i + 1][0] in UNITS or toks[i + 1][0] in TENS):
                    prev = "and"
                else:
                    break
                end, i = toks[i][2], i + 1
            val = float(total + part)
        else:
            i += 1
            continue
        if val == 1 and not tok[0].isdigit():
            continue  # "one of them" is a word, not a figure
        lead = re.search(r"[$€£]\s?$", text[:start])
        unit = None if lead else re.match(r"[ -]?(%|percent|(?:second|minute|hour|day|week|month|year|dollar|euro|pound|people|customer|client|star|feet|foot|inch|mile|time)\w*)", text[end:], re.I)
        if facts_only and val <= 10 and not tok[0].isdigit() and not unit:
            continue
        shown = (lead[0] if lead else "") + text[start:end] + (unit[0] if unit else "")
        out.setdefault(val, shown)
        if seen is not None:
            seen.add((val, kind(shown), shown))
        # "18 to 32 thousand" means 18,000 to 32,000
        if scaled and last and last[0] < 1000 and re.fullmatch(r"\s*(?:to|-|–|or|and)\s*[$€£]?", text[last[1]:start]):
            out.setdefault(last[0] * scaled, text[last[2]:end])
            if seen is not None:
                seen.add((last[0] * scaled, None, text[last[2]:end]))
        last = (val, end, start)
    return out


def outgoing(a):
    """Every text of one answer that goes public, by where it goes."""
    t, y = a.get("table") or {}, a.get("youtube") or {}
    return {
        "the question": a.get("question", ""), "the answer": a.get("answer", ""),
        "the table": " | ".join(str(c) for r in [t.get("head") or [], *(t.get("rows") or [])] for c in r),
        "the sections": " ".join(f"{s.get('q', '')} {s.get('text', '')}" for s in a.get("sections") or []),
        "who it's not for": a.get("not_for") or "", "the YouTube text": f"{y.get('title', '')} {y.get('first', '')}",
        "the caption": a.get("caption") or "", "the LinkedIn post": a.get("post") or "",
    }


def not_said(a, videos, owner_facts):
    """Numbers that would go public but are in none of its videos and that the owner hasn't confirmed."""
    found = set()
    numbers(" . ".join([words_of(i) + " . " + (videos[i].get("caption") or "") for i in a["videos"]] + owner_facts), seen=found)
    said = {(v, k) for v, k, _ in found}
    vals = {v for v, _ in said}
    bad = []
    for where, text in outgoing(a).items():
        years = {float(today().year), float(today().year + 1)} if where in ("the question", "the YouTube text", "the caption") else set()
        here = set()
        numbers(text, True, here)
        # "6 weeks" in the video doesn't make "$6" true. A bare number, on either side, only has to match in size.
        bad += [(shown.strip(), where) for val, k, shown in sorted(here, key=lambda x: (x[0], x[2]))
                if val not in years and not ((val, k) in said or (val, None) in said or (k is None and val in vals))]
    return bad


def waiting(a, plan):
    """Facts the owner still has to settle in this answer's videos. The page carries their full text, so it waits."""
    return [d for d in plan.get("disagree") or [] if not d.get("use") and any(s["video"] in a["videos"] for s in d["says"])]


def settled(i, plan):
    """What's right today, for a video that says something else. The video that already says it gets no note."""
    right = lambda d: next(iter(numbers(str(d["use"]))), None)
    return [f"{d['fact']} today: {d['use']}" for d in plan.get("disagree") or [] if d.get("use")
            and any(s["video"] == i and (right(d) is None or right(d) not in numbers(str(s.get("value", "")))) for s in d["says"])]


# ---------------------------------------------------------------- build

def check_plan(plan, videos):
    errors = []
    b = plan.get("business") or {}
    if not b.get("name"):
        errors.append("business.name is empty")
    seen = set()
    for n, a in enumerate(plan.get("answers") or [], 1):
        where = f"answer {n}"
        for key in ("question", "answer", "videos"):
            if not a.get(key):
                errors.append(f"{where}: {key} is empty")
        for i in a.get("videos") or []:
            if i not in videos:
                errors.append(f"{where}: no video called {i}")
            elif not words_of(i):
                errors.append(f"{where}: {i} has no words yet")
        a["slug"] = slug(a.get("slug") or a.get("question", ""))
        if a["slug"] in seen:
            errors.append(f"{where}: two answers share the address {a['slug']}. One question, one page: merge them")
        seen.add(a["slug"])
        head = (a.get("table") or {}).get("head") or []
        if any(len(r) != len(head) for r in (a.get("table") or {}).get("rows") or []):
            errors.append(f"{where}: a table row has more or fewer cells than the head")
    if not plan.get("answers"):
        errors.append("there are no answers in it")
    if errors:
        die(f"Fix {path('answers.json')} first:\n  " + "\n  ".join(errors))


def notes_on(a):
    """Things worth a second look. They don't stop the page."""
    out, n = [], len(a["answer"].split())
    if not 30 <= n <= 150:
        out.append(f"The answer is {n} words. Aim for 40 to 120.")
    if not numbers(a["answer"], True):
        out.append("The answer has no number in it.")
    title = (a.get("youtube") or {}).get("title", "")
    if len(title) > 100:
        out.append(f"The YouTube title is {len(title)} characters. YouTube stops at 100.")
    return out


def said_text(i):
    """The words for the page: the cleaned copy if it's faithful, the raw ones if not. Returns (paragraphs, note)."""
    raw = words_of(i)
    name = path("clean", i + ".txt")
    if os.path.exists(name):
        with open(name, encoding="utf-8") as f:
            clean = f.read().strip()
        plain = lambda t: re.findall(r"[\w']+", t.lower())
        same = difflib.SequenceMatcher(None, plain(raw), plain(clean), autojunk=False).ratio()
        extra = [shown for val, shown in numbers(clean, True).items() if val not in numbers(raw)]
        if same >= 0.8 and not extra:
            return [p.strip() for p in re.split(r"\n\s*\n", clean) if p.strip()], None
        why = f"it has {', '.join(extra)}, which isn't in the video" if extra else "it's too far from what was said"
        note = f"clean/{i}.txt wasn't used: {why}."
    else:
        note = None
    text = " ".join(raw.split())
    parts, cur = [], ""
    for s in re.split(r"(?<=[.!?])\s+", text):
        cur = f"{cur} {s}".strip()
        if len(cur) > 350:
            parts.append(cur)
            cur = ""
    return parts + ([cur] if cur else []), note


def said_title(a, videos, n):
    """Heading over the words of the nth video or carousel of an answer."""
    slides = [bool(videos[i].get("slides")) for i in a["videos"]]
    mine = slides[n - 1]
    if slides.count(mine) == 1:
        return "What my slides say" if mine else "What I say in the video"
    return f"What {'my slides' if mine else 'I'} say{', part' if mine else ' in video'} {slides[:n].count(mine)}"


def filmed(a, videos):
    """The first real video of an answer, the one to upload to YouTube. Slides have none."""
    return next((i for i in a["videos"] if not videos[i].get("slides")), None)


def safe_url(u):
    u = (u or "").strip()
    return u if re.match(r"https?://[^\s\"'<>]+$", u) else ""


def player(link):
    m = re.search(r"tiktok\.com/@[\w.-]+/(?:video|photo)/(\d{15,21})", link)
    if m:
        return f"https://www.tiktok.com/player/v1/{m[1]}", "9 / 16"
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|shorts/|embed/)|youtu\.be/)([\w-]{11})", link)
    if m:
        return f"https://www.youtube-nocookie.com/embed/{m[1]}", "9 / 16" if "/shorts/" in link else "16 / 9"
    return None, None


CSS = """:root{color-scheme:light}body{margin:0;background:#fff;color:#14161f;font:18px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:680px;margin:0 auto;padding:48px 20px 80px}h1{font-size:clamp(30px,6vw,42px);line-height:1.15;letter-spacing:-.02em;margin:0 0 12px}
h2{font-size:23px;line-height:1.3;margin:40px 0 8px}p{margin:0 0 14px}a{color:inherit}.by{color:#14161f;font-size:15px;margin-bottom:24px}.answer{font-size:21px;line-height:1.5}
.wide{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:28px 0}th,td{text-align:left;padding:11px 14px 11px 0;border-bottom:1px solid #e3e6ea;vertical-align:top}
iframe{display:block;border:0;width:100%;background:#f1f3f5}.tall{max-width:340px}.said{color:#14161f}li{margin-bottom:10px}"""


def page_html(a, plan, videos, updated):
    e, b = html.escape, plan["business"]
    site = safe_url(b.get("url"))
    who = f'<a href="{e(site)}">{e(b["name"])}</a>' if site else e(b["name"])
    out = [f"<h1>{e(a['question'])}</h1>", f'<p class="by">{who}. Updated {nice_date(updated)}.</p>',
           *(f'<p class="answer">{e(p)}</p>' for p in a["answer"].split("\n\n"))]
    t = a.get("table") or {}
    if t.get("rows"):
        out.append('<div class="wide"><table><thead><tr>' + "".join(f"<th>{e(str(c))}</th>" for c in t["head"]) + "</tr></thead><tbody>"
                   + "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in t["rows"]) + "</tbody></table></div>")
    for s in a.get("sections") or []:
        out.append(f"<h2>{e(s['q'])}</h2>" + "".join(f"<p>{e(p)}</p>" for p in s["text"].split("\n\n")))
    if a.get("not_for"):
        out.append(f"<h2>Who is this not for?</h2><p>{e(a['not_for'])}</p>")
    for n, i in enumerate(a["videos"], 1):
        link = safe_url(videos[i].get("link"))
        src, ratio = player(link)
        out.append(f"<h2>{said_title(a, videos, n)}</h2>")
        out += [f"<p><b>{e(x)}</b></p>" for x in settled(i, plan)]
        if src:
            cls = ' class="tall"' if ratio == "9 / 16" else ""
            out.append(f'<p><iframe{cls} style="aspect-ratio:{ratio}" src="{src}" title="{e(a["question"])}" loading="lazy" allowfullscreen></iframe></p>')
        out += [f'<p class="said">{e(p)}</p>' for p in said_text(i)[0]]
        if link:
            out.append(f'<p class="by"><a href="{e(link)}">Watch the original</a></p>')
    if site:
        out.append(f'<h2>{e(b["name"])}</h2><p>{e(b.get("what") or "")} <a href="{e(site)}">{e(urllib.parse.urlsplit(site).netloc)}</a></p>')
    desc = textwrap.shorten(a["answer"], 155, placeholder="...")
    return shell(a["question"], desc, "\n".join(out), address(plan, a["slug"]))


LOOK = """
:root{color-scheme:light}body{background:#e6cfba linear-gradient(180deg,#344b9e 150px,#8f94bd 620px,#e6cfba 1100px) no-repeat;color:#14161f;padding:0 16px;font-family:"SF Pro Text",-apple-system,BlinkMacSystemFont,Inter,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased}
h1,h2,h3{font-family:"SF Pro Display",-apple-system,BlinkMacSystemFont,Inter,"Segoe UI",sans-serif}main{background:#fff;position:relative;max-width:900px;margin:136px auto 64px;padding:48px 52px}a{color:#2b3ae6}
.bot{position:absolute;left:36px;top:-96px;width:104px;height:104px;transform:rotate(-4deg)}h1{font-size:46px}h2{font-size:26px}p{margin-bottom:18px}.by{font-size:17px}
@media(max-width:600px){body{padding:0 10px}main{margin-top:108px;padding:30px 20px}.bot{left:16px;top:-77px;width:84px;height:84px}}
@media print{body{background:#fff}.bot{display:none}main{margin:0;padding:0}}
"""  # your own report only, the pages you publish stay plain
BOT = '''<svg class=bot viewBox="0 0 18 18" aria-hidden=true><defs><linearGradient id=g x1=".2" x2=".75" y2="1"><stop stop-color="#ffdb68"/><stop offset=".52" stop-color="#ffab21"/><stop offset="1" stop-color="#e47b07"/></linearGradient></defs><g fill="url(#g)"><path d="M9 5V2.6" stroke="#ffab21" stroke-width="1.4"/><circle cx="9" cy="2" r="1.65"/><rect x="1.9" y="4.7" width="14.2" height="12.2" rx="3.6"/></g><g fill="#15131c"><circle cx="6.3" cy="10.6" r="1.29"/><circle cx="11.7" cy="10.6" r="1.29"/></g></svg>'''


def shell(title, desc, body, canonical="", mine=False):
    e = html.escape
    canon = f'<link rel="canonical" href="{e(canonical)}">\n' if canonical else ""
    return (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            f"<title>{e(title)}</title>\n<meta name=\"description\" content=\"{e(desc)}\">\n{canon}<style>{CSS}{LOOK if mine else ''}</style>\n</head>\n<body>\n<main>\n{BOT if mine else ''}{body}\n</main>\n</body>\n</html>\n")


def address(plan, name=""):
    base = safe_url((plan["business"].get("pages_at") or "").rstrip("/"))
    return f"{base}/{name}" if base else ""


def page_md(a, plan, videos, updated):
    b = plan["business"]
    cell = lambda c: str(c).replace("|", "\\|")
    out = [f"# {a['question']}", f"{b['name']}. Updated {nice_date(updated)}.", a["answer"]]
    t = a.get("table") or {}
    if t.get("rows"):
        out.append("\n".join("| " + " | ".join(map(cell, r)) + " |" for r in [t["head"], ["---"] * len(t["head"]), *t["rows"]]))
    out += [f"## {s['q']}\n\n{s['text']}" for s in a.get("sections") or []]
    if a.get("not_for"):
        out.append(f"## Who is this not for?\n\n{a['not_for']}")
    for n, i in enumerate(a["videos"], 1):
        out.append(f"## {said_title(a, videos, n)}")
        out += [f"**{x}**" for x in settled(i, plan)]
        if safe_url(videos[i].get("link")):
            out.append(f"[Watch the original]({videos[i]['link'].strip()})")
        out += said_text(i)[0]
    if safe_url(b.get("url")):
        out.append(f"## {b['name']}\n\n{b.get('what') or ''} {b['url']}".rstrip())
    return "\n\n".join(out) + "\n"


def youtube_text(a, plan, video):
    y = a.get("youtube") or {}
    first = [y.get("first") or a["answer"]]
    if address(plan, a["slug"]):
        first.append("The full answer: " + address(plan, a["slug"]))
    desc = "\n\n".join(first + settled(video, plan) + ["Everything I say in this video:"] + said_text(video)[0]).replace("<", "").replace(">", "")
    if len(desc) > 4900:  # YouTube stops at 5,000
        desc = desc[:4900].rsplit(" ", 1)[0] + " ..."
    return f"TITLE\n{y.get('title') or a['question']}\n\nDESCRIPTION\n{desc}\n"


def srt(i, length=None):
    lines = [(seconds(m[1]), m[2].strip()) for m in re.finditer(r"^\[([\d:]+)\]\s*(.+)$", raw_words(i), re.M)]
    if not lines:
        return None
    f = lambda s: f"{int(s) // 3600:02d}:{int(s) // 60 % 60:02d}:{int(s) % 60:02d},000"
    ends = [max(b[0], a[0] + 1) for a, b in zip(lines, lines[1:])] + [max(length or 0, lines[-1][0] + 4)]
    return "\n".join(f"{n}\n{f(s)} --> {f(end)}\n{w}\n" for n, ((s, w), end) in enumerate(zip(lines, ends), 1))


def files_of(name):
    return [path("ready", "pages", name + ".html"), path("ready", "pages", name + ".md"), path("ready", "youtube", name + ".txt"),
            path("ready", "posts", name + ".txt"), path("ready", "youtube", name + ".srt")]


def remove(names):
    for name in names:
        if os.path.exists(name):
            os.remove(name)


def cmd_build(args):
    videos, plan = load(path("videos.json")), load(path("answers.json"))
    if not videos:
        die("Run `read` first.")
    if not plan:
        die(f"Write {path('answers.json')} first. SKILL.md shows what goes in it.")
    check_plan(plan, videos)
    owner = [str(x) for x in plan.get("owner_facts") or []]
    owner += [str(d["use"]) for d in plan.get("disagree") or [] if d.get("use")]
    dates = load(path("dates.json"), {})
    for old in set(dates) - {a["slug"] for a in plan["answers"]}:  # answers taken out or renamed since the last build
        remove(files_of(old))
        del dates[old]
    remove([path("ready", "pages", "index.html"), path("ready", "sitemap-lines.txt")])
    done, held = [], []
    for a in plan["answers"]:
        bad, open_facts = not_said(a, videos, owner), waiting(a, plan)
        names, film = files_of(a["slug"]), filmed(a, videos)
        remove(names)  # an older version that no longer checks out must not get published
        if bad or open_facts:
            held.append((a, bad, open_facts))
            continue
        key = json.dumps([a, [[words_of(i), settled(i, plan)] for i in a["videos"]]], sort_keys=True)
        if dates.get(a["slug"], {}).get("text") != key:
            dates[a["slug"]] = {"text": key, "date": today().isoformat()}
        updated = datetime.date.fromisoformat(dates[a["slug"]]["date"])  # the date moves only when the page does
        write(names[0], page_html(a, plan, videos, updated))
        write(names[1], page_md(a, plan, videos, updated))
        if film:
            write(names[2], youtube_text(a, plan, film))
        write(names[3], "\n\n".join(f"{h}\n{t}" for h, t in (("TIKTOK CAPTION", a.get("caption")), ("LINKEDIN", a.get("post"))) if t) + "\n")
        subs = srt(film, videos[film].get("seconds")) if film else None
        if subs:
            write(names[4], subs)
        done.append((a, notes_on(a) + [n for n in (said_text(i)[1] for i in a["videos"]) if n]))
    write(path("dates.json"), json.dumps(dates, indent=1))
    if done:
        items = "\n".join(f'<li><a href="{html.escape(address(plan, a["slug"]) or a["slug"] + ".html")}">{html.escape(a["question"])}</a></li>' for a, _ in done)
        title = f"Questions people ask {plan['business']['name']}"
        write(path("ready", "pages", "index.html"), shell(title, title, f"<h1>{html.escape(title)}</h1>\n<ul>\n{items}\n</ul>", address(plan)))
        if address(plan):
            write(path("ready", "sitemap-lines.txt"), "".join(f"<url><loc>{html.escape(address(plan, a['slug']))}</loc><lastmod>{dates[a['slug']]['date']}</lastmod></url>\n" for a, _ in done))
    text = report_text(plan, videos, done, held)
    write(path("report.txt"), text + "\n")
    write(path("report.html"), report_html(plan, videos, done, held))
    print(text)
    print(f"\nOpen {path('report.html')}. Everything to publish is in {path('ready')}/")
    return 1 if held else 0


# ---------------------------------------------------------------- report

def views_of(a, videos):
    v = [videos[i].get("views") for i in a["videos"]]
    return sum(v) if v and all(isinstance(x, (int, float)) for x in v) else None


def asked():
    """{(date, assistant): (times it used your page or name, answers)} from asked.csv"""
    name, out = path("asked.csv"), {}
    if os.path.exists(name):
        with open(name, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                hit = (r.get("found_you") or "").strip().lower() in ("yes", "y", "1", "true")
                k = ((r.get("date") or "").strip(), (r.get("assistant") or "").strip())
                a, b = out.get(k, (0, 0))
                out[k] = (a + hit, b + 1)
    return out


def sections(plan, videos, done, held):
    """The report as [(title, [lines])], shared by the text and the web page."""
    out = []
    pages = []
    for n, (a, notes) in enumerate(done, 1):
        k, v = len(a["videos"]), views_of(a, videos)
        shown = {val: s for text in outgoing(a).values() for val, s in numbers(text, True).items()}
        pages.append((f"{n}  {a['question']}", [f"{k} video{'s' if k > 1 else ''}" + (f", {v:,} views" if v else "")]
                      + ([f"Numbers on it: {', '.join(s.strip() for s in shown.values())}"] if shown else []) + notes))
    if pages:
        out.append(("PAGES READY TO PUBLISH", pages))
    waits = [(a["question"], [f"Which is right today? {d['fact']}: " + " or ".join(s["value"] for s in d["says"]) for d in facts]) for a, _, facts in held if facts]
    if waits:
        out.append(("WAITING FOR YOUR ANSWER", waits))
    unsaid = [(a["question"], [f"{shown}, in {where}" for shown, where in bad]) for a, bad, _ in held if bad]
    if unsaid:
        out.append(("NOT BUILT: YOU NEVER SAID THIS NUMBER", unsaid))
    if plan.get("disagree"):
        out.append(("YOU SAID TWO DIFFERENT THINGS", [
            (d["fact"], [f"{s['value']}   in {s['video']}" for s in d["says"]] + [f"Use: {d['use']}" if d.get("use") else "Which one is right today?"])
            for d in plan["disagree"]]))
    asks = [(a["question"], a["ask_owner"]) for a in plan["answers"] if a.get("ask_owner")]
    if asks:
        out.append(("ONLY YOU KNOW", asks))
    if plan.get("corrected"):
        out.append(("WORDS I CORRECTED, CHECK THEM", [(c["video"], [f"heard: {c['heard']}", f"now: {c['fixed']}"]) for c in plan["corrected"]]))
    if plan.get("film_next"):
        out.append(("FILM THIS NEXT", [(f["question"], [f.get("why") or ""]) for f in plan["film_next"]]))
    if plan.get("skipped"):
        out.append(("LEFT OUT", [(s["video"], [s.get("why") or ""]) for s in plan["skipped"]]))
    if asked():
        out.append(("DOES AI FIND YOU", [(f"{who}, {date}", [f"{hit} of {n} answers"]) for (date, who), (hit, n) in sorted(asked().items())]))
    return out


def headline(plan, videos, done):
    k = len({i for a, _ in done for i in a["videos"]})
    return f"{k} of {len(videos)} videos turned into {len(done)} page{'' if len(done) == 1 else 's'} AI can read"


def report_text(plan, videos, done, held):
    out = [f"TIKTOK-TO-WEBSITE   {plan['business']['name']}   {nice_date(today())}", headline(plan, videos, done)]
    if load(path("check.json")):
        out += ["", check_text(load(path("check.json")))]
    for title, items in sections(plan, videos, done, held):
        out += ["", title]
        for head, lines in items:
            out += textwrap.wrap(head, 64, subsequent_indent="   ")
            out += [w for ln in lines if ln for w in textwrap.wrap(ln, 61, initial_indent="   ", subsequent_indent="   ")]
    return "\n".join(out)


def report_html(plan, videos, done, held):
    e = html.escape
    body = [f"<h1>{e(headline(plan, videos, done))}</h1>", f'<p class="by">{e(plan["business"]["name"])}. {nice_date(today())}. Drafts, nothing is online yet.</p>']
    check = load(path("check.json"))
    if check:
        mark = lambda r, n: "?" if not r["readers"] else r["readers"][n] if r["readers"][n] != "no" else '<b style="color:#c3271b">no</b>'
        body.append("<h2>Who's allowed to read you</h2><div class=\"wide\"><table><thead><tr><th></th>" + "".join(f"<th>{n}</th>" for n, _ in READERS) + "</tr></thead><tbody>"
                    + "".join(f"<tr><th>{e(r['place'])}</th>" + "".join(f"<td>{mark(r, n)}</td>" for n, _ in READERS) + "</tr>" for r in check["places"]) + "</tbody></table></div>")
    yt = lambda s: f'<a href="ready/youtube/{s}.txt">YouTube</a> · ' if os.path.exists(path("ready", "youtube", s + ".txt")) else ""
    links = {f"{n}  {a['question']}": a["slug"] for n, (a, _) in enumerate(done, 1)}
    for title, items in sections(plan, videos, done, held):
        body.append(f"<h2>{e(title.capitalize().replace('ai ', 'AI '))}</h2>")
        for head, lines in items:
            s = links.get(head)
            more = (f'<br><a href="ready/pages/{s}.html">page</a> · {yt(s)}<a href="ready/posts/{s}.txt">caption and post</a>') if s else ""
            body.append(f"<p><b>{e(head)}</b><br>" + "<br>".join(e(x) for x in lines if x) + more + "</p>")
    return shell("tiktok-to-website", "Your report", "\n".join(body), mine=True)


# ---------------------------------------------------------------- verify

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.tag, self.title, self.h1, self.text, self.noindex = 0, None, "", "", [], False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "template"):
            self.skip += 1
        elif tag == "meta" and (a.get("name") or "").lower() in ("robots", "googlebot", "oai-searchbot") and "noindex" in (a.get("content") or "").lower():
            self.noindex = True
        elif tag in ("title", "h1"):
            self.tag = tag

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template"):
            self.skip = max(0, self.skip - 1)
        elif tag == self.tag:
            self.tag = None

    def handle_data(self, data):
        if self.skip:
            return
        if self.tag == "title":
            self.title += data
            return
        if self.tag == "h1":
            self.h1 += data
        self.text.append(data)


def flat(t):
    return " ".join(re.findall(r"[\w']+", (t or "").lower()))


def judge(body, robots, url, plan):
    """[(ok, what)] for one published page."""
    p = Page()
    p.feed(body)
    text, target = flat(" ".join(p.text)), urllib.parse.urlsplit(url).path or "/"
    out = []
    if robots is None:
        out.append((None, "robots.txt didn't open, so I can't say who's allowed in"))
    else:
        who = readers_for(robots, target)
        no = [n + (" (partly)" if ok == "partly" else "") for n, ok in who.items() if ok != "yes"]
        out.append((not no, "Everyone's allowed in" if not no else "Your robots.txt keeps out " + ", ".join(no)))
    out.append((not p.noindex, "The page may be indexed" if not p.noindex else "The page says noindex. Remove that tag"))
    last = target.rstrip("/").rsplit("/", 1)[-1].removesuffix(".html")
    a = next((a for a in plan.get("answers", []) if a.get("slug") == last or (flat(a["question"]) and flat(a["question"]) == flat(p.h1))), None)
    if not a:
        n, scripts = len(text.split()), len(re.findall(r"<script\b", body, re.I))
        out.append((True, f"The text is in the page: {n} words") if n > 150 else (None, f"This page has only {n} words of text. Fine for a list of links") if n > 20 and not scripts
                   else (False, f"Only {n} words of text are in the page before JavaScript runs, so most AI won't see the rest"))
        return out
    out.append((flat(a["question"]) in flat(p.title) + " | " + flat(p.h1), "The question is the title"))
    start = flat(" ".join(a["answer"].split()[:12]))
    out.append((start in text, "The answer is in the page before JavaScript runs" if start in text else
                "The answer isn't in the page's HTML. JavaScript adds it later, so most AI won't see it"))
    words = [flat(" ".join(said_text(i)[0]))[:120] for i in a["videos"]]
    out.append((all(w in text for w in words), "What you say in the video is there as text"))
    return out


def cmd_verify(args):
    plan, bad = load(path("answers.json"), {}), 0
    for a in plan.get("answers", []):
        a["slug"] = slug(a.get("slug") or a.get("question", ""))
    for url in args.urls:
        url = url if "://" in url else "https://" + url
        print(url)
        status, body, final = fetch(url)
        if status != 200:
            print(f"   FIX   it doesn't open ({status or body})")
            bad += 1
            continue
        rows = judge(body, robots_of(site_base(final)), final, plan)
        for ok, what in rows:
            print(f"   {'?  ' if ok is None else 'ok ' if ok else 'FIX'}   {what}")
        bad += any(ok is False for ok, _ in rows)
    print("\nA firewall can still turn AI away. To be sure, paste the address into ChatGPT and ask it to quote the first line.")
    return 1 if bad else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=VERSION)
    s = p.add_subparsers(dest="cmd", required=True)
    c = s.add_parser("check", help="who may read TikTok, YouTube and your site")
    c.add_argument("site", nargs="?")
    s.add_parser("setup", help="install the free transcriber")
    r = s.add_parser("read", help="write down what you say in each video")
    r.add_argument("paths", nargs="+")
    r.add_argument("--lang", default="", help="two letters, like en or it. Found by itself if left out")
    r.add_argument("--model", default="small", help="tiny, base, small, medium or large-v3")
    r.add_argument("--again", action="store_true", help="redo videos that already have words, corrections included")
    s.add_parser("build", help="write the pages, the YouTube text and the posts")
    v = s.add_parser("verify", help="check pages you've published")
    v.add_argument("urls", nargs="+")
    args = p.parse_args(argv)
    return {"check": cmd_check, "setup": cmd_setup, "read": cmd_read, "build": cmd_build, "verify": cmd_verify}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
