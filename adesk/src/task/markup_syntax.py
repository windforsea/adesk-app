from __future__ import annotations

import argparse
import re
from html.parser import HTMLParser
from pathlib import Path


VOID_TAGS = set("area base br col embed hr img input link meta param source track wbr".split())
OPTIONAL_TAGS = set(
    "html head body p li dt dd option optgroup tr td th thead tbody tfoot colgroup caption rb rt rtc rp".split()
)
FOREIGN_TAGS = {"svg", "math"}


def _fail(line: int, message: str):
    raise ValueError(f"{line}줄: {message}")


def check_css(source: str) -> None:
    stack = []
    quote = None
    comment = False
    start_line = 1
    line = 1
    index = 0
    while index < len(source):
        char = source[index]
        pair = source[index:index + 2]
        if comment:
            if pair == "*/":
                comment = False
                index += 2
                continue
        elif quote:
            if char == "\\":
                escaped = 3 if source[index + 1:index + 3] == "\r\n" else 2
                line += source[index + 1:index + escaped].count("\n")
                index += escaped
                continue
            if char == quote:
                quote = None
            elif char in "\r\n":
                _fail(start_line, "닫히지 않은 CSS 따옴표")
        elif pair == "/*":
            comment = True
            start_line = line
            index += 2
            continue
        elif pair == "*/":
            _fail(line, "짝 없는 CSS 주석 닫기")
        elif char == "\\":
            line += source[index + 1:index + 2].count("\n")
            index += 2
            continue
        elif char in "\"'":
            quote = char
            start_line = line
        elif char in "{([":
            stack.append((char, line))
        elif char in "})]":
            if not stack or stack[-1][0] != {"}": "{", ")": "(", "]": "["}[char]:
                _fail(line, f"짝이 맞지 않는 CSS 닫는 괄호 {char}")
            stack.pop()
        line += char == "\n"
        index += 1
    if comment:
        _fail(start_line, "닫히지 않은 CSS 주석")
    if quote:
        _fail(start_line, "닫히지 않은 CSS 따옴표")
    if stack:
        char, line = stack[-1]
        _fail(line, f"닫히지 않은 CSS 괄호 {char}")


class _TagPairs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID_TAGS | OPTIONAL_TAGS:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        if tag in FOREIGN_TAGS or any(parent in FOREIGN_TAGS for parent, _ in self.stack):
            return
        self.handle_starttag(tag, attrs)
        if tag in self.CDATA_CONTENT_ELEMENTS:
            self.set_cdata_mode(tag)

    def handle_endtag(self, tag):
        if tag in VOID_TAGS | OPTIONAL_TAGS:
            return
        if not self.stack or self.stack[-1][0] != tag:
            _fail(self.getpos()[0], f"짝이 맞지 않는 HTML 닫는 태그 </{tag}>")
        self.stack.pop()


def check_html(source: str) -> None:
    parser = _TagPairs()
    parser.feed(source)
    if re.match(r"<[!/?a-zA-Z]", parser.rawdata):
        _fail(parser.getpos()[0], "끝나지 않은 HTML 태그·주석 또는 본문")
    parser.close()
    if parser.stack:
        tag, line = parser.stack[-1]
        _fail(line, f"닫히지 않은 HTML 태그 <{tag}>")


def check_file(path) -> None:
    path = Path(path)
    source = path.read_text(encoding="utf-8-sig", errors="strict")
    if path.suffix.lower() == ".css":
        check_css(source)
    elif path.suffix.lower() in {".html", ".htm"}:
        check_html(source)
    else:
        raise ValueError("CSS·HTML 검사 대상 파일이 아닙니다.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="CSS·HTML 짝 검사")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    failed = False
    for name in args.files:
        try:
            check_file(name)
        except (OSError, ValueError) as error:
            print(f"{name}: {error}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
