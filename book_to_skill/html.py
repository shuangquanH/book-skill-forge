from __future__ import annotations

import html
import html.parser
from book_to_skill.text import read_text_file


class _HTMLTextExtractor(html.parser.HTMLParser):
    """仅使用标准库的最小化 HTML → 纯文本转换器。"""

    SKIP_TAGS = {"script", "style", "head"}

    # 块级元素。在它们打开和关闭时都会产生边界——关闭时的边界很重要，
    # 否则相邻两个块的文本会拼接在一起（"<h2>Chapter 1</h2>Intro" -> "Chapter 1Intro"），
    # 从而破坏章节检测：_EXPLICIT_CHAPTER 要求数字后有词边界，而 "1I" 没有。
    BLOCK_TAGS = frozenset({
        "address", "article", "aside", "blockquote", "br", "dd", "details",
        "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer",
        "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr",
        "li", "main", "nav", "ol", "p", "pre", "section", "table", "tbody",
        "tfoot", "thead", "tr", "ul",
    })
    # 表格单元格以制表符而非换行分隔，使一行保持在同一行——
    # 这与标准库 DOCX 回退路径对制表符连接的表格行所采用的约定一致，
    # 也让表格形式的目录（"Chapter 1 | Introduction | 1"）仍可作为单行标题解析。
    CELL_TAGS = frozenset({"td", "th"})

    def __init__(self):
        super().__init__()
        self._parts: list[str] = []
        self._skip_depth = 0
        # 等待下一段非空文本的最强边界。延迟处理（而非立即追加）
        # 意味着诸如 "<div><p>x" 的嵌套块只产生一个分隔符，
        # 而不是一串空行。
        self._pending = ""

    def _mark(self, separator: str) -> None:
        # "\n" 优先于 "\t"：行/块边界不得被紧接 <tr> 打开的 <td>
        # 降级为单元格边界。
        if separator == "\n" or not self._pending:
            self._pending = separator

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        if tag in self.BLOCK_TAGS:
            self._mark("\n")
        elif tag in self.CELL_TAGS:
            self._mark("\t")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if tag in self.BLOCK_TAGS:
            self._mark("\n")
        elif tag in self.CELL_TAGS:
            self._mark("\t")

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._pending:
            if not data.strip():
                # 标签之间纯空白的文本是排版缩进。它无法满足待处理的边界，
                # 且在边界之前输出只会添加尾随空格——丢弃它，
                # 继续等待真实内容。
                return
            # 抑制开头的分隔符，使输出不以空行开始。
            if self._parts:
                self._parts.append(self._pending)
            self._pending = ""
        self._parts.append(data)

    def get_text(self) -> str:
        # HTMLParser(convert_charrefs=True) 已在 handle_data 中解码实体；
        # 切勿再次反转义，否则双重编码的实体（如 "&amp;amp;"）
        # 会被错误地折叠。
        return "".join(self._parts)


def _beautiful_soup_to_text(soup) -> str:
    """转换已解析的 BeautifulSoup 树，不拆分行内文本。"""
    from bs4.element import CData, NavigableString, Tag

    parts: list[str] = []
    pending = ""
    pre_depth = 0

    def mark(separator: str) -> None:
        nonlocal pending
        if separator == "\n" or not pending:
            pending = separator

    def append_text(value: str) -> None:
        nonlocal pending
        if pending:
            if not pre_depth and not value.strip():
                return
            if parts:
                parts.append(pending)
            pending = ""
        parts.append(value)

    stack = [(soup, False)]
    while stack:
        node, exiting = stack.pop()
        if type(node) in (NavigableString, CData):
            append_text(str(node))
            continue
        if not isinstance(node, Tag):
            continue

        tag = node.name
        if exiting:
            if tag == "pre":
                pre_depth -= 1
            if tag in _HTMLTextExtractor.BLOCK_TAGS:
                mark("\n")
            elif tag in _HTMLTextExtractor.CELL_TAGS:
                mark("\t")
            continue

        if tag in _HTMLTextExtractor.BLOCK_TAGS:
            mark("\n")
        elif tag in _HTMLTextExtractor.CELL_TAGS:
            mark("\t")
        if tag == "pre":
            pre_depth += 1

        stack.append((node, True))
        stack.extend((child, False) for child in reversed(node.contents))

    return "".join(parts)


def extract_html_content(raw_html: str) -> str:
    # 打印信息仿照 extract_docx() 的 "Trying X..." 风格，
    # 使一次运行能说明三个提取器中究竟是哪一个给出了结果，
    # 而不是静默返回两份实质不同文档中的一份（trafilatura 的结果会剥离
    # bs4/标准库路径不会剥离的页面外壳）。
    print("Trying trafilatura...", end=" ", flush=True)
    try:
        import trafilatura
    except ImportError:
        trafilatura = None

    if trafilatura is not None:
        # trafilatura 会真正检测正文/样板内容（导航、页脚、广告、Cookie 横幅）——
        # 下方的 bs4 路径和标准库回退都不会尝试这一点，它们只剥离 script/style/head。
        # 在依赖缺失、trafilatura 无法可靠提取的页面（如极短页面——返回 None 或
        # 空白，不一定抛异常）以及任何解析失败（例如畸形 HTML 在 trafilatura
        # 内部引发异常）时回退到 bs4，而不是传播异常或静默返回空结果。
        try:
            extracted = trafilatura.extract(
                raw_html, include_tables=True, include_formatting=False
            )
        except Exception:
            extracted = None
        if extracted and extracted.strip():
            print("OK")
            return extracted
        print("no confident extraction, falling back")
    else:
        print("not available")

    print("Trying BeautifulSoup (bs4)...", end=" ", flush=True)
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(raw_html, "html.parser")
        for element in soup(["script", "style", "head"]):
            element.decompose()
        print("OK")
        return _beautiful_soup_to_text(soup)
    except ImportError:
        print("not available")
        print("Trying stdlib HTML parser...", end=" ", flush=True)
        parser = _HTMLTextExtractor()
        parser.feed(raw_html)
        print("OK")
        return parser.get_text()


def extract_html_file(path: str) -> str | None:
    raw = read_text_file(path)
    if raw is None:
        return None
    return extract_html_content(raw)
