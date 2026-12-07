from __future__ import annotations

import codecs
import html
import posixpath
import re
import sys
import zipfile
from urllib.parse import unquote, urlsplit

from book_to_skill.html import _beautiful_soup_to_text, _HTMLTextExtractor


_IMAGE_EXTENSIONS = (
    ".avif",
    ".bmp",
    ".gif",
    ".jpeg",
    ".jpg",
    ".png",
    ".svg",
    ".tif",
    ".tiff",
    ".webp",
)

# OPF 包元素通常使用默认 OPF 命名空间，但 XML 也允许显式命名空间前缀
# （例如 ``<opf:item>``）。保留现有基于正则的宽容回退逻辑，
# 同时接受这种等价形式。
_OPF_ELEMENT_PREFIX = r"(?:[A-Za-z_][\w.-]*:)?"


def _without_xml_comments(text: str) -> str:
    """在宽容的 XML 标签扫描之前跳过完整注释。"""
    parts = []
    cursor = 0
    while True:
        start = text.find("<!--", cursor)
        if start < 0:
            break
        end = text.find("-->", start + 4)
        if end < 0:
            break  # 对畸形 XML 保留既有的尽力而为行为。
        parts.append(text[cursor:start])
        cursor = end + 3
    parts.append(text[cursor:])
    return "".join(parts)


def _decode_container_reference(match: re.Match) -> str:
    """解码单个 XML 引用，不做 HTML 的数字字符重映射。"""
    reference = match.group()
    if not reference.startswith("&#"):
        return html.unescape(reference)
    number = reference[2:-1]
    try:
        codepoint = int(number[1:], 16) if number.startswith("x") else int(number)
    except ValueError:
        return reference
    if (codepoint in (9, 10, 13) or 0x20 <= codepoint <= 0xD7FF
            or 0xE000 <= codepoint <= 0xFFFD or 0x10000 <= codepoint <= 0x10FFFF):
        return chr(codepoint)
    return reference


