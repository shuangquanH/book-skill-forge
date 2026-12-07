from __future__ import annotations

from collections import Counter
import zipfile
import sys
from book_to_skill.exceptions import ExtractionError


def _docx_inline_text(elem, *, paragraph_boundaries: bool = False) -> str:
    """重建文本片段，不丢弃 DOCX 的显式分隔符。"""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    text_parts: list[str] = []
    seen_paragraph = False
    for node in elem.iter():
        if paragraph_boundaries and node.tag == f"{ns}p":
            if seen_paragraph:
                text_parts.append("\n")
            seen_paragraph = True
        elif node.tag == f"{ns}t" and node.text:
            text_parts.append(node.text)
        elif node.tag == f"{ns}tab":
            text_parts.append("\t")
        elif node.tag in {f"{ns}br", f"{ns}cr"}:
            text_parts.append("\n")
    return "".join(text_parts)


def extract_docx_with_python_docx(docx_path: str) -> str | None:
    # 无条件调用（不仅经由 extract_docx()），使本函数在直接调用且已安装
    # python-docx 时具备自防御能力：在 python-docx 打开归档之前，
    # 遇到 DOCTYPE/ENTITY 声明即抛出 ExtractionError。
    # 若未安装 python-docx，则完全不校验即返回 None——未安装的解析器
    # 不解析任何内容，跳过扫描不会牺牲安全性（无论恶意与否都不会被提取），
    # 同时避免在（默认的、仅标准库的）本解析器根本不运行的情形下，
    # 每次 extract_docx() 调用都承担整包扫描开销。直接调用本函数且
    # 无论 python-docx 是否可用都需要校验保证的调用方，
    # 应使用 extract_docx_with_zipfile() 或自行调用 validate_docx_xml_safety()。
    try:
        import docx
        validate_docx_xml_safety(docx_path)
        document = docx.Document(docx_path)
        iter_inner_content = getattr(document, "iter_inner_content", None)
        if not callable(iter_inner_content):
            # 较旧的 python-docx 版本缺少有序块迭代器。
            # 让 extract_docx() 改用其保持顺序的标准库回退方案。
            return None
        parts = []
        for block in iter_inner_content():
            if hasattr(block, "rows"):
                for row in block.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        parts.append("\t".join(cells))
            elif hasattr(block, "text") and block.text:
                parts.append(block.text)
        return "\n".join(parts)
    except ImportError:
        return None
    except ExtractionError:
        # 若不如此，下方宽泛的 `except Exception` 也会捕获
        # validate_docx_xml_safety() 抛出的 XXE 拒绝，
        # 将安全拒绝变成被吞掉的 [warn] + None。
        raise
    except Exception as e:
        print(f"  [warn] extract_docx_with_python_docx failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def extract_docx_with_zipfile(docx_path: str) -> str | None:
    # 无条件调用（不仅经由 extract_docx()），使本函数即使在直接调用时
    # 也具备自防御能力：在 XML 到达解析器之前，
    # 遇到 DOCTYPE/ENTITY 声明即抛出 ExtractionError。
    validate_docx_xml_safety(docx_path)
    try:
        import xml.etree.ElementTree as ET

        with zipfile.ZipFile(docx_path) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        parts: list[str] = []

        def emit_block(elem) -> None:
            # 按文档顺序遍历块内容。段落拼接其文本片段；
            # 表格每行输出一条以制表符连接的行（与 python-docx 路径的行格式相同，
            # 但保持顺序——python-docx 会把所有表格追加在最后）。
            # 对未知包装器（如 <w:sdt> 内容控件）递归处理，以免丢失其中的段落/表格；
            # 但不对 <w:p> 和 <w:tbl> 递归，避免表格单元格段落被重复计数。
            # 单元格文本拼接片段并分隔段落；嵌套表格折叠进父单元格，
            # 同时也单独输出（罕见；尽力而为）。
            for child in elem:
                tag = child.tag
                if tag == f"{ns}p":
                    paragraph = _docx_inline_text(child)
                    if paragraph:
                        parts.append(paragraph)
                elif tag == f"{ns}tbl":
                    for row in child.iter(f"{ns}tr"):
                        cells = []
                        for cell in row.iter(f"{ns}tc"):
                            cells.append(_docx_inline_text(cell, paragraph_boundaries=True).strip())
                        if any(cells):
                            parts.append("\t".join(cells))
                else:
                    emit_block(child)

        body = root.find(f"{ns}body")
        emit_block(body if body is not None else root)
        return "\n".join(parts) if parts else None
    except Exception as e:
        print(f"  [warn] extract_docx_with_zipfile failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def validate_docx_xml_safety(docx_path: str) -> None:
    """扫描 DOCX 压缩包中的所有 XML 文件，防止 XML 实体扩展（Billion Laughs）与 XXE 注入。"""
    try:
        with zipfile.ZipFile(docx_path) as zf:
            for name in zf.namelist():
                if name.endswith(".xml") or name.endswith(".rels"):
                    xml_bytes = zf.read(name)
                    for encoding in ("utf-8", "utf-16", "utf-16le", "utf-16be", "utf-32"):
                        try:
                            content = xml_bytes.decode(encoding, errors="ignore").upper()
                        except LookupError:
                            continue
                        if "<!DOCTYPE" in content or "<!ENTITY" in content:
                            raise ExtractionError(
                                f"Security validation failed: XML file '{name}' in DOCX archive contains forbidden DTD or entity declarations."
                            )
    except zipfile.BadZipFile as e:
        raise ExtractionError(f"Invalid DOCX file: {e}")
    except ExtractionError:
        raise
    except Exception as e:
        raise ExtractionError(f"Error during security validation of DOCX archive: {e}")


def _docx_sdt_text_fragments(docx_path: str) -> list[str] | None:
    """返回内容控件内的非空段落文本。

    仅在首选解析器已校验归档之后调用。
    若无法检查文档 XML，则让调用方尝试标准库解析器作为尽力而为的回退，
    并比较输出长度。
    """
    import xml.etree.ElementTree as ET

    try:
        with zipfile.ZipFile(docx_path) as zf:
            root = ET.fromstring(zf.read("word/document.xml"))
    except (KeyError, OSError, zipfile.BadZipFile, ET.ParseError):
        return None

    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    fragments: list[str] = []
    seen_paragraphs: set[int] = set()
    for sdt in root.iter(f"{ns}sdt"):
        for content in sdt.iter(f"{ns}sdtContent"):
            for paragraph in content.iter(f"{ns}p"):
                paragraph_id = id(paragraph)
                if paragraph_id in seen_paragraphs:
                    continue
                seen_paragraphs.add(paragraph_id)
                if text := _docx_inline_text(paragraph).strip():
                    fragments.append(text)
    return fragments


def _sdt_coverage(text: str, fragments: list[str]) -> int:
    """对解析器输出中匹配到的规范化段落出现次数打分。"""
    output_paragraphs = Counter(
        normalized
        for line in text.splitlines()
        if (normalized := " ".join(line.split()))
    )
    fragment_counts = Counter(" ".join(fragment.split()) for fragment in fragments)
    return sum(
        len(fragment) * min(count, output_paragraphs[fragment])
        for fragment, count in fragment_counts.items()
    )


def extract_docx(docx_path: str) -> tuple[str, str]:
    # 校验置于各叶子解析器中（extract_docx_with_python_docx、
    # extract_docx_with_zipfile），这样无论实际由哪个解析器处理文件，
    # 校验都恰好运行一次，而不是此处一次、再加上最终回退到的解析器中的一次。
    print("Trying python-docx...", end=" ", flush=True)
    text = extract_docx_with_python_docx(docx_path)
    if text and text.strip():
        sdt_fragments = _docx_sdt_text_fragments(docx_path)
        if sdt_fragments is None or sdt_fragments:
            print("OK; SDT content control detected")
            print("Trying stdlib DOCX parser...", end=" ", flush=True)
            fallback_text = extract_docx_with_zipfile(docx_path)
            if fallback_text and (
                (_sdt_coverage(fallback_text, sdt_fragments) > _sdt_coverage(text, sdt_fragments))
                if sdt_fragments is not None
                else len(fallback_text.strip()) > len(text.strip())
            ):
                print("OK (more complete output)")
                return fallback_text, "zipfile-docx"
            print("keeping python-docx result")
        else:
            print("OK")
        return text, "python-docx"

    print("not available")
    print("Trying stdlib DOCX parser...", end=" ", flush=True)
    text = extract_docx_with_zipfile(docx_path)
    if text and text.strip():
        print("OK")
        return text, "zipfile-docx"

    print("FAILED")
    raise ExtractionError(
        "Could not extract text from DOCX.\n"
        "Install python-docx for best results:\n"
        "  pip3 install python-docx"
    )
