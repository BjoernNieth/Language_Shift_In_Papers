"""Remove everything LaTeX never typesets as comment-like text, and keep it for the comment scan.

    text, comments, problems = remove_comments(flat_text)   # step 02, whole file
    body, hidden, problems = remove_conditionals(body)      # step 05, after macro expansion

remove_comments runs first, on the whole flattened file: a commented-out %\\begin{document} must not
be taken for the real one. remove_conditionals runs after macro expansion: authors hide text with
macros like \\newcommand{\\hide}[1]{\\iffalse #1\\fi}; removing \\iffalse before expansion would empty
the definition and let the hidden text into the prose.

Removed and collected (`Comment.kind`):
  "line"     % comments, as TeX does: from % to the end of the line, including the newline
             ("foo%\\nbar" -> "foobar"). \\% is a percent sign, and so is % inside verbatim,
             lstlisting and minted (code). A line that is only a comment vanishes.
  "env"      \\begin{comment} ... \\end{comment}, and every environment declared with
             \\excludecomment{name}. As in the comment package, the rest of the \\begin line and of
             the \\end line are dropped too.
  "iffalse"  \\iffalse ... \\fi (the \\else branch, if any, stays), and the \\else branch of
             \\iftrue ... \\else ... \\fi. Nested conditionals inside are counted, so their \\fi
             doesn't end the block early.
`Comment.part` says where it stood: "preamble", "body", "appendix" (from \\appendix on) or
"after_end" (after \\end{document}). The comment feature uses the body comments.
Problems (unclosed environments or conditionals) are reported; the text from there on stays.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_COMMENT = re.compile(r"(?<!\\)(?:\\\\)*%")  # first % not escaped as \%
_EXCLUDE_DECL = re.compile(r"\\excludecomment\s*\{\s*([a-zA-Z*]+)\s*\}")
_VERBATIM = re.compile(r"\\begin\s*\{(verbatim\*?|Verbatim\*?|lstlisting|minted)\}")
_BEGIN_DOC = re.compile(r"\\begin\s*\{document\}")
_END_DOC = re.compile(r"\\end\s*\{document\}")
APPENDIX = re.compile(r"\\appendix(?![a-zA-Z@])|\\begin\s*\{appendix|\\begin\s*\{appendices\}")
# Conditionals that need a \fi. \ifthenelse is a macro with arguments, not a TeX conditional, and
# \newif\ifx only declares one.
_COND = re.compile(r"(?<!\\newif)\\(if(?!thenelse\b)[a-zA-Z@]*|fi|else)(?![a-zA-Z@])")
_START = re.compile(r"\\(iffalse|iftrue)(?![a-zA-Z@])")


@dataclass
class Comment:
    kind: str  # "line" | "env" | "iffalse"
    text: str
    line: int  # line number (1-based) in the text where it started
    part: str = "body"  # "preamble" | "body" | "appendix" | "after_end"


@dataclass
class Problem:
    message: str
    line: int


def remove_comments(text: str) -> tuple[str, list[Comment], list[Problem]]:
    """% comments and comment environments (kinds "line", "env"), line by line."""
    envs = sorted({"comment"} | set(_EXCLUDE_DECL.findall(text)))
    hidden_env = re.compile(r"\\begin\s*\{(" + "|".join(map(re.escape, envs)) + r")\}")
    out, comments, problems = [], [], []
    lines = text.splitlines(keepends=True)
    part, verbatim_end, k = "preamble", None, 0
    while k < len(lines):
        line = lines[k]
        k += 1
        if verbatim_end:  # inside verbatim: % is a character
            if verbatim_end.search(line):
                verbatim_end = None
            out.append(line)
            continue
        m = _COMMENT.search(line)
        code = line[: m.end() - 1] if m else line
        part = _part_after(code, part)

        if v := _VERBATIM.search(code):
            if not re.search(r"\\end\s*\{" + re.escape(v[1]) + r"\}", line[v.end():]):
                verbatim_end = re.compile(r"\\end\s*\{" + re.escape(v[1]) + r"\}")
            out.append(line)
        elif b := hidden_env.search(code):
            end = re.compile(r"\\end\s*\{" + re.escape(b[1]) + r"\}")
            close = next((j for j in range(k, len(lines)) if end.search(lines[j])), None)
            if close is None:
                problems.append(Problem(f"no \\end{{{b[1]}}}", k))
                out.append(line)
            else:
                comments.append(Comment("env", "".join(lines[k:close]), k, part))
                out.append(code[: b.start()])
                k = close + 1
        elif m:
            comments.append(Comment("line", line[m.end():].rstrip("\r\n"), k, part))
            out.append(code)
        else:
            out.append(line)
    return "".join(out), comments, problems


def _part_after(code: str, part: str) -> str:
    """The part of the document after this line of code, given the part before it."""
    if part == "preamble" and _BEGIN_DOC.search(code):
        part = "body"
    if part == "body" and APPENDIX.search(code):
        part = "appendix"
    if part != "preamble" and _END_DOC.search(code):
        part = "after_end"
    return part


def remove_conditionals(text: str) -> tuple[str, list[Comment], list[Problem]]:
    """\\iffalse ... \\fi and the \\else branch of \\iftrue (kind "iffalse"). Runs on the body, so
    part is "body" or "appendix". Line numbers refer to the text after earlier blocks were removed."""
    comments, problems = [], []
    pos = 0
    while (s := _START.search(text, pos)) is not None:
        line = text.count("\n", 0, s.start()) + 1
        depth, else_at, fi = 0, None, None
        for c in _COND.finditer(text, s.end()):
            if c[1] == "fi":
                if depth == 0:
                    fi = c
                    break
                depth -= 1
            elif c[1] == "else":
                if depth == 0 and else_at is None:
                    else_at = c
            else:
                depth += 1
        if fi is None:
            problems.append(Problem(f"no \\fi for \\{s[1]}", line))
            pos = s.end()
            continue
        first = text[s.end(): else_at.start() if else_at else fi.start()]
        second = text[else_at.end(): fi.start()] if else_at else ""
        dead, live = (first, second) if s[1] == "iffalse" else (second, first)
        if dead.strip():
            part = "appendix" if APPENDIX.search(text, 0, s.start()) else "body"
            comments.append(Comment("iffalse", dead, line, part))
        text = text[: s.start()] + live + text[fi.end():]
        pos = s.start()  # the live part is scanned again (it may contain more \iffalse)
    return text, comments, problems