def _decode_epub_xml(data: bytes) -> str:
    """解码带 BOM 标记的 UTF-16 XML，保留既有的 UTF-8 回退。"""
    # UTF-32 LE 以 UTF-16 LE 的 BOM 开头。EPUB XML 要求 UTF-8 或
    # UTF-16；让 UTF-32 继续走历史上 UTF-8 替换解码的路径。
    if not data.startswith(codecs.BOM_UTF32_LE) and data.startswith(
        (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
    ):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8", errors="replace")


def _opf_opening_tags(opf_text: str, local_name: str) -> list[str]:
    """返回 OPF 元素的开始标签，无论是否带前缀。"""
    # 被注释掉的 manifest/spine 条目不是出版物资源。
    opf_text = _without_xml_comments(opf_text)
    return re.findall(
        rf"<{_OPF_ELEMENT_PREFIX}{re.escape(local_name)}\b[^>]*?/?>",
        opf_text,
    )


def extract_with_ebooklib(epub_path: str) -> str | None:
    try:
        import ebooklib
        from ebooklib import epub
        from bs4 import BeautifulSoup

        book = epub.read_epub(epub_path)
        documents = list(book.get_items_of_type(ebooklib.ITEM_DOCUMENT))
        ordered_items = []
        seen = set()
        for spine_entry in getattr(book, "spine", ()) or ():
            if isinstance(spine_entry, (tuple, list)):
                item_id = spine_entry[0] if spine_entry else None
            else:
                item_id = spine_entry
            if not isinstance(item_id, str):
                continue
            item = book.get_item_with_id(item_id)
            if item is None or item.get_type() != ebooklib.ITEM_DOCUMENT:
                continue
            item_identity = id(item)
            if item_identity not in seen:
                ordered_items.append(item)
                seen.add(item_identity)

        ordered_items.extend(item for item in documents if id(item) not in seen)

        parts = []
        for item in ordered_items:
            soup = BeautifulSoup(item.get_content(), "html.parser")
            parts.append(_beautiful_soup_to_text(soup))
        return "\n\n".join(parts)
    except ImportError:
        return None
    except Exception as e:
        print(f"  [warn] extract_with_ebooklib failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def _find_opf_path(zf: zipfile.ZipFile) -> str | None:
    """在 EPUB 归档中定位 OPF 包文档。

    先尝试 ``META-INF/container.xml``（规范定义的入口点），
    再回退为扫描归档中任意 ``.opf`` 文件。
    """
    # 规范定义：读取 container.xml 以获取 rootfile 路径
    try:
        container = _without_xml_comments(_decode_epub_xml(zf.read("META-INF/container.xml")))
        match = re.search(r'full-path[ \t\r\n]*=[ \t\r\n]*["\']([^"\']+\.opf)["\']', container)
        if match:
            # 对 XML 预定义引用与数字引用解码一次。限制匹配范围，
            # 而不要在可能含字面量 & 的宽容旧式输入中解码仅 HTML 适用的
            # 或未终止的实体。
            return re.sub(
                r"&(?:amp|lt|gt|quot|apos|#[0-9]+|#x[0-9a-fA-F]+);",
                _decode_container_reference, match.group(1),
            )
    except Exception:
        # container.xml 缺失或不可读；回退为扫描任意 *.opf 归档条目。
        pass

    # 回退：查找任意 .opf 文件
    opf_files = [n for n in zf.namelist() if n.endswith(".opf")]
    return opf_files[0] if opf_files else None


def _resolve_manifest_href(href: str, opf_dir: str) -> str:
    """将 OPF manifest 中的 IRI 映射为 ZIP 成员名。"""
    # manifest 中的 href 是 IRI，而非字面归档名。XML 实体已由真正的
    # XML 解析器解码；此处同样先解码，再丢弃查询/片段部分并对百分号转义解码。
    archive_path = unquote(urlsplit(html.unescape(href)).path)
    if opf_dir:
        archive_path = posixpath.join(opf_dir, archive_path)
    return posixpath.normpath(archive_path)


def extract_with_zipfile(epub_path: str) -> str | None:
    """仅依赖标准库的 EPUB 提取器：解压 → 解析 HTML 文件。"""
    try:
        with zipfile.ZipFile(epub_path) as zf:
            names = zf.namelist()

            # 定位 OPF 并确定其所在目录，用于解析相对 href
            opf_path = _find_opf_path(zf)
            opf_dir = posixpath.dirname(opf_path) if opf_path else ""

            # 依据 OPF spine（而非 manifest 的 href 顺序）构建阅读顺序，
            # 再追加其余内容文档作为兜底。
            spine_order: list[str] = []
            seen: set[str] = set()
            if opf_path:
                opf_text = _decode_epub_xml(zf.read(opf_path))

                # manifest：item id -> 解析后的 href。解析每个 <item> 开始标签，
                # 使属性顺序（id 在 href 之前或之后）无关紧要；
                # 自闭合 <item .../> 与 <item ...></item> 两种形式均可，
                # 因为所有属性都在开始标签中。
                manifest: dict[str, str] = {}
                for item_tag in _opf_opening_tags(opf_text, "item"):
                    id_m = re.search(r'\bid[ \t\r\n]*=[ \t\r\n]*["\']([^"\']+)["\']', item_tag)
                    href_m = re.search(r'\bhref[ \t\r\n]*=[ \t\r\n]*["\']([^"\']+)["\']', item_tag)
                    if id_m and href_m:
                        resolved = _resolve_manifest_href(href_m.group(1), opf_dir)
                        manifest[id_m.group(1)] = resolved

                # spine：有序 idref -> href（真实阅读顺序）。
                for itemref_tag in _opf_opening_tags(opf_text, "itemref"):
                    idref_m = re.search(
                        r'\bidref[ \t\r\n]*=[ \t\r\n]*["\']([^"\']+)["\']', itemref_tag
                    )
                    if not idref_m:
                        continue
                    href = manifest.get(idref_m.group(1))
                    if href and href not in seen:
                        spine_order.append(href)
                        seen.add(href)

                # 兜底：按 manifest 顺序追加剩余的内容文档
                # （例如不在 spine 中的 nav 文档），以免遗漏。
                for href in manifest.values():
                    if href.endswith((".html", ".xhtml")) and href not in seen:
                        spine_order.append(href)
                        seen.add(href)

            html_files = spine_order or sorted(
                n for n in names if n.endswith((".html", ".xhtml"))
            )
            if not html_files:
                return None

            parts = []
            for name in html_files:
                try:
                    raw = _decode_epub_xml(zf.read(name))
                    parser = _HTMLTextExtractor()
                    parser.feed(raw)
                    parts.append(parser.get_text())
                except Exception:
                    continue
            return "\n\n".join(parts) if parts else None
    except Exception as e:
        print(f"  [warn] extract_with_zipfile failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def count_epub_chapters(epub_path: str) -> int:
    """不依赖第三方库统计 spine 条目数（近似章节数）。"""
    try:
        with zipfile.ZipFile(epub_path) as zf:
            opf_path = _find_opf_path(zf)
            if not opf_path:
                return 0
            opf_text = _decode_epub_xml(zf.read(opf_path))
            return len(_opf_opening_tags(opf_text, "itemref"))
    except Exception:
        return 0


def count_epub_images(epub_path: str) -> int:
    """统计纯文本 EPUB 解析器会忽略其内容的图像成员。"""
    try:
        with zipfile.ZipFile(epub_path) as zf:
            return sum(
                not info.is_dir() and info.filename.lower().endswith(_IMAGE_EXTENSIONS)
                for info in zf.infolist()
            )
    except (OSError, zipfile.BadZipFile):
        return 0
