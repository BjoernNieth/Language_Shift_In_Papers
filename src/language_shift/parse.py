"""Parse every downloaded LaTeX paper: prose for the tagger, and one row of counts per paper.

    uv run python -m language_shift.parse                # the first 76 LaTeX papers (by rank) per field-year
    uv run python -m language_shift.parse --per-field-year 200
    uv run python -m language_shift.parse 2508.04926v1   # only these (parses again)

76 per field-year are 66 x 76 = 5,016 papers. The download ranks papers at random within each field-year,
so the first n by rank are a random sample of it. Papers already parsed are skipped.

Per paper (<id> as in data/sources/unpacked/):
    data/prose/<id>.txt          the text for tag.py (pipeline step 15)
    data/comments/<id>.jsonl     every comment with its part (preamble, body, appendix, after_end)
    data/tikz/<id>.jsonl         the tikzpicture blocks of the body
    data/math/<id>.jsonl         the math of the body
    data/features/papers/<id>.json   the counts below
At the end the rows of the sample are collected in data/features/papers.parquet, with field, year
and subfield from sample/papers.csv.

"Body" is always the text from \\begin{document} to \\appendix (or \\end{document}). Counts:
    status            ok | no_main (no LaTeX main file) | error: <message>
    missing_includes  include names latexpand could not find
    prose_words       words of the prose without MATHEXPR, CITEREF, XREF (rough: tag.py counts exactly)
    comments          non-empty comments in the body (% lines, comment environments, \\iffalse blocks)
    comment_words     their words
    tikz, tikz_lines  tikzpicture blocks and their lines (also inside figures)
    tikz_inline       \\tikz commands outside tikzpicture (data/tikz/<id>.jsonl has both)
    includegraphics, includestandalone
    math_inline, math_display, math_chars
                      math of the body, floats and front matter included (tables, algorithms and the
                      title have math too), TikZ excluded (its coordinates use $). Counted after macro
                      expansion, so \\R counts as what it stands for.
    macros_defined    the author's macros that were expanded (step 03)
    macro_uses        uses of them in the body, counted before expansion
An include outside the paper folder (flatten.OutsidePathError) stops the run.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import polars as pl

from language_shift.arxiv_source import DATA_DIR, safe_name
from language_shift.flatten import OutsidePathError
from language_shift.latex_comments import APPENDIX
from language_shift.latex_math import replace_math
from language_shift.latex_text import extract_tikz
from language_shift.pipeline import COMMENTS_DIR, PROSE_DIR, Step, _plain, keep_body, run

ROOT = DATA_DIR.parents[1]
PAPERS_CSV = ROOT / "sample" / "papers.csv"
TIKZ_DIR = DATA_DIR.parent / "tikz"
MATH_DIR = DATA_DIR.parent / "math"
ROWS_DIR = DATA_DIR.parent / "features" / "papers"
TABLE = DATA_DIR.parent / "features" / "papers.parquet"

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

    comments = [c for s in ("comments", "conditionals") for c in steps[s].removed]
    body_comments = [c.text for c in comments if c.part == "body" and c.text.strip()]
    tikz = [t for t in steps["tikz"].removed if t.startswith("\\begin")]
    tikz_inline = len(steps["tikz"].removed) - len(tikz)
    # math of the body with floats and front matter, without TikZ
    _, maths, _ = replace_math(extract_tikz(steps["appendix"].text)[0])
    defined = [m["name"] for m in steps["macros"].removed]
    raw_body = _body(steps["comments"].text)  # before macro expansion
    front_free = steps["front_matter"].text

    _write_jsonl(COMMENTS_DIR / f"{name}.jsonl", comments)
    _write_jsonl(TIKZ_DIR / f"{name}.jsonl", [{"latex": t} for t in steps["tikz"].removed])
    _write_jsonl(MATH_DIR / f"{name}.jsonl", maths)
    PROSE_DIR.mkdir(parents=True, exist_ok=True)
    (PROSE_DIR / f"{name}.txt").write_text(steps["plain_text"].text, encoding="utf-8")

    return _save_row({
        "id": name,
        "status": "ok",
        "main": steps["flatten"].removed[0]["main"],
        "missing_includes": len(steps["flatten"].problems),
        "prose_words": sum(w not in _PLACEHOLDERS for w in _WORD.findall(steps["plain_text"].text)),
        "comments": len(body_comments),
        "comment_words": sum(len(_WORD.findall(c)) for c in body_comments),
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
    })


def _body(text: str) -> str:
    body = keep_body(text)[0]
    m = APPENDIX.search(body)
    return body[:m.start()] if m else body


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


def latex_papers(per_field_year: int) -> pl.DataFrame:
    """The first n LaTeX papers by rank per field-year: field, year, subfield, dir (the folder name in
    data/sources/unpacked/)."""
    with open(PAPERS_CSV, newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["status"] == "latex"]
    papers = pl.DataFrame(rows).select(
        "field", pl.col("year").cast(int), pl.col("rank").cast(int), "subfield",
        pl.col("id").map_elements(lambda i: safe_name(i, "v1"), return_dtype=pl.String).alias("dir"))
    return (papers.sort("rank").group_by("field", "year", maintain_order=True).head(per_field_year)
            .sort("field", "year", "rank").drop("rank"))


def write_table(papers: pl.DataFrame) -> pl.DataFrame:
    rows = [json.loads((ROWS_DIR / f"{d}.json").read_text()) for d in papers["dir"]]
    table = papers.join(pl.DataFrame(rows, infer_schema_length=None).rename({"id": "dir"}), on="dir")
    table.write_parquet(TABLE)
    return table


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", help="folder names in data/sources/unpacked, e.g. 2508.04926v1")
    ap.add_argument("--per-field-year", type=int, default=76)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    papers = latex_papers(args.per_field_year)
    todo = args.ids or [p for p in papers["dir"] if not (ROWS_DIR / f"{p}.json").exists()]
    print(f"{len(todo):,} papers to parse")
    with ProcessPoolExecutor(args.workers) as pool:
        futures = [pool.submit(parse_paper, DATA_DIR / "unpacked" / p) for p in todo]
        for i, f in enumerate(as_completed(futures), 1):
            try:
                f.result()
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
            if i % 1000 == 0:
                print(f"  {i:,} done", flush=True)
    if args.ids:
        return
    table = write_table(papers)
    print(f"{TABLE}: {len(table):,} papers")
    print(table.group_by(pl.col("status").str.slice(0, 40)).len().sort("len", descending=True))


if __name__ == "__main__":
    main()
