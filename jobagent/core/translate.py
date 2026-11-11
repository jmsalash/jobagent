"""The finished CV and letter, in the language of the ad.

There is one master CV, in whatever language the candidate keeps it. Everything is
written and reviewed in that language, against their record. When the ad is in another
language, the finished CV and letter are translated as the last step, and a copy in the
master's language is kept beside them.

The CV is translated in place, text run by text run, so every bold label, date column and
line keeps its formatting. The model translates and does not rewrite: the same claims,
numbers, names and dates. Code then checks that every number in the original is still
there, and the candidate's writing rules (including any translations they have fixed for
their job titles or headings) apply to every language.
"""
import html
import json
import re
from pathlib import Path

from jobagent.core.llm import ask, ask_json
from jobagent.core.rules import load_rules
from jobagent.cv.docx_edit import DocxPackage

NAMES = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
         "pt": "Portuguese", "nl": "Dutch", "ca": "Catalan"}

# Common words that only (or mostly) one of these languages uses. Counting them is enough
# to tell an ad's language apart, with no model call.
_STOP = {
    "en": "the and of to in for with you we our are will is this that be on as your have experience team".split(),
    "es": "el la los las de del y en para con que por una un tu nuestro equipo experiencia como más se".split(),
    "fr": "le la les des du et en pour avec vous nous notre est une un dans sur expérience équipe".split(),
    "de": "der die das und für mit sie wir ist ein eine zu im den von auf erfahrung team".split(),
    "it": "il lo la gli le di del e in per con che una un nostro sono esperienza come della".split(),
    "pt": "o a os as de do da e em para com que uma um nosso você experiência como mais".split(),
    "nl": "de het een en van voor met je wij onze is in op als ervaring team".split(),
}
_WORD = re.compile(r"[a-záéíóúñüàèìòùçâêîôûäöëïß]+", re.I)


def detect(text: str) -> str:
    """The language a text is written in, as a two-letter code, or "" when it is too
    short to tell."""
    words = _WORD.findall((text or "").lower())
    if len(words) < 30:
        return ""
    counts = {lang: sum(1 for w in words if w in set(stop)) for lang, stop in _STOP.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] >= 8 else ""


def name(code: str) -> str:
    return NAMES.get(code, code)


# ---- the CV, run by run --------------------------------------------------------------

_PARA = re.compile(r"<w:p[ >].*?</w:p>", re.S)
_RUN_TEXT = re.compile(r"(<w:t(?: [^>]*)?>)(.*?)(</w:t>)", re.S)
_HAS_WORDS = re.compile(r"[^\W\d_]{2,}", re.U)


def _segments(xml: str) -> list[dict]:
    """Every paragraph with words in it, as the texts of its runs in order."""
    out = []
    for pi, m in enumerate(_PARA.finditer(xml)):
        runs = [html.unescape(t) for _o, t, _c in _RUN_TEXT.findall(m.group(0))]
        if any(_HAS_WORDS.search(r) for r in runs):
            out.append({"p": pi, "runs": runs})
    return out


def _apply(xml: str, translated: dict[int, list[str]]) -> str:
    """Put translated run texts back, paragraph by paragraph, run by run."""
    pieces, last = [], 0
    for pi, m in enumerate(_PARA.finditer(xml)):
        new_runs = translated.get(pi)
        pieces.append(xml[last:m.start()])
        para = m.group(0)
        if new_runs is not None:
            it = iter(new_runs)

            def put(rm):
                text = next(it)
                opening = rm.group(1)
                if (text != text.strip()) and "xml:space" not in opening:
                    opening = opening.replace("<w:t", '<w:t xml:space="preserve"', 1)
                return opening + html.escape(text, quote=False) + rm.group(3)
            para = _RUN_TEXT.sub(put, para)
        pieces.append(para)
        last = m.end()
    pieces.append(xml[last:])
    return "".join(pieces)


def _clean(text: str) -> str:
    # The candidate's rule holds in every language: no em dash.
    return text.replace(" — ", ", ").replace("—", "–")


