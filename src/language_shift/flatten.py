"""Find the main file of a LaTeX project and flatten it into one file with latexpand (TeX Live),
keeping `%` comments.

    main, text, missing = find_main_tex(root)   # or: text, missing = flatten(root, Path("main.tex"))

Main file: among the files with an uncommented \\documentclass (or \\documentstyle) and
\\begin{document}, the one 00README.json marks as toplevel, else the longest after flattening, where files named
as supplements (main_SM.tex, supp.tex, rebuttal.tex) only count if nothing else is left.
Candidates latexpand cannot flatten are skipped. AMS-TeX
(\\documentstyle{amsppt}) and plain TeX have no \\begin{document}, so they have no main file.

Steps:
1. Stop the run (OutsidePathError) if any file \\inputs a path outside the paper folder that exists
   (latexpand would read it). One that does not exist is only reported as missing.
2. Expand the author's \\input wrappers, e.g. \\newcommand{\\sec}[1]{\\input{sections/#1}}, in the
   main file. latexpand does not see through them.
3. Run latexpand. It inlines \\input, \\include and \\import, skips commented-out ones and honours
   \\endinput. It does not handle \\subfile; those stay as they are.
All other macros are expanded later, on the flat text (latex_macros.expand_document).
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from language_shift.latex_macros import expand_macros, find_macros, remove_definitions

TIMEOUT = 60  # seconds; latexpand recurses forever on a file that inputs itself

_INCLUDES_A_FILE = re.compile(r"\\(?:input|include|subfile)(?![a-zA-Z@])")
# The path in an uncommented \input{/abs/path} or \input{../x} (also \include, \import, \subimport)
_OUTSIDE = re.compile(
    r"(?m)^[^%\n]*\\(?:input|include|import|subimport)\*?\s*\{\s*((?:/|(?:[^{}]*/)?\.\./)[^{}]*)\}")
_NOT_FOUND = re.compile(r"Could not find file \[(.*)\]")
_DOCCLASS = re.compile(r"^[^%\n]*\\document(?:class|style)\b", re.M)
_BEGIN_DOC = re.compile(r"^[^%\n]*\\begin\s*\{document\}", re.M)


class FlattenError(Exception):
    """This candidate cannot be flattened (latexpand failed or timed out): find_main_tex skips it."""


class OutsidePathError(Exception):
    """A file includes an existing file outside the paper folder. Never caught: the run stops."""


def find_main_tex(root: Path) -> tuple[Path | None, str, list[str]]:
    """Returns (main file, its flat text, include names not found), or (None, "", [])."""
    candidates = sorted(p.relative_to(root) for p in tex_files(root) if is_main(read_tex(p)))
    top = _readme_toplevel(root)
    if top in candidates:
        candidates = [top]
    candidates = [c for c in candidates if not is_supplement(c)] or candidates
    best = (None, "", [])
    for rel in candidates:
        try:
            text, missing = flatten(root, rel)
        except FlattenError:  # skip this candidate
            continue
        if len(text) > len(best[1]):  # a short main.tex that \\inputs its sections beats a figure
            best = (rel, text, missing)
    return best


def is_supplement(path: Path) -> bool:
    """main_SM.tex, supp.tex, SupplementaryMaterial.tex, ...-support.tex, rebuttal.tex: these can be
    longer than the paper, so they lose to any other candidate."""
    words = re.split(r"[\W_]+", path.stem.lower())
    return any(w.startswith("suppl") or w in {"supp", "sup", "sm", "si", "support", "rebuttal", "response"}
               for w in words)


def is_main(text: str) -> bool:
    return bool(_DOCCLASS.search(text) and _BEGIN_DOC.search(text))


def flatten(root: Path, main: Path) -> tuple[str, list[str]]:
    """Returns the flat text of root/main and the include names latexpand could not find."""
    for f in tex_files(root):
        for path in _OUTSIDE.findall(read_tex(f)):
            target = (root / main).parent / path.strip()
            if target.exists() or target.with_name(target.name + ".tex").exists():
                raise OutsidePathError(f"{f}: includes {path}, which exists outside the paper folder")

    # latexpand reads only files, so the prepared main file goes next to the original, in the
    # original's encoding (included files may share it).
    data = (root / main).read_bytes()
    prepared = (root / main).with_name(".flatten-main.tex")
    prepared.write_bytes(expand_input_wrappers(decode(data)).encode(encoding(data)))
    try:
        r = subprocess.run(["latexpand", "--keep-comments", prepared.name], cwd=prepared.parent,
                           capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise FlattenError("latexpand timed out (a file that inputs itself?)") from None
    finally:
        prepared.unlink()
    if r.returncode != 0:
        raise FlattenError(f"latexpand failed: {decode(r.stderr).strip()}")
    missing = [n for n in _NOT_FOUND.findall(decode(r.stderr)) if "#" not in n]  # "#": inside a macro
    return decode(r.stdout), missing


def expand_input_wrappers(text: str) -> str:
    """Replaces calls of macros that \\input a file by that \\input, and drops their definitions."""
    macros, _ = find_macros(text)
    wrappers = {name: m for name, m in macros.items() if _INCLUDES_A_FILE.search(m.body)}
    return expand_macros(remove_definitions(text, wrappers), wrappers)


# ------------------------------------------------------------------ files
def tex_files(root: Path) -> list[Path]:
    """All .tex files under root, any case (.TEX, .TeX occur)."""
    return [p for p in root.rglob("*") if p.suffix.lower() == ".tex" and p.is_file()]


def read_tex(path: Path) -> str:
    return decode(path.read_bytes())


def decode(data: bytes) -> str:
    return data.decode(encoding(data))


def encoding(data: bytes) -> str:
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "latin-1"  # common in pre-2010 sources


def _readme_toplevel(root: Path) -> Path | None:
    """The file 00README.json marks as "toplevel" (https://info.arxiv.org/help/00README.html)."""
    try:
        sources = json.loads((root / "00README.json").read_text(encoding="utf-8")).get("sources", [])
    except (OSError, ValueError, AttributeError):
        return None
    for s in sources:
        if isinstance(s, dict) and s.get("usage") == "toplevel":
            return Path(s.get("filename", ""))
    return None
