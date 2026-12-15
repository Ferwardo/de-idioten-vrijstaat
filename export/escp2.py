
#!/usr/bin/env python3

"""
Pandoc 2.9 JSON to Epson ESC/P2 formatter.

Target printer: Epson LQ-350
Paper:          240 x 304.8 mm
Margins:        20 mm
Encoding:       CP858

Usage:
    pandoc document.md -t json -o document.json

    python3 export/escp2.py document.json document.prn \
        --title "De Idioten Vrijstaat" \
        --subtitle "Grondwet en Wetgeving"

Print:
    lp -d LQ350 -o raw document.prn
"""

import argparse
import json
import re
import textwrap

ESC = b"\x1b"
FF = b"\x0c"

# ------------------------------------------------------------
# Page configuration
# ------------------------------------------------------------

PAPER_WIDTH_MM = 240
PAPER_HEIGHT_MM = 299.72

MARGIN_MM = 20

CPI = 10
LINE_SPACING = 30  # 30/180 inch = 1/6 inch

COLUMNS = 80

LEFT_MARGIN = 0

PAGE_LINES = round(PAPER_HEIGHT_MM / 25.4 * 6)
TOP_BOTTOM_LINES = round(MARGIN_MM / 25.4 * 6)

CONTENT_LINES = PAGE_LINES - 2 * TOP_BOTTOM_LINES

ENCODING = "cp858"


# ------------------------------------------------------------
# Pandoc AST helpers
# ------------------------------------------------------------

def node_content(node):
    return node.get("c", [])


def inline_runs(inlines, bold=False, italic=False, underline=False):
    """Convert Pandoc inline elements into styled text runs."""

    runs = []

    def add(text, b=bold, i=italic, u=underline):
        if text:
            runs.append((str(text), b, i, u))

    for node in inlines:

        if not isinstance(node, dict):
            continue

        kind = node.get("t")
        content = node_content(node)

        if kind == "Str":
            add(content)

        elif kind == "Space":
            add(" ")

        elif kind == "SoftBreak":
            add(" ")

        elif kind == "LineBreak":
            add("\n")

        elif kind == "Strong":
            runs.extend(
                inline_runs(content, True, italic, underline)
            )

        elif kind == "Emph":
            runs.extend(
                inline_runs(content, bold, True, underline)
            )

        elif kind == "Underline":
            runs.extend(
                inline_runs(content, bold, italic, True)
            )

        elif kind in ("Strikeout", "SmallCaps", "Span"):
            runs.extend(
                inline_runs(content, bold, italic, underline)
            )

        elif kind == "Quoted":
            # Pandoc 2.9: [quote type, inline content]
            runs.append(('"', bold, italic, underline))
            runs.extend(
                inline_runs(content[1], bold, italic, underline)
            )
            runs.append(('"', bold, italic, underline))

        elif kind == "Code":
            # Pandoc 2.9: [attributes, text]
            add(content[1])

        elif kind == "Math":
            # Pandoc 2.9: [math type, text]
            add(content[1])

        elif kind == "Link":
            # Pandoc 2.9: [attributes, inline content, target]
            runs.extend(
                inline_runs(content[1], bold, italic, underline)
            )

        elif kind == "Image":
            # Pandoc 2.9: [attributes, inline content, target]
            runs.extend(
                inline_runs(content[1], bold, italic, underline)
            )

        elif kind == "Note":
            add("[note]")

        # RawInline is deliberately ignored.

    return runs


def inline_runs_from_blocks(blocks):
    """Extract inline runs from the first paragraph of a list item."""

    runs = []

    for block in blocks:

        if not isinstance(block, dict):
            continue

        kind = block.get("t")

        if kind in ("Plain", "Para"):
            runs.extend(
                inline_runs(block.get("c", []))
            )

    return runs