SYSTEM = """You put a finished CV into {lang}. Write it the way a native {lang}-speaking
professional would have written their own CV, from scratch: idiomatic, in the phrasing
and conventions recruiters in that language expect (section headings, how roles and
achievements are worded, verb forms, date and month formats). Never translate word for
word, and never keep the source language's sentence structure when {lang} would say it
differently.
What must not change is the substance: every claim, number, date, name, company,
product, technology, email, URL and phone number stays exactly as it is. Add, drop,
soften or strengthen nothing.
Keep in the source language only proper names (companies, products, technologies,
frameworks) and the technical terms {lang}-speaking professionals normally leave
untranslated in this field. Never leave a whole phrase untranslated.
{length}
The input is a list of paragraphs, each a list of text runs that carry their own
formatting (a bold label, then normal text, and so on). Return ONLY JSON in exactly the
same shape: {{"paragraphs": [{{"p": <same number>, "runs": [<one translated string per
input run, same count, same order>]}}]}}. A run that is only punctuation, a separator or a
space stays as it is.
The candidate's writing rules, which hold in every language (follow any fixed
translations they give):
{rules}"""

BATCH = 40
LENGTH = ("Keep it as concise as the original: a CV has a page limit, and {lang} usually "
          "runs longer than English.")
CONCISE = ("A first translation ran onto an extra page. Be noticeably more concise than a "
           "literal translation: the shortest natural wording, short forms for common phrases, "
           "no filler. Still translate every claim; drop none.")


async def translate_docx(path: Path, target: str, concise: bool = False) -> list[str]:
    """Translate the CV at `path` in place into `target`. Returns notes on anything that
    did not go cleanly (a paragraph left as it was, a number that went missing)."""
    pkg = DocxPackage.load(path)
    before = pkg.extract_text()
    segs = _segments(pkg.xml)
    system = SYSTEM.format(lang=name(target), rules=load_rules()[:4000],
                           length=(CONCISE if concise else LENGTH.format(lang=name(target))))
    done: dict[int, list[str]] = {}
    notes = []
    for i in range(0, len(segs), BATCH):
        chunk = segs[i:i + BATCH]
        # The writing model, not the fast one: a CV in another language is read as closely
        # as the original, and there are only one or two of these calls per application.
        data = await ask_json(system, json.dumps({"paragraphs": chunk}, ensure_ascii=False))
        got = {int(p.get("p", -1)): p.get("runs") for p in (data or {}).get("paragraphs", [])
               if isinstance(p, dict)}
        for seg in chunk:
            runs = got.get(seg["p"])
            if isinstance(runs, list) and len(runs) == len(seg["runs"]) and all(isinstance(r, str) for r in runs):
                done[seg["p"]] = [_clean(r) for r in runs]
            else:
                notes.append(f"left untranslated: {''.join(seg['runs'])[:60]!r}")
    pkg.xml = _apply(pkg.xml, done)
    notes += missing_numbers(before, pkg.extract_text())
    pkg.save(path)
    return notes


def _numbers(text: str) -> list[str]:
    return [re.sub(r"\D", "", n) for n in re.findall(r"\d[\d.,]*", text or "")]


def missing_numbers(original: str, translated: str) -> list[str]:
    """Numbers in the original that the translation lost: a claim changed on the way.
    Separators are ignored, so 2.6M and 2,6 M count as the same number."""
    have = _numbers(translated)
    missing = []
    for n in _numbers(original):
        if n in have:
            have.remove(n)
        else:
            missing.append(n)
    return [f"number missing after translation: {n}" for n in dict.fromkeys(missing)]


LETTER_SYSTEM = """You put a cover letter into {lang}. Write it the way the candidate would
have written it themselves as a native {lang} speaker: natural, idiomatic, in their own
voice, with the greeting, register and closing a letter in that language uses. Never
translate word for word. Keep the substance: the same claims and facts, roughly the same
length, the same sign-off name, nothing added or dropped. Follow the candidate's writing
rules below in {lang} as well; where the original breaks one, the {lang} version does
not. Its style rules hold too: no "not X but Y" or "rather than X" contrasts (nor their
{lang} equivalents), no groups of three, no set-up lines, no summary closer, no em dash.
Return only the letter.
The candidate's writing rules, which hold in every language:
{rules}"""


