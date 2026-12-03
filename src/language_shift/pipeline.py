"""LaTeX source of one paper -> text for the tagger, as a list of named steps you can trace.

    uv run python -m language_shift.pipeline 2508.04926v1 [more ids]

prints one line per step and writes every intermediate text to data/trace/<id>/ (to parse all papers
and save prose, comments, TikZ, math and the counts, use language_shift.parse):
    01_flatten.tex       the main file with all \\input inlined (flatten.py)
    02_comments.tex      % comments and comment environments removed
    03_macros.tex        the author's macros expanded, their definitions removed
    04_conditionals.tex  \\iffalse ... \\fi removed that only macros produced (\\hide{x}); before the body
                         is cut, so an \\appendix hidden this way doesn't count
    05_body.tex          only the body: from \\begin{document} to the appendix (or \\end{document})
    06_front_matter.tex  title, authors, affiliations, keywords removed; the abstract stays
    07_tikz.tex          tikzpicture blocks taken out (in 07_tikz.removed.jsonl)
    08_floats.tex        figures, tables, algorithms, listings, captions, \\includegraphics removed
    09_layout.tex        \\vspace{..}, \\pagestyle{..}, \\vskip 0.5cm and other setup commands removed
    10_math.tex          math replaced by MATHEXPR
    11_refs.tex          \\cite -> CITEREF, \\ref -> XREF, labels and bibliography removed
    12_headings.tex      \\section{...} etc. removed with their titles
    13_footnotes.tex     footnotes removed (their text in 13_footnotes.removed.jsonl; parse.py saves them)
    14_plain_text.tex    plain text (pylatexenc), one paragraph per block: this goes to the tagger
    15_language.tex      the same text; the language of its first 1,000 words (lingua) in
                         15_language.removed.jsonl; a paper not in English is not used
Next to each NN_<step>.tex is what the step took out (NN_<step>.removed.jsonl) and its problems
(NN_<step>.problems.jsonl). `diff 02_comments.tex 03_macros.tex` shows exactly what one step did.

The text of the last two steps goes to the tagger (tag.py).

One step at a time (each reads the saved text of the step before it in data/trace/<id>/, so you can
edit e.g. 02_comments.tex by hand and see what macros makes of it; missing earlier steps are run first):
    uv run python -m language_shift.pipeline 2508.04926v1 --step macros     # only step 03
    uv run python -m language_shift.pipeline 2508.04926v1 --from math       # step 10 and all after it
    uv run python -m language_shift.pipeline --list                         # the step names
--step leaves the later files as they were (stale if the step changed its output); --from rewrites them.

In code:
    steps = run(Path("data/sources/unpacked/2508.04926v1"))
    steps[-1].text
    s = run_step("2508.04926v1", "macros")    # one step, as --step; s.text, s.removed, s.problems
    s = load_step("2508.04926v1", "macros")   # read its saved files without running anything
Every step after flatten is a function text -> (text, removed, problems); to add one, write it and
add it to STEPS.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
from dataclasses import dataclass
from pathlib import Path

from language_shift.arxiv_source import DATA_DIR, fetch_paper
from language_shift.flatten import find_main_tex
from language_shift.latex_comments import BEGIN_DOC, END_DOC, remove_comments
from language_shift.latex_macros import expand_macros, find_macros, remove_definitions
from language_shift.language import detect_language
from language_shift.latex_math import replace_math
from language_shift.latex_refs import replace_refs
from language_shift.latex_text import (drop_appendix, drop_floats, drop_front_matter, drop_headings,
                                       drop_footnotes, drop_layout, extract_tikz, to_plain_text)

TRACE_DIR = DATA_DIR.parent / "trace"
PROSE_DIR = DATA_DIR.parent / "prose"  # <id>.txt: the final text of each paper, input of tag.py
COMMENTS_DIR = DATA_DIR.parent / "comments"  # <id>.jsonl: its comments (steps 02 and 04), written by parse.py


@dataclass
class Step:
    name: str
    text: str
    removed: list  # what the step took out of the text (comments, macro definitions, math, ...)
    problems: list


def expand_all_macros(text: str) -> tuple[str, list, list]:
    macros, skipped = find_macros(text)
    defined = [{"name": n, **dataclasses.asdict(m)} for n, m in macros.items()]
    # Remove the macro definitions and expand the macros themself
    return expand_macros(remove_definitions(text), macros), defined, skipped


def keep_body(text: str) -> tuple[str, list, list]:
    """ Remove everything before \begin{document} and after \end{document}"""
    """The body: from \\begin{document} to the appendix (latex_comments.APPENDIX), or to the first
    \\end{document} after it, or to the end. Removed: one dict with preamble, appendix and after_end."""
    b = BEGIN_DOC.search(text)
    problems = [] if b else ["no \\begin{document}: kept the text before the appendix"]
    start = b.end() if b else 0
    e = END_DOC.search(text, start)
    body, appendix, _ = drop_appendix(text[start: e.start() if e else len(text)])
    return body, [{"preamble": text[: b.start()] if b else "", "appendix": "".join(appendix),
                   "after_end": text[e.end():] if e else ""}], problems


STEPS = [
    ("comments", remove_comments),
    ("macros", expand_all_macros),
    ("conditionals", remove_comments),  # \\iffalse from macros like \\hide{x}, on the whole text
    ("body", keep_body),
    ("front_matter", drop_front_matter),
    ("tikz", extract_tikz),
    ("floats", drop_floats),
    ("layout", drop_layout),
    ("math", replace_math),
    ("refs", replace_refs),
    ("headings", drop_headings),
    ("footnotes", drop_footnotes),
    ("plain_text", to_plain_text),
    ("language", detect_language),
]


def run(paper_dir: Path) -> list[Step]:
    main, text, missing = find_main_tex(paper_dir)
    if main is None:
        raise ValueError(f"{paper_dir.name}: no main .tex file found")
    steps = [Step("flatten", text, [{"main": str(main)}], [f"not found: {n}" for n in missing])]
    for name, step in STEPS:
        text, removed, problems = step(text)
        steps.append(Step(name, text, removed, problems))
    return steps


# ------------------------------------------------------------------ one step at a time
STEP_NAMES = ["flatten"] + [name for name, _ in STEPS]


def run_step(paper: str, name: str, out: Path = TRACE_DIR) -> Step:
    """Runs one step on the saved text of the step before it (running and saving the earlier steps
    that have no files yet) and saves its files. paper: id with version, e.g. 2508.04926v1."""
    i = _index(name)
    trace = out / _folder(paper)
    if name == "flatten":
        main, text, missing = find_main_tex(paper_dir(paper))
        if main is None:
            raise ValueError(f"{paper}: no main .tex file found")
        step = Step("flatten", text, [{"main": str(main)}], [f"not found: {n}" for n in missing])
    else:
        prev = STEP_NAMES[i - 1]
        if not _stem(trace, prev).with_suffix(".tex").is_file():
            run_step(paper, prev, out)
        text = _stem(trace, prev).with_suffix(".tex").read_text(encoding="utf-8")
        step = Step(name, *dict(STEPS)[name](text))
    write_step(step, trace)
    return step


def run_from(paper: str, name: str, out: Path = TRACE_DIR) -> list[Step]:
    """Runs step `name` and every step after it, each on the saved text of the one before."""
    return [run_step(paper, n, out) for n in STEP_NAMES[_index(name):]]


def load_step(paper: str, name: str, out: Path = TRACE_DIR) -> Step:
    """The saved files of one step, without running anything."""
    stem = _stem(out / _folder(paper), name)
    items = {kind: [json.loads(line) for line in Path(f"{stem}.{kind}.jsonl").read_text(encoding="utf-8").splitlines()]
             for kind in ("removed", "problems")}
    return Step(name, stem.with_suffix(".tex").read_text(encoding="utf-8"), items["removed"], items["problems"])


def paper_dir(paper: str) -> Path:
    """The unpacked source of a paper (id with version), downloaded first if it is not on disk."""
    d = DATA_DIR / "unpacked" / _folder(paper)
    if not d.is_dir():
        arxiv_id, version = re.fullmatch(r"(.+?)(v\d+)", paper).groups()
        d = fetch_paper(arxiv_id, version).dir
    return d


def _folder(paper: str) -> str:
    return paper.replace("/", "_")  # old-style ids: hep-th/9901001v1


def _index(name: str) -> int:
    if name not in STEP_NAMES:
        raise ValueError(f"unknown step {name!r}; steps: {', '.join(STEP_NAMES)}")
    return STEP_NAMES.index(name)


def _stem(trace: Path, name: str) -> Path:
    return trace / f"{_index(name) + 1:02d}_{name}"


# ------------------------------------------------------------------ trace
def write_trace(steps: list[Step], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("[0-9][0-9]_*"):
        old.unlink()  # a step list that changed would otherwise leave stale files
    for s in steps:
        write_step(s, out)


def write_step(s: Step, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    stem = _stem(out, s.name)
    stem.with_suffix(".tex").write_text(s.text, encoding="utf-8")
    for kind, items in [("removed", s.removed), ("problems", s.problems)]:
        lines = [json.dumps(_plain(x), ensure_ascii=False) + "\n" for x in items]
        Path(f"{stem}.{kind}.jsonl").write_text("".join(lines), encoding="utf-8")


def format_step(s: Step, before: str | None, shown: int = 5) -> str:
    """One step: size before and after, and the first few things it removed and its problems."""
    size = f"{len(before):,} -> {len(s.text):,} chars" if before is not None else f"{len(s.text):,} chars"
    rows = [f"  {_index(s.name) + 1:02d} {s.name}: {size}, {len(s.removed)} removed, {len(s.problems)} problems"]
    for label, items in [("-", s.removed), ("!", s.problems)]:
        for x in items[:shown]:
            line = json.dumps(_plain(x), ensure_ascii=False)
            rows.append(f"       {label} {line[:200]}{' ...' if len(line) > 200 else ''}")
        if len(items) > shown:
            rows.append(f"       {label} ... {len(items) - shown} more")
    return "\n".join(rows)


def format_trace(paper: str, steps: list[Step]) -> str:
    rows = [f"{paper}   main file: {steps[0].removed[0]['main']}",
            f"  {'step':<15}{'chars':>10}{'removed':>9}{'problems':>10}"]
    for i, s in enumerate(steps, 1):
        rows.append(f"  {i:02d} {s.name:<12}{len(s.text):>10,}{len(s.removed):>9}{len(s.problems):>10}")
        rows += [f"       ! {_plain(p)}" for p in s.problems[:3]]
        if len(s.problems) > 3:
            rows.append(f"       ! ... {len(s.problems) - 3} more")
    return "\n".join(rows)


def _plain(x):
    return dataclasses.asdict(x) if dataclasses.is_dataclass(x) else x


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", help="arXiv ids with version, e.g. 2508.04926v1")
    ap.add_argument("--out", type=Path, default=TRACE_DIR)
    one = ap.add_mutually_exclusive_group()
    one.add_argument("--step", metavar="NAME", help="run only this step (on the saved previous step)")
    one.add_argument("--from", dest="start", metavar="NAME", help="run this step and all after it")
    ap.add_argument("--list", action="store_true", help="list the step names and exit")
    args = ap.parse_args()
    if args.list or not args.ids:
        print("\n".join(f"  {i:02d} {n}" for i, n in enumerate(STEP_NAMES, 1)))
        return
    for name in filter(None, [args.step, args.start]):
        _index(name)  # an unknown name fails before any work
    for paper in args.ids:
        trace = args.out / _folder(paper)
        if args.step or args.start:
            names = [args.step] if args.step else STEP_NAMES[_index(args.start):]
            print(paper)
            for name in names:
                step = run_step(paper, name, args.out)  # first: it writes missing earlier steps
                i = _index(name)
                before = _stem(trace, STEP_NAMES[i - 1]).with_suffix(".tex").read_text(encoding="utf-8") if i else None
                print(format_step(step, before))
            print(f"  files: {trace}/\n")
            continue
        steps = run(paper_dir(paper))
        write_trace(steps, trace)
        print(format_trace(paper, steps))
        print(f"  files: {trace}/\n")


if __name__ == "__main__":
    main()