def plain_blocks(blocks):
    """Convert blocks to plain text, suitable for table cells."""

    parts = []

    for block in blocks:

        if not isinstance(block, dict):
            continue

        kind = block.get("t")
        content = node_content(block)

        if kind in ("Para", "Plain"):
            parts.append(
                "".join(
                    text
                    for text, _, _, _ in inline_runs(content)
                )
            )

        elif kind == "CodeBlock":
            parts.append(content[1])

        elif kind == "BlockQuote":
            parts.append(plain_blocks(content))

        elif kind == "BulletList":
            for item in content:
                parts.append("* " + plain_blocks(item))

        elif kind == "OrderedList":
            for index, item in enumerate(content[1]):
                parts.append(
                    f"{content[0][0] + index}. "
                    + plain_blocks(item)
                )

    return " ".join(parts)


def meta_text(meta, key):
    """Extract a string from Pandoc document metadata."""

    value = meta.get(key)

    if not value:
        return None

    kind = value.get("t")
    content = value.get("c", [])

    if kind == "MetaInlines":
        return "".join(
            text
            for text, _, _, _ in inline_runs(content)
        )

    if kind == "MetaString":
        return content

    return None


# ------------------------------------------------------------
# Printer
# ------------------------------------------------------------

class Printer:

    def __init__(self, output, title=None, subtitle=None):

        self.output = output

        self.title = title
        self.subtitle = subtitle

        self.line_count = 0
        self.page_has_content = False
        self.section_count = 0

        self.start_printer()
        self.begin_page()

    # --------------------------------------------------------
    # Printer initialization
    # --------------------------------------------------------

    def start_printer(self):

        # Reset printer.
        self.output.write(ESC + b"@")

        # Select PC858 character table.
        self.output.write(
            ESC + b"t" + bytes([19])
        )

        # Select Epson Roman.
        self.output.write(
            ESC + b"k" + bytes([0])
        )

        # 10 CPI.
        self.output.write(ESC + b"P")

        # Letter Quality.
        self.output.write(
            ESC + b"x" + bytes([1])
        )

        # Set page length to 12 inches.
        self.output.write(
            ESC + b"C" + bytes([0, int(PAPER_HEIGHT_MM/25.4)])
        )

        # Set line spacing to 1/6 inch.
        self.output.write(
            ESC + b"3" + bytes([LINE_SPACING])
        )

        # Disable automatic line wrapping.
        self.output.write(
            ESC + b"U" + bytes([0])
        )

    # --------------------------------------------------------
    # Page management
    # --------------------------------------------------------

    def begin_page(self):

        self.line_count = 0
        self.page_has_content = False

        # Top margin.
        for _ in range(TOP_BOTTOM_LINES):
            self.output.write(b"\r\n")
            self.line_count += 1

    def new_page(self):

        if self.page_has_content:
            self.output.write(FF)

        self.begin_page()

    def ensure_lines(self, count=1):

        if self.line_count + count > PAGE_LINES - TOP_BOTTOM_LINES:
            self.new_page()

    # --------------------------------------------------------
    # Text output
    # --------------------------------------------------------

    def encode(self, text):

        return text.encode(
            ENCODING,
            errors="replace"
        )

    def raw_line(self, text=""):

        self.ensure_lines()

        self.output.write(
            b" " * LEFT_MARGIN
        )

        self.output.write(
            self.encode(text)
        )

        self.output.write(b"\r\n")

        self.line_count += 1
        self.page_has_content = True

    def blank(self, count=1):

        for _ in range(count):
            self.raw_line()

    # --------------------------------------------------------
    # Formatting
    # --------------------------------------------------------

    def set_style(self, current, desired):

        if current == desired:
            return

        old_b, old_i, old_u = current
        new_b, new_i, new_u = desired

        if old_b != new_b:
            self.output.write(
                ESC + (b"E" if new_b else b"F")
            )

        if old_i != new_i:
            self.output.write(
                ESC + (b"4" if new_i else b"5")
            )

        if old_u != new_u:
            self.output.write(
                ESC + b"-" + bytes([1 if new_u else 0])
            )

    def styled_text(self, runs, indent=0):

        tokens = []

        for text, bold, italic, underline in runs:

            style = (bold, italic, underline)

            for part in re.findall(
                r"\n|[^\S\n]+|[^\s]+",
                text
            ):
                tokens.append((part, style))

        line = []
        line_length = 0

        current_style = (False, False, False)

        def flush():

            nonlocal line
            nonlocal line_length
            nonlocal current_style

            self.ensure_lines()

            self.output.write(
                b" " * LEFT_MARGIN
            )

            self.output.write(
                b" " * indent
            )

            for text, style in line:

                self.set_style(
                    current_style,
                    style
                )

                current_style = style

                self.output.write(
                    self.encode(text)
                )

            self.set_style(
                current_style,
                (False, False, False)
            )

            current_style = (False, False, False)

            self.output.write(b"\r\n")

            self.line_count += 1
            self.page_has_content = True

            line = []
            line_length = 0

        for text, style in tokens:

            if text == "\n":
                flush()
                continue

            if text.isspace():

                if line_length == 0:
                    continue

                if line_length + len(text) > COLUMNS - indent:
                    flush()
                else:
                    line.append((text, style))
                    line_length += len(text)

                continue

            if line_length + len(text) > COLUMNS - indent:
                flush()

            # Break exceptionally long words.
            while len(text) > COLUMNS - indent:

                available = COLUMNS - indent

                line.append(
                    (text[:available], style)
                )

                line_length += available

                flush()

                text = text[available:]

            if text:
                line.append((text, style))
                line_length += len(text)

        if line:
            flush()

    # --------------------------------------------------------
    # Headings
    # --------------------------------------------------------

    def heading(self, level, runs):

        if level == 1:

            if self.section_count > 0:
                self.new_page()

            self.section_count += 1

        else:
            self.blank(1)

        # All headings bold.
        heading_runs = [
            (text, True, italic, underline)
            for text, _, italic, underline in runs
        ]

        self.styled_text(heading_runs)
        self.blank(1)

    # --------------------------------------------------------
    # Title page
    # --------------------------------------------------------

    def title_page(self):

        if not self.title:
            return

        title_lines = textwrap.wrap(
            self.title,
            COLUMNS
        ) or [""]

        subtitle_lines = textwrap.wrap(
            self.subtitle or "",
            COLUMNS
        )

        total_lines = (
            len(title_lines)
            + len(subtitle_lines)
            + (2 if subtitle_lines else 0)
        )

        # Centre vertically in printable area.
        start = TOP_BOTTOM_LINES + max(
            0,
            (CONTENT_LINES - total_lines) // 2
        )

        while self.line_count < start:
            self.raw_line()

        for line in title_lines:
            self.raw_line(line.center(COLUMNS))

        if subtitle_lines:

            self.blank(2)

            for line in subtitle_lines:
                self.raw_line(line.center(COLUMNS))

        # Complete the title page.
        while self.line_count < PAGE_LINES - TOP_BOTTOM_LINES:
            self.raw_line()

        self.new_page()

    # --------------------------------------------------------
    # Paragraphs
    # --------------------------------------------------------

    def paragraph(self, runs, indent=0):

        self.styled_text(
            runs,
            indent
        )

        self.blank(1)

    # --------------------------------------------------------
    # Lists
    # --------------------------------------------------------

    def list_item(self, blocks, prefix, indent=0):

        first = True

        for block in blocks:

            if not isinstance(block, dict):
                continue

            kind = block.get("t")
            content = node_content(block)

            if kind in ("Para", "Plain"):

                runs = inline_runs(content)

                if first:
                    runs.insert(
                        0,
                        (prefix, False, False, False)
                    )

                    self.paragraph(runs, indent)
                    first = False

                else:
                    self.paragraph(
                        runs,
                        indent + len(prefix)
                    )

            else:
                self.blocks([block], indent + len(prefix))

    # --------------------------------------------------------
    # Tables
    # --------------------------------------------------------

    def table(self, content, indent=0):

        # Pandoc 2.9 table structure:
        # [caption, alignments, widths, headers, rows]

        headers = content[3]
        rows = content[4]

        cells = []

        if headers:
            cells.append(headers)

        cells.extend(rows)

        if not cells:
            return

        column_count = max(
            len(row)
            for row in cells
        )

        if column_count == 0:
            return

        available = COLUMNS - indent

        separator_width = 3 * (column_count - 1)

        cell_width = max(
            3,
            (available - separator_width) // column_count
        )

        widths = [
            cell_width
            for _ in range(column_count)
        ]

        for row_index, row in enumerate(cells):

            values = [
                plain_blocks(cell)
                for cell in row
            ]

            values += [
                ""
                for _ in range(column_count - len(values))
            ]

            wrapped = [
                textwrap.wrap(
                    value,
                    widths[i]
                ) or [""]
                for i, value in enumerate(values)
            ]

            height = max(
                len(value)
                for value in wrapped
            )

            for line_index in range(height):

                parts = []

                for i, lines in enumerate(wrapped):

                    value = (
                        lines[line_index]
                        if line_index < len(lines)
                        else ""
                    )

                    parts.append(
                        value.ljust(widths[i])
                    )

                self.raw_line(
                    (" | ".join(parts))[:available].rstrip()
                )

            if row_index == 0 and headers:

                self.raw_line(
                    "-+-".join(
                        "-" * width
                        for width in widths
                    )
                )

        self.blank(1)

    # --------------------------------------------------------
    # Block processing
    # --------------------------------------------------------

    def blocks(self, blocks, indent=0):

        for block in blocks:

            if not isinstance(block, dict):
                continue

            kind = block.get("t")
            content = node_content(block)

            if kind in ("Para", "Plain"):

                self.paragraph(
                    inline_runs(content),
                    indent
                )

            elif kind == "Header":

                # Pandoc 2.9 Header structure:
                # [level, attributes, inline content]
                self.heading(
                    content[0],
                    inline_runs(content[2])
                )

            elif kind == "BulletList":

                for item in content:
                    self.list_item(
                        item,
                        "* ",
                        indent
                    )

            elif kind == "OrderedList":

                start = content[0][0]
                items = content[1]

                for index, item in enumerate(items):

                    prefix = f"{start + index}. "

                    self.list_item(
                        item,
                        prefix,
                        indent
                    )

            elif kind == "BlockQuote":

                self.blocks(
                    content,
                    indent + 4
                )

            elif kind == "CodeBlock":

                for line in content[1].splitlines():

                    self.paragraph(
                        [(line, False, False, False)],
                        indent + 2
                    )

            elif kind == "HorizontalRule":

                self.paragraph([
                    (
                        "-" * min(COLUMNS, 40),
                        False,
                        False,
                        False
                    )
                ], indent)

            elif kind == "Div":

                # Pandoc 2.9 Div structure:
                # [attributes, blocks]
                self.blocks(
                    content[1],
                    indent
                )

            elif kind == "Table":

                self.table(
                    content,
                    indent
                )

            elif kind == "LineBlock":

                for line in content:

                    self.paragraph(
                        inline_runs(line),
                        indent
                    )

    # --------------------------------------------------------
    # Finalization
    # --------------------------------------------------------

    def finish(self):

        # Reset text formatting.
        self.output.write(ESC + b"F")
        self.output.write(ESC + b"5")
        self.output.write(ESC + b"-" + bytes([0]))

        # Eject the final page.
        if self.page_has_content:
            self.output.write(FF)


# ------------------------------------------------------------
# Main
# ------------------------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Pandoc JSON to Epson ESC/P2"
    )

    parser.add_argument(
        "input",
        help="Pandoc JSON input"
    )

    parser.add_argument(
        "output",
        help="Output .prn file"
    )

    parser.add_argument(
        "--title",
        help="Title page title"
    )

    parser.add_argument(
        "--subtitle",
        help="Title page subtitle"
    )

    args = parser.parse_args()

    with open(
        args.input,
        "r",
        encoding="utf-8"
    ) as file:

        document = json.load(file)

    title = (
        args.title
        or meta_text(
            document.get("meta", {}),
            "title"
        )
    )

    subtitle = (
        args.subtitle
        or meta_text(
            document.get("meta", {}),
            "subtitle"
        )
    )

    with open(
        args.output,
        "wb"
    ) as output:

        printer = Printer(
            output,
            title,
            subtitle
        )

        printer.title_page()

        printer.blocks(
            document.get("blocks", [])
        )

        printer.finish()


if __name__ == "__main__":
    main()
