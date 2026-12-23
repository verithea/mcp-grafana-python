"""Чистый порт markdown-части grafanadocs v1.0.0.

Очистка страницы документации (frontmatter, Hugo-shortcodes, HTML-комментарии),
оглавление и фрагменты. Fenced-блоки защищаются от чисток и не считаются
заголовками; номера строк — 1-based. Без сети и ФС.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_EXCERPT_LINES = 80

_SHORTCODE = re.compile(r"\{\{<.*?>\}\}|\{\{%.*?%\}\}")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    line: int


@dataclass(frozen=True)
class ExcerptResult:
    content: str
    start: int
    end: int
    total: int


def fence_info(line: str) -> tuple[str, int, bool]:
    """Вернуть (символ, длина, пустой_хвост) для строки-ограды или (0,0,False)."""
    trimmed = line.lstrip(" ")
    if len(line) - len(trimmed) > 3 or len(trimmed) < 3:
        return 0, 0, False
    char = trimmed[0]
    if char not in ("`", "~"):
        return 0, 0, False
    length = 0
    while length < len(trimmed) and trimmed[length] == char:
        length += 1
    if length < 3:
        return 0, 0, False
    blank_after = trimmed[length:].rstrip(" \t\r") == ""
    return char, length, blank_after


class _FenceTracker:
    def __init__(self) -> None:
        self.char: str | int = 0
        self.length = 0

    def skip(self, line: str) -> bool:
        char, length, blank_after = fence_info(line)
        if self.length == 0:
            if length > 0:
                self.char, self.length = char, length
                return True
            return False
        if length > 0 and char == self.char and length >= self.length and blank_after:
            self.char, self.length = 0, 0
        return True


def _strip_closing_hashes(text: str) -> str:
    trimmed = text.rstrip(" \t")
    i = len(trimmed)
    while i > 0 and trimmed[i - 1] == "#":
        i -= 1
    if i == len(trimmed):
        return text
    if i == 0:
        return ""
    if trimmed[i - 1] in (" ", "\t"):
        return trimmed[:i].rstrip(" \t")
    return text


def parse_heading(line: str) -> tuple[int, str]:
    """Разобрать ATX-заголовок; вернуть (level, text) или (0, "")."""
    if len(line) - len(line.lstrip(" ")) >= 4:
        return 0, ""
    trimmed = line.strip()
    if not trimmed.startswith("#"):
        return 0, ""
    level = 0
    for char in trimmed:
        if char == "#":
            level += 1
        else:
            break
    if level > 6 or level >= len(trimmed):
        return 0, ""
    if trimmed[level] != " ":
        return 0, ""
    text = _strip_closing_hashes(trimmed[level + 1:].strip())
    if not text:
        return 0, ""
    return level, text


def outline(text: str) -> list[Heading]:
    """Заголовки текста (1-based строки; fenced-блоки пропускаются)."""
    headings: list[Heading] = []
    tracker = _FenceTracker()
    for i, line in enumerate(text.split("\n")):
        if tracker.skip(line):
            continue
        level, heading = parse_heading(line)
        if level > 0:
            headings.append(Heading(level, heading, i + 1))
    return headings


def excerpt(text: str, *, section: str = "", offset: int = 0,
            limit: int = 0) -> ExcerptResult:
    """Раздел по заголовку либо окно строк (start/end 1-based, end включительный)."""
    lines = text.split("\n")
    total = len(lines)
    if section:
        target = section.lower()
        tracker = _FenceTracker()
        start_idx = -1
        start_level = 0
        for i, line in enumerate(lines):
            if tracker.skip(line):
                continue
            level, heading = parse_heading(line)
            if level > 0 and heading.lower() == target:
                start_idx = i
                start_level = level
                break
        if start_idx < 0:
            return ExcerptResult("", 0, 0, total)
        end = total
        tracker = _FenceTracker()
        for i in range(start_idx + 1, total):
            if tracker.skip(lines[i]):
                continue
            level, _ = parse_heading(lines[i])
            if level > 0 and level <= start_level:
                end = i
                break
        return ExcerptResult("\n".join(lines[start_idx:end]), start_idx + 1, end, total)

    if limit <= 0:
        limit = DEFAULT_EXCERPT_LINES
    if offset < 0:
        offset = 0
    if offset >= total:
        return ExcerptResult("", 0, 0, total)
    end = min(total, offset + limit)
    return ExcerptResult("\n".join(lines[offset:end]), offset + 1, end, total)


def _strip_frontmatter(text: str) -> str:
    for delimiter in ("---", "+++"):
        if not text.startswith(delimiter):
            continue
        rest = text[len(delimiter):]
        needle = "\n" + delimiter
        pos = 0
        while True:
            idx = rest.find(needle, pos)
            if idx < 0:
                return text
            end = pos + idx
            after = rest[end + len(needle):]
            if not after or after[0] == "\n":
                return after[1:] if after else after
            pos = end + 1
    return text


def _extract_code_blocks(text: str) -> tuple[str, list[str]]:
    blocks: list[str] = []
    out: list[str] = []
    open_char: str | int = 0
    open_len = 0
    block: list[str] = []

    def emit() -> None:
        placeholder = f"\x00CODEBLOCK_{len(blocks)}\x00"
        blocks.append("\n".join(block))
        out.append(placeholder)
        block.clear()

    for line in text.split("\n"):
        char, length, blank_after = fence_info(line)
        if open_len == 0:
            if length > 0:
                open_char, open_len = char, length
                block.append(line)
            else:
                out.append(line)
            continue
        block.append(line)
        if length > 0 and char == open_char and length >= open_len and blank_after:
            open_char, open_len = 0, 0
            emit()
    if open_len > 0:
        emit()
    return "\n".join(out), blocks


def _restore_code_blocks(text: str, blocks: list[str]) -> str:
    for i, block in enumerate(blocks):
        text = text.replace(f"\x00CODEBLOCK_{i}\x00", block, 1)
    return text


def _collapse_blank_lines(text: str) -> str:
    out: list[str] = []
    consecutive = 0
    for char in text:
        if char == "\n":
            consecutive += 1
        else:
            consecutive = 0
        if consecutive <= 3:
            out.append(char)
    return "".join(out)


def _strip_shortcodes(text: str) -> str:
    return _SHORTCODE.sub("", text)


def _strip_html_comments(text: str) -> str:
    return _HTML_COMMENT.sub("", text)


def cleanup(text: str) -> str:
    """Очистить markdown страницы; fenced-блоки сохраняются дословно."""
    s = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    s = _strip_frontmatter(s).strip()
    s, blocks = _extract_code_blocks(s)
    while True:
        prev = s
        s = s.strip()
        s = _strip_frontmatter(s)
        s = _strip_shortcodes(s)
        s = _strip_html_comments(s)
        if s == prev:
            break
    s = _collapse_blank_lines(s)
    s = _restore_code_blocks(s, blocks)
    return s.strip() + "\n"
