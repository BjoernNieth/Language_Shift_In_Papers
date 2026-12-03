from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from language_shift.latex_comments import BEGIN_DOC
from language_shift.latex_macros import expand_macros, find_macros, remove_definitions

TIMEOUT = 60  # seconds; latexpand recurses forever on a file that inputs itself

_INCLUDES_A_FILE = re.compile(r"\\(?:input|include|subfile)(?![a-zA-Z@])")
_INCLUDE_ARG = re.compile(r"\\(?:input|include|subfile)\s*\{([^{}]*)\}")  # the path of an include
# An uncommented \input{/abs/path} or \input{../x} (also \include), or \import{../dir/}{file} (also
# \subimport): groups command, path, and the file of \import/\subimport
_OUTSIDE = re.compile(
    r"(?m)^[^%\n]*\\(input|include|import|subimport)\*?\s*\{\s*((?:/|(?:[^{}]*/)?\.\./)[^{}]*)\}"
    r"(?:\s*\{([^{}]*)\})?")
_NOT_FOUND = re.compile(r"Could not find file \[(.*)\]")
_DOCCLASS = re.compile(r"^[^%\n]*\\document(?:class|style)\b", re.M)
_BEGIN_DOC = re.compile(r"^[^%\n]*" + BEGIN_DOC.pattern, re.M)  # not after a % (raw source)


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
        # Check that no import references a file outside the paper folder which exists
        for command, path, file in _OUTSIDE.findall(read_tex(f)):
            # \subimport paths are relative to the file that contains it, all others to the main file
            base = f.parent if command == "subimport" else (root / main).parent
            if command not in ("import", "subimport"):
                file = ""
            target = (base / path.strip() / file.strip()).resolve()
            # ../preamble from figures/fig.tex can still be inside the paper folder: that is fine
            if root.resolve() in target.parents:
                continue
            # If such a file exists stop the program
            if target.is_file() or target.with_name(target.name + ".tex").is_file():
                raise OutsidePathError(f"{f}: includes {path}, which exists outside the paper folder")

    # Read the main file 
    data = (root / main).read_bytes()
    # Create a flattened version of the main file
    prepared = (root / main).with_name(".flatten-main.tex")
    text = strip_include_extension(expand_input_wrappers(decode(data)))
    prepared.write_bytes(text.encode(encoding(data)))
    try:
        # Call latexpand to flatten the main file into a single file
        r = subprocess.run(["latexpand", "--keep-comments", prepared.name], cwd=prepared.parent,
                           capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise FlattenError("latexpand timed out (a file that inputs itself?)") from None
    finally:
        prepared.unlink()
    if r.returncode != 0:
        raise FlattenError(f"latexpand failed: {decode(r.stderr).strip()}")
    # Catch all errors where latexpand could not find a file
    missing = [n for n in _NOT_FOUND.findall(decode(r.stderr)) if "#" not in n]  # "#": inside a macro
    return decode(r.stdout), missing


def expand_input_wrappers(text: str) -> str:
    """ Replace all macro definitions which include a file, and macros used in an include path
    (\\input{\\folder/intro}): latexpand would skip that include without a warning """
    macros, _ = find_macros(text)
    in_paths = {name for arg in _INCLUDE_ARG.findall(text) for name in re.findall(r"\\([a-zA-Z]+)", arg)}
    # Get all macros which have an input call
    wrappers = {name: m for name, m in macros.items()
                if _INCLUDES_A_FILE.search(m.body) or (name in in_paths and m.nargs == 0)}
    # Expand all macros which include a file and remove their definitions
    return expand_macros(remove_definitions(text, wrappers), wrappers)


_INCLUDE_TEX = re.compile(r"\\include\s*\{\s*([^{}]*?)\.tex\s*\}")


def strip_include_extension(text: str) -> str:
    """\\include{sec.tex} -> \\include{sec}: LaTeX accepts both, latexpand adds .tex and would look
    for sec.tex.tex."""
    return _INCLUDE_TEX.sub(r"\\include{\1}", text)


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
