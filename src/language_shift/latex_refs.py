"""Citations, cross-references, labels and the bibliography.

    from language_shift.latex_refs import replace_refs
    text, refs, problems = replace_refs(body)

"as shown by \\citet{smith20} in Figure~\\ref{fig:a}"  ->  "as shown by CITEREF in Figure~XREF"

Run after macro expansion (\\figref{x} may expand to Figure~\\ref{x}) and after the math step (a \\ref
inside an equation stays part of the stored math).

  citations   -> CITE_TOKEN   \\cite, \\citep, \\citet, \\parencite, \\textcite, ... (CITE_COMMANDS)
  references  -> REF_TOKEN    \\ref, \\eqref, \\autoref, \\cref, ... (REF_COMMANDS)
  removed     -> nothing      \\label, \\nocite, \\bibliography, \\bibliographystyle,
                              \\printbibliography, \\addbibresource, thebibliography environment
One placeholder per command, however many keys it has (\\cite{a,b,c} is one bracket in the text).
Optional arguments ([see][p.~5]) go with the command. Starred forms are included.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from language_shift.latex_macros import _group_end, _skip_ws

CITE_TOKEN = "CITEREF"
REF_TOKEN = "XREF"

CITE_COMMANDS = [
    "cite", "citep", "citet", "citealp", "citealt", "citeauthor", "citeyear", "citeyearpar",
    "citenum", "citetext", "shortcite", "parencite", "textcite", "autocite", "footcite",
    "smartcite", "supercite", "fullcite", "Cite", "Citep", "Citet", "Citealp", "Citealt",
    "Citeauthor", "Parencite", "Textcite", "Autocite",
    "onlinecite", "citeN", "citeA", "citeNP", "citeyearNP", "citeasnoun", "citealias",
    "citepalias", "citetalias",                                    # REVTeX, ACM, apacite, natbib
    "cites", "parencites", "textcites", "autocites", "footcites",  # biblatex: several {keys}
]
MULTI_CITE = {"cites", "parencites", "textcites", "autocites", "footcites"}
REF_COMMANDS = [
    "ref", "eqref", "autoref", "Autoref", "cref", "Cref", "crefrange", "Crefrange", "pageref",
    "nameref", "vref", "Vref", "subref", "labelcref", "cpageref", "Cpageref",
    "eref", "Eref", "fref", "Fref", "sref", "Sref", "tref", "Tref",  # IOP journal classes
]
# footnote marks in title/author blocks (elsarticle, IEEEtran)
REMOVE_COMMANDS = ["label", "nocite", "bibliography", "bibliographystyle", "addbibresource",
                   "tnoteref", "fnref", "corref", "IEEEauthorrefmark"]
REMOVE_NO_ARG = ["printbibliography"]

_ALL = sorted(CITE_COMMANDS + REF_COMMANDS + REMOVE_COMMANDS + REMOVE_NO_ARG, key=len, reverse=True)
# Regex to catch all cite and ref commands
_CMD = re.compile(r"\\(" + "|".join(_ALL) + r")(?![a-zA-Z@])(\*?)")
_BIB_ENV = re.compile(r"\\begin\s*\{thebibliography\}.*?\\end\s*\{thebibliography\}", re.S)


@dataclass
class Ref:
    kind: str     # "cite" | "ref" | "removed"
    command: str  # e.g. "citep", "label"
    keys: str     # the mandatory argument, e.g. "smith20,jones21"
    start: int    # offset in the text passed in (after the bibliography was cut)


@dataclass
class Problem:
    message: str
    start: int


def _cut_bibliography(text: str, refs: list[Ref]) -> str:
    """Removes every thebibliography environment and records it in refs."""
    refs.extend(Ref("removed", "thebibliography", "", m.start()) for m in _BIB_ENV.finditer(text))
    return _BIB_ENV.sub("", text)


_REST_OF_LINE = re.compile(r"[ \t]*\n?")


def _own_line_end(text: str, start: int, end: int) -> int:
    """A removed command alone on its line takes the newline with it, so no empty line
    (= paragraph break) is left behind."""
    line_start = text.rfind("\n", 0, start) + 1
    if text[line_start:start].strip():
        return end
    return _REST_OF_LINE.match(text, end).end()


def replace_refs(text: str) -> tuple[str, list[Ref], list[Problem]]:
    """ Replace citation and references in the text """
    refs: list[Ref] = []
    problems: list[Problem] = []
    text = _cut_bibliography(text, refs)

    out: list[str] = []
    i = 0
    # Find ref commands in the text
    for m in _CMD.finditer(text):
        # Skip matches that are something like \cite[See also \ref{...}]{...}
        if m.start() < i:
            continue
        # Get name of cite\ref command
        name = m[1]
        j = m.end()
        # Parse all optional characters in []
        while (k := _skip_ws(text, j)) < len(text) and text[k] == "[":  
            # Make sure [] inside {} are correctly handled
            e = _group_end(text, k, "[")
            if e < 0:
                break
            j = e
        # \printbibliography has no additional arguments
        if name in REMOVE_NO_ARG:
            refs.append(Ref("removed", name, "", m.start()))
            out.append(text[i:m.start()])
            i = _own_line_end(text, m.start(), j)
            continue
        j = _skip_ws(text, j)
        # There was a problem parsing something
        if j >= len(text) or text[j] != "{" or (e := _group_end(text, j)) < 0:
            problems.append(Problem(f"\\{name} without {{argument}}", m.start()))
            continue
        # Handle commands with multiple arguments
        keys = text[j + 1:e - 1].strip()
        if name in MULTI_CITE:  # \cites[pre][post]{a}[pre][post]{b}: read all groups
            while True:
                k = _skip_ws(text, e)
                while k < len(text) and text[k] == "[" and (ke := _group_end(text, k, "[")) > 0:
                    k = _skip_ws(text, ke)
                if k >= len(text) or text[k] != "{" or (ke := _group_end(text, k)) < 0:
                    break
                keys += "," + text[k + 1:ke - 1].strip()
                e = ke
        # Log replaced commands and placeholders
        if name in CITE_COMMANDS:
            kind, repl = "cite", CITE_TOKEN
        elif name in REF_COMMANDS:
            kind, repl = "ref", REF_TOKEN
        else:
            kind, repl = "removed", ""
        refs.append(Ref(kind, name, keys, m.start()))
        out.append(text[i:m.start()])
        out.append(repl)
        i = _own_line_end(text, m.start(), e) if kind == "removed" else e
    out.append(text[i:])
    return "".join(out), refs, problems
