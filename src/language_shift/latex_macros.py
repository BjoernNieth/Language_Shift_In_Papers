"""Expand the author's own macros, with and without arguments, the way LaTeX does.

    from language_shift.latex_macros import expand_document
    text, skipped = expand_document(flat_text)      # definitions removed, uses expanded

or in parts:
    macros, skipped = find_macros(text)             # {"be": Macro(0, None, "\\begin{equation}"), ...}
    body = expand_macros(remove_definitions(body), macros)

Why: authors write \\be ... \\ee for \\begin{equation} ... \\end{equation} (18% of a first sample of 80
papers), wrap math in macros (\\Line{He}{ii}{4686} -> "He ii $\\lambda$4686") and put notes in macros
(\\fc{...} -> \\textcolor{purple}{François: ...}). Without expansion the math step misses math and the
prose loses or gains text.

Recognised definitions:
    \\newcommand{\\x}[n][default]{...}  (also \\newcommand\\x, \\renewcommand, \\providecommand,
    \\DeclareRobustCommand, starred forms)
    \\def\\x{...}  \\def\\x#1#2{...}
    \\DeclareMathOperator{\\x}{text}  ->  \\operatorname{text}
Not expanded, returned in `skipped` (their definitions are still removed, their uses stay as they are):
    \\def with delimited parameters (\\def\\x#1.{...}), whose argument rules are TeX-specific;
    TeX programming: a name with @, or a body using @ commands or primitives (\\if.., \\csname,
    \\expandafter, \\catcode, \\def, \\let, nested \\newcommand, ...). These are pasted package code
    (xy-pic, epsf, \\renewcommand{\\section}{\\@startsection...}); expanding them loops or turns
    \\section and \\text into internals the later steps don't know. Left alone, the later steps
    handle \\section, and the plain-text step keeps the argument text of unknown commands.
    a macro that uses itself (\\renewcommand{\\Phi}{\\textbf{\\Phi}}).
    Measured 2026-11-25 on 4,287 papers: without this rule 22 papers never stopped expanding and
    137 got stray #1 in their text.

Argument reading follows LaTeX: spaces before an argument are skipped; an argument is a {group} or a
single token (\\abs x -> x, \\abs\\alpha -> \\alpha); an optional first argument is [..] or the default.
After a macro *without* arguments, spaces and one newline become a single space. (TeX drops them, so
"\\etal on" prints "et al.on"; for the tagger, an extra space is harmless and glued words are not.)
\\xspace becomes a space before a word and nothing before punctuation, as the xspace package does.

Expansion repeats until nothing changes. Each round expands the outermost uses, so the rounds needed are
the depth of the definitions plus the nesting of uses in the text (2026-11-30, 2,000 papers: at most 9).
A paper that still changes after MAX_ROUNDS rounds, or whose text grows beyond MAX_GROWTH times its
size (macros that end up using each other, e.g. because we take the last definition everywhere,
unlike TeX), raises MacroExpansionError: parse.py records it as a failed paper. Neither happened in
those 2,000 papers (largest growth 2.0x).
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import partial

MAX_ROUNDS = 50
MAX_GROWTH = 10

_NAME = r"[a-zA-Z@]+"


class MacroExpansionError(Exception):
    """Expansion did not stop: more than MAX_ROUNDS rounds, or the text grew beyond MAX_GROWTH times."""
# TeX Programming macros which are too complex to expand safely
_TEX_PROGRAMMING = re.compile(
    r"\\(if(?!false(?![a-zA-Z])|true(?![a-zA-Z]))[a-zA-Z]*|csname|expandafter|catcode|mathcode|[egx]?def|let|global|advance|setbox"
    r"|futurelet|afterassignment|(?:re)?newcommand|providecommand|newenvironment"
    r"|[a-zA-Z]*@[a-zA-Z@]*)(?![a-zA-Z])")
# Find Xspace commands which are not followed by a letter or @
_XSPACE = re.compile(r"\\xspace(?![a-zA-Z@])\s*(\w)?") 
# Find the start of a macro definition
_DEF_START = re.compile(
    r"\\(?P<kind>(?:renew|provide|new)command|DeclareRobustCommand)\*?\s*"
    rf"(?:\{{\s*\\(?P<n1>{_NAME})\s*\}}|\\(?P<n2>{_NAME}))"
    rf"|\\(?P<kind2>def)\s*\\(?P<n3>{_NAME})(?P<params>[^{{}}\n]{{0,40}}?)(?=\{{)"
    rf"|\\(?P<kind3>DeclareMathOperator)\*?\s*\{{\s*\\(?P<n4>{_NAME})\s*\}}"
)


@dataclass
class Macro:
    nargs: int
    default: str | None 
    body: str



def _skip_ws(text: str, i: int) -> int:
    """Skips spaces/tabs and one newline, never a paragraph break (empty line)."""
    seen_nl = False
    while i < len(text) and text[i] in " \t\n":
        if text[i] == "\n":
            if seen_nl:
                break
            seen_nl = True
        i += 1
    return i


def _group_end(text: str, i: int, open_: str = "{") -> int:
    """i points at "{" or "[": index after the matching "}" / "]", or -1. Skips escaped characters.
    For [..] only a ] outside braces counts, as in LaTeX ([a{]}b] is one optional argument)."""
    depth = 0
    j = i
    while j < len(text):
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if open_ == "{" and depth == 0:
                return j + 1
        elif c == "]" and open_ == "[" and depth == 0:
            return j + 1
        j += 1
    return -1


def _token_end(text: str, i: int) -> int:
    """End of a single-token argument starting at i: a control sequence or one character."""
    if text[i] == "\\":
        j = i + 1
        if j < len(text) and (text[j].isalpha() or text[j] == "@"):
            while j < len(text) and (text[j].isalpha() or text[j] == "@"):
                j += 1
            return j
        return min(j + 1, len(text))
    return i + 1


# ------------------------------------------------------------------ definitions
def _parse_def(text: str, m: re.Match) -> tuple[str, Macro | None, int, str]:
    """(name, macro or None if skipped, end of the whole definition or -1, skip reason)."""
    name = m["n1"] or m["n2"] or m["n3"] or m["n4"]
    i = m.end()
    if m["kind3"]:  # \DeclareMathOperator{\x}{text}
        i = _skip_ws(text, i)
        if i >= len(text) or text[i] != "{" or (end := _group_end(text, i)) < 0:
            return name, None, -1, "unparsable"
        return name, Macro(0, None, "\\operatorname{" + text[i + 1:end - 1] + "}"), end, ""
    if m["kind2"]:  # \def\x<params>{body}
        params = m["params"].strip()
        if i >= len(text) or text[i] != "{" or (end := _group_end(text, i)) < 0:
            return name, None, -1, "unparsable"
        if params and not re.fullmatch(r"(#\d)+", params):
            return name, None, end, f"delimited parameters {params!r}"
        return name, Macro(len(params) // 2, None, text[i + 1:end - 1]), end, ""
    # \newcommand family
    nargs, default = 0, None
    i = _skip_ws(text, i)
    if i < len(text) and text[i] == "[":
        e = _group_end(text, i, "[")
        if e < 0 or not text[i + 1:e - 1].strip().isdigit():
            return name, None, -1, "unparsable"
        nargs = int(text[i + 1:e - 1])
        i = _skip_ws(text, e)
        if i < len(text) and text[i] == "[":
            e = _group_end(text, i, "[")
            if e < 0:
                return name, None, -1, "unparsable"
            default = text[i + 1:e - 1]
            i = _skip_ws(text, e)
    if i >= len(text) or text[i] != "{" or (end := _group_end(text, i)) < 0:
        return name, None, -1, "unparsable"
    return name, Macro(nargs, default, text[i + 1:end - 1]), end, ""


def find_macros(text: str) -> tuple[dict[str, Macro], list[tuple[str, str]]]:
    """All macro definitions in text (give preamble + body). Later definitions win.
    Returns (macros, skipped) with skipped = [(name, reason)]."""
    macros: dict[str, Macro] = {}
    skipped: list[tuple[str, str]] = []
    # Scan for LaTex macro definition
    for m in _DEF_START.finditer(text):
        name, macro, _, reason = _parse_def(text, m)

        # Skip macros that change tex behavhior as they are too complex for simple expansion
        if macro is not None and ("@" in name or _TEX_PROGRAMMING.search(macro.body)):
            hit = "@ in the name" if "@" in name else "\\" + _TEX_PROGRAMMING.search(macro.body)[1]
            macro, reason = None, f"TeX programming ({hit})"
        # Skip recursive expansion loops 
        elif macro is not None and re.search(r"\\" + re.escape(name) + r"(?![a-zA-Z@])", macro.body):
            macro, reason = None, "uses itself"  # \\Phi -> \\textbf{\\Phi} would never stop
        # Skip empty macro definitions
        if macro is None:
            skipped.append((name, reason))
        # Else, add the macro to the dictionary of macros
        else:
            macros[name] = macro
    return macros, skipped


def remove_definitions(text: str, names: Collection[str] | None = None) -> str:
    """Removes the definitions themselves, so their bodies (with #1 etc.) don't end up in the text.
    Only those of `names` if given."""
    out, i = [], 0
    for m in _DEF_START.finditer(text):
        if m.start() < i:
            continue
        name, _, end, _ = _parse_def(text, m)
        if end > 0 and (names is None or name in names):
            out.append(text[i:m.start()])
            # A definition on its own line takes its newline with it; otherwise an empty line
            # (a paragraph break) would be left behind.
            if m.start() == 0 or text[m.start() - 1] == "\n":
                end = re.compile(r"[ \t]*\n?").match(text, end).end()
            i = end
    out.append(text[i:])
    return "".join(out)


# ------------------------------------------------------------------ expansion
_PARAM = re.compile(r"##|#[1-9]")


def _param_value(m: re.Match, args: list[str]) -> str:
    """##  -> #, #k -> the k-th argument (left as it is if there is no k-th)."""
    if m[0] == "##":
        return "#"
    k = int(m[0][1]) - 1
    return args[k] if k < len(args) else m[0]


def _substitute(body: str, args: list[str]) -> str:
    return _PARAM.sub(partial(_param_value, args=args), body)


def _with_separator(body: str) -> str:
    """A result ending in a command name (\\alpha) needs a space, or it would merge with the next
    letters (\\alphax)."""
    return body + " " if re.search(rf"\\{_NAME}$", body) else body


def _read_args(text: str, j: int, mac: Macro) -> tuple[list[str], int] | None:
    """Reads mac.nargs arguments starting at j. None if they are not all there."""
    args: list[str] = []
    for k in range(mac.nargs):
        j = _skip_ws(text, j)
        if k == 0 and mac.default is not None:
            if j < len(text) and text[j] == "[" and (e := _group_end(text, j, "[")) > 0:
                args.append(text[j + 1:e - 1])
                j = e
            else:
                args.append(mac.default)
            continue
        if j >= len(text) or text[j] == "}" or text[j] == "\n":
            return None
        if text[j] == "{":
            e = _group_end(text, j)
            if e < 0:
                return None
            args.append(text[j + 1:e - 1])
        else:
            e = _token_end(text, j)
            args.append(text[j:e])
        j = e
    return args, j


def _expand_once(text: str, macros: dict[str, Macro], pat: re.Pattern) -> str:
    out, i = [], 0
    for m in pat.finditer(text):
        if m.start() < i:
            continue
        mac = macros[m[1]]
        if mac.nargs == 0:
            out.append(text[i:m.start()])
            i = _skip_ws(text, m.end())
            spaced = i > m.end() and not mac.body[-1:].isspace()
            out.append(mac.body + " " if spaced else _with_separator(mac.body))
            continue
        read = _read_args(text, m.end(), mac)
        if read is None:  # not enough arguments: leave this use as it is
            continue
        args, j = read
        out.append(text[i:m.start()])
        out.append(_with_separator(_substitute(mac.body, args)))
        i = j
    out.append(text[i:])
    return "".join(out)


def expand_macros(text: str, macros: dict[str, Macro]) -> str:
    if macros:
        names = sorted(macros, key=len, reverse=True)
        pat = re.compile(r"\\(" + "|".join(map(re.escape, names)) + r")(?![a-zA-Z@])")
        limit = MAX_GROWTH * max(len(text), 1000)
        for rounds in range(1, MAX_ROUNDS + 1):
            new = _expand_once(text, macros, pat)
            if new == text:
                break
            if len(new) > limit:
                raise MacroExpansionError(f"macro expansion: text grew over {MAX_GROWTH}x in round {rounds}")
            text = new
        else:
            raise MacroExpansionError(f"macro expansion: still changing after {MAX_ROUNDS} rounds")
    return _XSPACE.sub(lambda m: " " + m[1] if m[1] else "", text)


def expand_document(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Find all definitions in text, remove them and expand all uses. Text should have no comments."""
    macros, skipped = find_macros(text)
    return expand_macros(remove_definitions(text), macros), skipped
