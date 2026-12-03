"""Remove everything LaTeX never typesets as comment-like text, and keep it for the comment scan.

    text, comments, problems = remove_comments(flat_text)              # step 02, whole file
    text, hidden, problems = remove_comments(expanded_text)            # step 04, after macro expansion

The first run is on the whole flattened file: a commented-out %\\begin{document} must not be taken for
the real one. It also takes out the \\iffalse blocks written as such in the source, with their text as
written: TeX skips them whole, % comments inside included, so these are one comment, not one per %. It
leaves an \\iffalse alone when it is part of a definition (\\newcommand, \\def, \\let on its line, or #1
inside the block): removing it there would empty the definition and let the hidden text into the prose.
The second run, on the whole text after macro expansion (before the body is cut, so an \\appendix
hidden this way doesn't count), catches what only appears there: authors hide text
with macros like \\newcommand{\\hide}[1]{\\iffalse #1\\fi}. % comments are gone by then, so it finds only
such blocks (and a comment environment a macro expands to).

Removed and collected (`Comment.kind`):
  "line"     % comments, as TeX does: from % to the end of the line, including the newline
             ("foo%\\nbar" -> "foobar"). \\% is a percent sign, and so is % inside verbatim,
             lstlisting and minted (code). A line that is only a comment vanishes.
  "env"      \\begin{comment} ... \\end{comment}, and every environment declared with
             \\excludecomment{name}. As in the comment package, the rest of the \\begin line and of
             the \\end line are dropped too. The plain TeX form \\comment ... \\endcomment (\\name ...
             \\endname) counts as well, but only with an \\endname on a later line and not in a
             definition: many authors define a \\comment{..} macro of their own.
  "iffalse"  \\iffalse ... \\fi (the \\else branch, if any, stays), and the \\else branch of
             \\iftrue ... \\else ... \\fi. Nested conditionals inside are counted, so their \\fi
             doesn't end the block early.
`Comment.part` says where it stood: "preamble", "body", "appendix" (from \\appendix on) or
"after_end" (after \\end{document}). `Comment.marker` is what made it a comment: "%",
"\\begin{comment}" (or the \\excludecomment environment), "\\comment" (plain form), "\\iffalse", or "\\iftrue" for its \\else branch. The comment feature uses the body comments.
A block gets the part where it starts. Line numbers refer to the input of the run (for step 04: the
text after macro expansion, not the source file).
Problems (unclosed environments or conditionals) are reported; the text from there on stays.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# First not escaped %
_COMMENT = re.compile(r"(?<!\\)(?:\\\\)*%")

# The comment package in Latex defines a \excludecomment in which a 'comment' environemnt is defined
# in the {}. This environment can be used with \begin{env} or \env + \endenv
_EXCLUDE_DECL = re.compile(r"\\excludecomment\s*\{\s*([a-zA-Z*]+)\s*\}")

# Regex to find Verbatim blocks. In verbatim blocks sepecial characters are disabled
# So % is not treated as the start of a comment
_VERBATIM = re.compile(r"\\begin\s*\{(verbatim\*?|Verbatim\*?|lstlisting|minted)\}")
# The body is everything from BEGIN_DOC to the first END_DOC after it, up to APPENDIX: one definition
# for the comments' part, pipeline.keep_body (step 05, with latex_text.drop_appendix) and flatten.is_main
BEGIN_DOC = re.compile(r"\\begin\s*\{document\}")
END_DOC = re.compile(r"\\end\s*\{document\}")
# \appendix, the appendix environments, and a heading titled Appendix without \appendix before it
# (\section{Appendix}, \section*{Appendix A: Proofs}, \chapter{Appendices}; 0706.2316v2)
APPENDIX = re.compile(r"\\appendix(?![a-zA-Z@])|\\begin\s*\{appendix|\\begin\s*\{appendices\}"
                      r"|\\(?:chapter|section|subsection)\*?\s*(?:\[[^\]]*\]\s*)?\{\s*(?i:appendi(?:x|ces|xes))\b")
# Conditionals that need a \fi. \ifthenelse is a macro with arguments, not a TeX conditional, and
# \newif\ifx only declares one.
_COND = re.compile(r"(?<!\\newif)\\(if(?!thenelse\b)[a-zA-Z@]*|fi|else)(?![a-zA-Z@])")

# Get an iffalse or iftrue command
_START = re.compile(r"\\(iffalse|iftrue)(?![a-zA-Z@])")
_DEFINITION = re.compile(r"\\(?:(?:re)?newcommand|providecommand|[egx]?def|let)(?![a-zA-Z@])")


@dataclass
class Comment:
    kind: str  # "line" | "env" | "iffalse"
    text: str
    start_line: int  # line number (1-based) in the input of its marker (%, \\begin{comment}, \\iffalse)
    end_line: int  # line of its end (the same line for %, the line of \\end{comment} or \\fi)
    part: str = "body"  # "preamble" | "body" | "appendix" | "after_end"
    marker: str = ""  # "%" | "\\begin{comment}" (or another hidden environment) | "\\iffalse" | "\\iftrue"


@dataclass
class Problem:
    message: str
    line: int


def remove_comments(text: str, part: str = "preamble") -> tuple[str, list[Comment], list[Problem]]:
    """% comments, comment environments and \\iffalse blocks, line by line. part: where text starts
    (e.g. "body" for a text that is only the body)."""
    # Get the escape envs from the 'comment' package
    envs = sorted({"comment"} | set(_EXCLUDE_DECL.findall(text)))
    # Regex for the \begin{env} blocks. They define comment blocks from the 'comment' packages
    hidden_env = re.compile(r"\\begin\s*\{(" + "|".join(map(re.escape, envs)) + r")\}")
    # Check if the plain \env form of 'comment' is used by check if \endenv was used
    words = [e for e in envs if e.isalpha() and re.search(r"\\end" + e + r"(?![a-zA-Z@])", text)]
    # Build the regex to get \env
    plain_env = re.compile(r"\\(" + "|".join(words) + r")(?![a-zA-Z@])") if words else None
    out, comments, problems = [], [], []
    lines = text.splitlines(keepends=True)
    verbatim_end, k = None, 0
    shift = 0  # lines taken out by \\iffalse blocks: k + shift is the line number in the input
    # Loop through all lines in the text file
    while k < len(lines):
        line = lines[k]
        k += 1

        if verbatim_end:  # inside verbatim: % is a character
            if verbatim_end.search(line):
                verbatim_end = None
            out.append(line)
            continue
        # Check if line has an unescapped %
        m = _COMMENT.search(line)

        # Get the unescapped part of a line if there was a comment
        code = line[: m.end() - 1] if m else line

        # Check if the line contains key words to start body, appendix or end document. A block
        # (\\iffalse, comment environment) gets the part where it starts, not the one at the line's end
        before = part
        part = _part_after(code, part)

        # Get a hidden env 'comment' block
        hidden = _hidden_start(code, lines, k, hidden_env, plain_env)

        # Get an iftrue or iffalse block, unless inside verbatim or after a 'comment' env on this line
        v = _VERBATIM.search(code)
        c = None if v else _START.search(code)
        if c and hidden and hidden[0] < c.start():
            c = None
        block = _literal_conditional(lines, k - 1, c) if c else None
        if block == "no fi":
            problems.append(Problem(f"no \\fi for \\{c[1]}", k + shift))
            block = None

        # Check if the code part of the block contains a Verbatim start definition
        if v:
            # Check if the line also contains the end of the line. Else remeber the end to check for
            if not re.search(r"\\end\s*\{" + re.escape(v[1]) + r"\}", line[v.end():]):
                verbatim_end = re.compile(r"\\end\s*\{" + re.escape(v[1]) + r"\}")
            out.append(line)
        # An iftrue or iffalse block that is not part of a definition and has its \fi
        elif block:
            dead, live, end_line, end_col = block
            if dead.strip():
                comments.append(Comment("iffalse", dead, k + shift, end_line + 1 + shift,
                                        _part_after(code[: c.start()], before), f"\\{c[1]}"))
            part = before  # the new line is scanned again from the same part
            # the line before \\if.., the live branch and the rest of the \\fi line are scanned again
            new = (line[: c.start()] + live + lines[end_line][end_col:]).splitlines(keepends=True)
            # Keep track of how the input shifts because of the block taken out
            shift += end_line - (k - 1) + 1 - len(new)
            # Take out the block not commented
            lines[k - 1: end_line + 1] = new
            k -= 1
        # Check if there is a 'comment'
        elif hidden:
            start, close, marker = hidden
            if close is None:
                problems.append(Problem(f"no \\end for {marker}", k + shift))
                out.append(line)
            else:
                comments.append(Comment("env", "".join(lines[k:close]), k + shift, close + 1 + shift,
                                        _part_after(code[:start], before), marker))
                out.append(code[:start])
                k = close + 1
        # Log normal comments
        elif m:
            comments.append(Comment("line", line[m.end():].rstrip("\r\n"), k + shift, k + shift, part, "%"))
            out.append(code)
        else:
            out.append(line)
    return "".join(out), comments, problems


def _hidden_start(code: str, lines: list[str], k: int, begin: re.Pattern, plain: re.Pattern | None):
    """The first hidden environment that starts in this line's code: (column, index of the line of its
    end or None, marker), or None. lines[k] is the line after this one."""
    found = []
    # Check for \begin{env}
    if b := begin.search(code):
        end = re.compile(r"\\end\s*\{" + re.escape(b[1]) + r"\}")
        found.append((b.start(), next((j for j in range(k, len(lines)) if end.search(lines[j])), None),
                      f"\\begin{{{b[1]}}}"))
    # Check for the plain \env
    for p in plain.finditer(code) if plain else ():
        # If comment is part of a definition, latex does not treat it as a comment
        if _DEFINITION.search(code[: p.start()]):
            break
        # Check if an end for the comment block exists
        end = re.compile(r"\\end" + p[1] + r"(?![a-zA-Z@])")
        if (close := next((j for j in range(k, len(lines)) if end.search(lines[j])), None)) is not None:
            found.append((p.start(), close, f"\\{p[1]}"))
            break
    # Return the first starting comment
    return min(found, default=None)




def _literal_conditional(lines: list[str], i: int, start: re.Match) -> tuple[str, str, int, int] | str | None:
    """The \\iffalse/\\iftrue block starting at `start` on lines[i]: (dead text, live text, line and
    column just after its \\fi), both texts as written (% comments included). None if it is part of a
    definition (step 04 deals with it after macro expansion), "no fi" if it has no \\fi."""
    # Check if there is a definition before the /iffalse block 
    if _DEFINITION.search(lines[i][: start.start()]):
        return None
    
    depth, else_at, fi_at = 0, None, None
    for j in range(i, len(lines)):
        # Strip away code which is commented out
        m = _COMMENT.search(lines[j])
        code = lines[j][: m.end() - 1] if m else lines[j]

        # Check for other conditions
        for c in _COND.finditer(code, start.end() if j == i else 0):
            if c[1] == "fi":
                if depth == 0:
                    fi_at = (j, c.start(), c.end())
                    break
                depth -= 1
            elif c[1] == "else":
                if depth == 0 and else_at is None:
                    else_at = (j, c.start(), c.end())
            else:
                depth += 1
        if fi_at:
            break
    # The statement was never closed
    if fi_at is None:
        return "no fi"
    first = _between(lines, (i, start.end()), else_at or fi_at)
    second = _between(lines, (else_at[0], else_at[2]), fi_at) if else_at else ""
    dead, live = (first, second) if start[1] == "iffalse" else (second, first)
    if re.search(r"#\d", dead + live):  # a parameter: the block is the body of a definition
        return None
    return dead, live, fi_at[0], fi_at[2]


def _between(lines: list[str], a: tuple, b: tuple) -> str:
    """The text from (line, column) a[:2] to the start column b[1] on line b[0]."""
    if a[0] == b[0]:
        return lines[a[0]][a[1]: b[1]]
    return lines[a[0]][a[1]:] + "".join(lines[a[0] + 1: b[0]]) + lines[b[0]][: b[1]]


def _part_after(code: str, part: str) -> str:
    """The part of the document after this line of code, given the part before it."""
    if part == "preamble" and BEGIN_DOC.search(code):
        part = "body"
    if part == "body" and APPENDIX.search(code):
        part = "appendix"
    if part != "preamble" and END_DOC.search(code):
        part = "after_end"
    return part