async def translate_letter(letter: str, target: str) -> str:
    if not (letter or "").strip():
        return letter
    out = await ask(LETTER_SYSTEM.format(lang=name(target), rules=load_rules()[:6000]), letter)
    from jobagent.core.letters import fix_signoff
    return fix_signoff(_clean(out.strip()))


# ---- the copies in the master's language -------------------------------------------

def original_copy(cv_path: Path, lang: str) -> Path:
    cv_path = Path(cv_path)
    return cv_path.with_name(f"{cv_path.stem} ({name(lang)}){cv_path.suffix}")


def letter_copy(cv_path: Path, lang: str) -> Path:
    return Path(cv_path).with_name(f"letter ({name(lang)}).txt")


def originals(cv_path: Path) -> tuple[str, Path | None, Path | None]:
    """The master-language copies kept beside a translated CV, if there are any."""
    cv_path = Path(cv_path)
    for code, label in NAMES.items():
        doc = original_copy(cv_path, code)
        if doc.exists():
            return code, doc, letter_copy(cv_path, code)
    return "", None, None


def _para_texts(xml: str) -> list[str]:
    return [html.unescape("".join(t for _o, t, _c in _RUN_TEXT.findall(m.group(0))))
            for m in _PARA.finditer(xml)]


def _drop_paras(xml: str, drop: set[int]) -> str:
    pieces, last = [], 0
    for pi, m in enumerate(_PARA.finditer(xml)):
        pieces.append(xml[last:m.start()])
        if pi not in drop:
            pieces.append(m.group(0))
        last = m.end()
    pieces.append(xml[last:])
    return "".join(pieces)


def drop_order(content: dict) -> list[str]:
    """Bullets to give up, in the order the English fitting gives them up: priority 3
    before 2, oldest role first, never a role's last bullet."""
    roles = [r for r in (content or {}).get("roles") or [] if isinstance(r, dict)]
    left = [len([b for b in r.get("bullets") or [] if isinstance(b, dict)]) for r in roles]
    order = []
    for keep in (3, 2):
        for ri in range(len(roles) - 1, -1, -1):
            for b in reversed([b for b in roles[ri].get("bullets") or [] if isinstance(b, dict)]):
                if (b.get("priority") or 2) == keep and left[ri] > 1 and (b.get("text") or "").strip():
                    order.append(b["text"].strip())
                    left[ri] -= 1
    return order


async def translate_cv(cv_path: Path, original: Path, target: str, content: dict | None = None) -> list[str]:
    """Translate the CV and keep it to the original's page count. A translation that
    spills onto another page is done again, more concisely, from the original; if it
    still spills, the lowest-priority bullets go, from both copies, so the two still match."""
    from jobagent.cv.pdf import page_count
    cv_path, original = Path(cv_path), Path(original)
    notes = await translate_docx(cv_path, target)
    try:
        limit = page_count(original)
        if page_count(cv_path) <= limit:
            return notes
        cv_path.write_bytes(original.read_bytes())
        notes = await translate_docx(cv_path, target, concise=True)
        pages = page_count(cv_path)
        order = drop_order(content or {})
        # Trimmed one bullet at a time, and only in the translation: the copy in the
        # master's language stays whole, so switching back gives the full CV.
        full = cv_path.read_bytes()
        texts = _para_texts(DocxPackage.load(original).xml)
        drop: set[int] = set()
        dropped = []
        for bullet in order:
            if pages <= limit:
                break
            hit = next((i for i, t in enumerate(texts) if bullet in t and i not in drop), None)
            if hit is None:
                continue
            drop.add(hit)
            dropped.append(bullet)
            cv_path.write_bytes(full)
            pkg = DocxPackage.load(cv_path)
            pkg.xml = _drop_paras(pkg.xml, drop)
            pkg.save(cv_path)
            pages = page_count(cv_path)
        notes += [f"dropped to fit {limit} pages in {name(target)}: {d[:60]!r}" for d in dropped]
        if pages > limit:
            notes.append(f"the {name(target)} version runs to {pages} pages, one more than the original")
    except Exception as e:  # noqa: BLE001 - no page count (no LibreOffice): keep the translation
        notes.append(f"page count not checked: {str(e)[:80]}")
    return notes
