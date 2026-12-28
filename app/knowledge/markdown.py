from __future__ import annotations

import html as html_lib
import re

from markdown_it import MarkdownIt

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_MERMAID_RE = re.compile(
    r"(?P<fence>`{3,}|~{3,})[ \t]*mermaid[ \t]*\r?\n"
    r"(?P<code>.*?)(?:\r?\n)?[ \t]*(?P=fence)[ \t]*(?=\r?\n|\Z)",
    re.DOTALL | re.IGNORECASE,
)
_FENCED_RE = re.compile(r"(?P<fence>`{3,}|~{3,}).*?(?P=fence)", re.DOTALL)
_SPACE_RE = re.compile(r"\s+")
_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_TAG_RE = re.compile(
    r"</?(?:p|div|li|ul|ol|h[1-6]|tr|td|th|table|thead|tbody|br|hr|pre|blockquote)[^>]*>",
    re.IGNORECASE,
)

_md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False, "breaks": False})
_md.enable(["table", "strikethrough"])


def strip_html_comments(text: str) -> str:
    cleaned = _COMMENT_RE.sub("", text)
    start = cleaned.find("<!--")
    if start != -1:
        cleaned = cleaned[:start]
    return cleaned


def split_sections(text: str, level: int = 2) -> tuple[str, list[tuple[str, str]]]:
    heading_re = re.compile(r"^" + ("#" * level) + r"\s+(?P<title>.+?)\s*#*\s*$")
    lines = text.splitlines()
    preamble_lines: list[str] = []
    sections: list[tuple[str, str]] = []
    current_title: str | None = None
    current_lines: list[str] = []
    fence: str | None = None

    for line in lines:
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith("```") or stripped.startswith("~~~"):
                fence = stripped[:3]
            else:
                match = heading_re.match(line)
                if match:
                    if current_title is None:
                        preamble_text = "\n".join(preamble_lines).strip()
                    else:
                        sections.append((current_title, "\n".join(current_lines).strip()))
                    current_title = match.group("title").strip()
                    current_lines = []
                    continue
        elif stripped.startswith(fence):
            fence = None
        if current_title is None:
            preamble_lines.append(line)
        else:
            current_lines.append(line)

    if current_title is None:
        preamble_text = "\n".join(preamble_lines).strip()
    else:
        preamble_text = "\n".join(preamble_lines).strip()
        sections.append((current_title, "\n".join(current_lines).strip()))
    return preamble_text, sections


def render_markdown(text: str) -> tuple[str, int]:
    cleaned = strip_html_comments(text)
    diagrams: list[str] = []

    def replace_diagram(match: re.Match[str]) -> str:
        diagrams.append(match.group("code").strip("\r\n"))
        return f"\n\nMERMAIDPLACEHOLDER{len(diagrams) - 1}END\n\n"

    without_diagrams = _MERMAID_RE.sub(replace_diagram, cleaned)
    rendered = _md.render(without_diagrams)
    for index, code in enumerate(diagrams):
        token = f"MERMAIDPLACEHOLDER{index}END"
        block = f'<div class="diagram-wrap"><pre class="mermaid">{html_lib.escape(code)}</pre></div>'
        rendered = rendered.replace(f"<p>{token}</p>", block).replace(token, block)
    return rendered.strip(), len(diagrams)


def html_to_text(value: str) -> str:
    text = _BLOCK_TAG_RE.sub(" ", value)
    text = _TAG_RE.sub("", text)
    return _SPACE_RE.sub(" ", html_lib.unescape(text)).strip()


def markdown_to_plain(text: str) -> str:
    cleaned = _FENCED_RE.sub(" ", strip_html_comments(text))
    rendered, _ = render_markdown(cleaned)
    return html_to_text(rendered)


def inline_to_plain(text: str) -> str:
    return html_to_text(_md.renderInline(strip_html_comments(text)))
