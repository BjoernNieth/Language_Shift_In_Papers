"""Parse every downloaded LaTeX paper: prose for the tagger, and one row of counts per paper.

    uv run python -m language_shift.parse                # the first 6 LaTeX papers (by rank) per field-month
    uv run python -m language_shift.parse --per-field-month 20
    uv run python -m language_shift.parse 2508.04926v1   # only these (parses again)

6 per field-month are 3 fields x 262 months (2005-01 to 2026-10) x 6 = 4,716 papers. The download ranks
papers at random within each field-month, so the first n by rank are a random sample of it. Papers already parsed are skipped.

Per paper (<id> as in data/sources/unpacked/):
    data/prose/<id>.txt          the text for tag.py (pipeline step 14)
    data/comments/<id>.jsonl     every comment with its part (preamble, body, appendix, after_end)
    data/tikz/<id>.jsonl         the tikzpicture blocks of the body
    data/math/<id>.jsonl         the math of the body
    data/footnotes/<id>.jsonl    the footnotes of the body prose (not in the prose): latex (math, citations
                                 and refs already placeholders) and text (plain, as the prose)
    data/features/papers/<id>.json   the counts below
At the end the rows of the sample are collected in data/features/papers.parquet, with field, year,
month (of the latest version) and subfield from sample/papers.csv.

"Body" is always the text from \\begin{document} to \\appendix (or \\end{document}). Counts:
    status            ok | no_main (no LaTeX main file) | error: <message>, or one of the exclusions
                      (decided 2026-12-03: only papers whose LaTeX source is complete and readable):
                        missing_includes  latexpand could not find an \\input/\\include file
                        subfiles          uses \\subfile (subfiles package), which flattening does not expand
                        pdf_wrapper       the body only embeds a PDF (\\includepdf, under 100 prose words)
                        not_english       the first 1,000 words are not English (lingua)
                      An excluded paper has a row with its status and none of the files above.
    missing_includes  include names latexpand could not find
    prose_words       words of the prose without MATHEXPR, CITEREF, XREF (rough: tag.py counts exactly)
    comments          non-empty comments in the body (% lines, comment environments, \\iffalse blocks)
    comment_words     their words
    comment_lines     their non-empty lines: the same for a paragraph hidden with % on each line (10
                      comments) or with \\iffalse or a comment environment (1 comment)
    tikz, tikz_lines  tikzpicture blocks and their lines (also inside figures)
    tikz_inline       \\tikz commands outside tikzpicture (data/tikz/<id>.jsonl has both)
    includegraphics, includestandalone
    math_inline, math_display, math_chars
                      math of the body, floats and front matter included (tables, algorithms and the
                      title have math too), TikZ excluded (its coordinates use $). Counted after macro
                      expansion, so \\R counts as what it stands for.
    macros_defined    the author's macros that were expanded (step 03)
    macro_uses        uses of them in the body, counted before expansion
    prose_math_inline, prose_math_display, prose_cites, prose_refs
                      MATHEXPR, CITEREF and XREF in the prose (data/prose/<id>.txt): what tag.py turns into
                      rates per 1,000 words. Display formulas are those the math step cut out of the prose
                      text (a rare one in a footnote counts too, and is then missing from the inline ones).
    footnotes, footnote_words
                      footnotes of the body prose (\\footnote, \\footnotetext; not in floats or the front
                      matter) and their words without placeholders
An include outside the paper folder (flatten.OutsidePathError) stops the run.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import signal
import tomllib
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import polars as pl

from language_shift.arxiv_source import DATA_DIR, safe_name
from language_shift.flatten import OutsidePathError
from language_shift.latex_math import MATH_TOKEN, replace_math
from language_shift.latex_refs import CITE_TOKEN, REF_TOKEN
from language_shift.latex_text import extract_tikz, to_plain_text
from language_shift.pipeline import COMMENTS_DIR, PROSE_DIR, Step, _plain, keep_body, run
from language_shift.record import read_record

ROOT = DATA_DIR.parents[1]
PAPERS_CSV = ROOT / "sample" / "papers.csv"
TIKZ_DIR = DATA_DIR.parent / "tikz"
MATH_DIR = DATA_DIR.parent / "math"
FOOTNOTES_DIR = DATA_DIR.parent / "footnotes"
ROWS_DIR = DATA_DIR.parent / "features" / "papers"
TABLE = DATA_DIR.parent / "features" / "papers.parquet"
MIN_PROSE_WORDS = tomllib.loads((ROOT / "config.toml").read_text())["min_prose_words"]

_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_PLACEHOLDERS = {"MATHEXPR", "CITEREF", "XREF"}


def parse_paper(paper_dir: Path) -> dict:
    """Parses one paper, writes its files and returns its row."""
    name = paper_dir.name
    try:
        steps = {s.name: s for s in run(paper_dir)}
    except OutsidePathError:
        raise
    except ValueError as e:  # run(): no main file
        if "no main .tex file" not in str(e):
            raise
        return _save_row({"id": name, "status": "no_main"})
    except Exception as e:  # recorded in the row, the run goes on
        return _save_row({"id": name, "status": f"error: {type(e).__name__}: {e}"[:300]})

    if status := _exclusion(steps):
        _remove_outputs(name)
        return _save_row({"id": name, "status": status, "missing_includes": len(steps["flatten"].problems)})

    comments = [c for s in ("comments", "conditionals") for c in steps[s].removed]
    body_comments = [c.text for c in comments if c.part == "body" and c.text.strip()]
    tikz = [t for t in steps["tikz"].removed if t.startswith("\\begin")]
    tikz_inline = len(steps["tikz"].removed) - len(tikz)
    # math of the body with floats and front matter, without TikZ
    _, maths, _ = replace_math(extract_tikz(steps["body"].text)[0])
    defined = [m["name"] for m in steps["macros"].removed]
    raw_body = keep_body(steps["comments"].text)[0]  # before macro expansion
    front_free = steps["front_matter"].text
    footnotes = [{"latex": f, "text": to_plain_text(f)[0]} for f in steps["footnotes"].removed]

    _write_jsonl(COMMENTS_DIR / f"{name}.jsonl", comments)
    _write_jsonl(TIKZ_DIR / f"{name}.jsonl", [{"latex": t} for t in steps["tikz"].removed])
    _write_jsonl(MATH_DIR / f"{name}.jsonl", maths)
    _write_jsonl(FOOTNOTES_DIR / f"{name}.jsonl", footnotes)
    PROSE_DIR.mkdir(parents=True, exist_ok=True)
    (PROSE_DIR / f"{name}.txt").write_text(steps["plain_text"].text, encoding="utf-8")

    return _save_row({
        "id": name,
        "status": "ok",
        "main": steps["flatten"].removed[0]["main"],
        "missing_includes": len(steps["flatten"].problems),
        "prose_words": _words(steps["plain_text"].text),
        **_prose_counts(steps),
        "comments": len(body_comments),
        "comment_words": sum(len(_WORD.findall(c)) for c in body_comments),
        "comment_lines": sum(1 for c in body_comments for line in c.splitlines() if line.strip()),
        "tikz": len(tikz),
        "tikz_lines": sum(t.count("\n") + 1 for t in tikz),
        "tikz_inline": tikz_inline,
        "includegraphics": len(re.findall(r"\\includegraphics(?![a-zA-Z@])", front_free)),
        "includestandalone": len(re.findall(r"\\includestandalone(?![a-zA-Z@])", front_free)),
        "math_inline": sum(m.kind == "inline" for m in maths),
        "math_display": sum(m.kind == "display" for m in maths),
        "math_chars": sum(len(m.latex) for m in maths),
        "macros_defined": len(defined),
        "macro_uses": _count_uses(raw_body, defined),
        "footnotes": len(footnotes),
        "footnote_words": sum(_words(f["text"]) for f in footnotes),
    })


_SUBFILE = re.compile(r"\\subfile(?:include)?\s*\{")
_INCLUDEPDF = re.compile(r"\\includepdf(?![a-zA-Z@])")


def _exclusion(steps: dict) -> str | None:
    """The status of a paper whose source is incomplete or not readable as text, else None."""
    if steps["flatten"].problems:
        return "missing_includes"
    if _SUBFILE.search(steps["comments"].text):  # comments removed: a commented \subfile is fine
        return "subfiles"
    if _INCLUDEPDF.search(steps["body"].text) and _words(steps["plain_text"].text) < 100:
        return "pdf_wrapper"
    if steps["language"].removed[0]["language"] not in ("ENGLISH", ""):  # "": no words, short anyway
        return "not_english"
    return None


def _remove_outputs(name: str) -> None:
    """Files from an earlier parse of a paper that is now excluded."""
    for path in [PROSE_DIR / f"{name}.txt"] + [d / f"{name}.jsonl" for d in (COMMENTS_DIR, TIKZ_DIR, MATH_DIR, FOOTNOTES_DIR)]:
        path.unlink(missing_ok=True)


_EXCLUDED = {"missing_includes", "subfiles", "pdf_wrapper", "not_english", "no_main"}


def usability(row: dict, min_words: int) -> tuple[str, str]:
    """use and use_detail (sample/papers.csv) of a paper from its counts row."""
    status = row["status"]
    if status == "ok":
        words = row["prose_words"]
        return ("yes", "") if words >= min_words else ("short", str(words))
    if status in _EXCLUDED:
        return status, ""
    return "parse_error", status


PARSE_TIMEOUT = 300  # seconds per paper; latexpand alone stops after flatten.TIMEOUT


def _timed_out(signum, frame):
    raise TimeoutError("parsing took too long")


def parse_for_sample(dir_name: str, min_words: int, timeout: int = PARSE_TIMEOUT) -> tuple[str, str]:
    """Parses one downloaded paper for the download (a worker process) and returns its use and use_detail.
    A paper that is not used keeps its counts row but no output files. A paper that takes longer than timeout
    seconds (a regex that backtracks for ever) becomes a parse_error, so it cannot stall this or any later run."""
    previous = signal.signal(signal.SIGALRM, _timed_out)
    signal.alarm(timeout)
    try:
        row = parse_paper(DATA_DIR / "unpacked" / dir_name)  # turns the TimeoutError into an error status
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    use, detail = usability(row, min_words)
    if use != "yes":
        _remove_outputs(dir_name)
    return use, detail


def is_ok(name: str) -> bool:
    """Parsed and not excluded: the paper has prose for the tagger."""
    row = ROWS_DIR / f"{name}.json"
    return row.exists() and json.loads(row.read_text())["status"] == "ok"


def _prose_counts(steps: dict) -> dict:
    """Math, citations and refs of the prose. Inline and display math are the same word there (MATHEXPR), so the
    display formulas come from the math step; the rest of the MATHEXPR words are inline."""
    words = _WORD.findall(steps["plain_text"].text)
    display = sum(m.kind == "display" for m in steps["math"].removed)
    return {"prose_math_inline": words.count(MATH_TOKEN) - display, "prose_math_display": display,
            "prose_cites": words.count(CITE_TOKEN), "prose_refs": words.count(REF_TOKEN)}


def _words(text: str) -> int:
    return sum(w not in _PLACEHOLDERS for w in _WORD.findall(text))


def _count_uses(text: str, names: list[str]) -> int:
    if not names:
        return 0
    pat = re.compile(r"\\(?:%s)(?![a-zA-Z@])" % "|".join(map(re.escape, sorted(names, key=len, reverse=True))))
    return len(pat.findall(text))


def _write_jsonl(path: Path, items: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(_plain(x), ensure_ascii=False) + "\n" for x in items),
                    encoding="utf-8")


def _save_row(row: dict) -> dict:
    ROWS_DIR.mkdir(parents=True, exist_ok=True)
    (ROWS_DIR / f"{row['id']}.json").write_text(json.dumps(row) + "\n", encoding="utf-8")
    return row


PER_FIELD_MONTH = 6  # 4,716 papers (about the 5k decided on 2026-11-26)


def latex_papers(per_field_month: int = PER_FIELD_MONTH) -> pl.DataFrame:
    """The first n LaTeX papers by rank per field-month: field, year, month, subfield, dir (the folder
    name in data/sources/unpacked/, id and version)."""
    with open(PAPERS_CSV, newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["status"] == "latex"]
    papers = pl.DataFrame(rows).select(
        "field", pl.col("year").cast(int), pl.col("month").cast(int), pl.col("rank").cast(int), "subfield",
        pl.struct("id", "version").map_elements(lambda r: safe_name(r["id"], r["version"]),
                                                return_dtype=pl.String).alias("dir"))
    return (papers.sort("rank").group_by("field", "year", "month", maintain_order=True).head(per_field_month)
            .sort("field", "year", "month", "rank").drop("rank"))


def sample_papers() -> pl.DataFrame:
    """The papers of the sample (use = yes in sample/papers.csv), in rank order: field, year, month, subfield,
    dir (the folder name in data/sources/unpacked/)."""
    cols = ["field", "year", "month", "rank", "id", "version", "subfield"]
    rows = [{k: r[k] for k in cols} for r in read_record(PAPERS_CSV) if r["use"] == "yes"]
    papers = pl.DataFrame(rows, schema={k: pl.String for k in cols})
    return (papers.select("field", pl.col("year").cast(int), pl.col("month").cast(int), pl.col("rank").cast(int),
                          "subfield", pl.struct("id", "version").map_elements(
                              lambda r: safe_name(r["id"], r["version"]), return_dtype=pl.String).alias("dir"))
            .sort("field", "year", "month", "rank").drop("rank"))


def write_table(papers: pl.DataFrame) -> pl.DataFrame:
    rows = [json.loads((ROWS_DIR / f"{d}.json").read_text()) for d in papers["dir"]]
    table = papers.join(pl.DataFrame(rows, infer_schema_length=None).rename({"id": "dir"}), on="dir")
    table.write_parquet(TABLE)
    return table


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", help="re-parse these (folder names in data/sources/unpacked, e.g. "
                                           "2508.04926v1); without ids: only write the table of the sample")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    if args.ids:
        print(f"{len(args.ids):,} papers to parse")
        with ProcessPoolExecutor(args.workers) as pool:
            futures = [pool.submit(parse_paper, DATA_DIR / "unpacked" / p) for p in args.ids]
            for f in as_completed(futures):
                try:
                    f.result()
                except BaseException:
                    pool.shutdown(cancel_futures=True)
                    raise
        return
    table = write_table(sample_papers())
    print(f"{TABLE}: {len(table):,} papers")


if __name__ == "__main__":
    main()
