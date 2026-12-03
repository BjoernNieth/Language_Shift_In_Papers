"""The record of the download, sample/papers.csv: every candidate tried, what the download found and whether the
paper is used.

    status      what the download found: latex | pdf_only | no_source | no_tex | error (detail: main files or
                the message)
    use         yes, or why the paper is not used: the download's reason (pdf_only, no_source, no_tex, error)
                or the parse's (short, missing_includes, subfiles, pdf_wrapper, not_english, no_main,
                parse_error);
                empty: LaTeX downloaded, not parsed yet
    use_detail  the parse's detail: the word count for short, the message for parse_error

A record written before the use column existed reads with the download's reasons filled in and empty use for
LaTeX papers, which the download then parses.
"""

from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path

FIELDS = ["field", "year", "month", "rank", "id", "version", "subfield", "status", "detail", "date", "use",
          "use_detail"]
DOWNLOAD_REASONS = {"pdf_only", "no_source", "no_tex", "error"}


def read_record(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = [{k: r.get(k) or "" for k in FIELDS} for r in csv.DictReader(f)]
    for r in rows:
        if not r["use"] and r["status"] in DOWNLOAD_REASONS:
            r["use"] = r["status"]
    return rows


def write_record(path: Path, rows: list[dict]) -> None:
    """Writes the whole record to a temporary file next to it and renames it: an interrupted write leaves the
    old file as it was."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
                                      newline="", encoding="utf-8", delete=False)
    try:
        with tmp:
            writer = csv.DictWriter(tmp, FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp.name, path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
