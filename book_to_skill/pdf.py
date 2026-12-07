from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections import Counter

from book_to_skill.sanitize import sanitize_extracted_text

_PART_HEADER = re.compile(r"^part\s+(?:\d+|[ivxlcdm]+)\b", re.IGNORECASE)

# 单独成行的裸页码：阿拉伯数字，或用于前言页码编号的那种罗马数字。
#
# 罗马数字分支直接描述规范数字的"形状"，而非列出可能出现的字母。
# `[ivxlcdm]{1,7}` 会匹配由这些字母构成的任意短词，因此 "MIX"、"CIVIL"、
# "DIM"、"MILD" 和 "VIVID" 一旦落在页面首个或最后一个非空行上就会被静默删除——
# 单词成行恰恰是篇名或醒目标题的样子。删除真实文本比残留一个数字更糟，
# 所以现在采用精确模式。
#
# 范围是 1-99，这正是前言所用的范围；因此 "c"/"d"/"m" 不再单独匹配，
# 孤立的 "C" 或 "M" 行现在会作为文本保留。
# `(?=[ivxl])` 是非空守卫：两个分组各自都是可选的，
# 没有它该模式会匹配空行。
_ROMAN_1_99 = r"(?=[ivxl])(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
_PDF_PAGE_NUM = re.compile(rf"^\s*(?:\d{{1,4}}|{_ROMAN_1_99})\s*$", re.IGNORECASE)
_PDF_HYPHEN_WRAP = re.compile(r"(\w)-\n(\w)")
# 文本层中带两个小数点的标记可能是丢失了可视间距的两个表格单元格。
# 它也可能是合法记法：只做标记，绝不插入猜测的分隔符或改动源文本。
_POSSIBLE_JOINED_DECIMALS = re.compile(r"(?<![\w.])\d+\.\d+\.\d+(?![\w.])")


def clean_pdftotext(text: str) -> str:
    """清理 pdftotext '-layout' 的输出（以换页符分隔页面）：丢弃
    重复的页眉/页脚和边缘页码，并拼接被连字符拆到两行的单词。"""
    pages = text.split("\f")
    if len(pages) >= 3:
        # 在超过半数页面上重复出现的首行/末行属于样板内容。
        edge = Counter()
        for p in pages:
            nb = [ln.strip() for ln in p.splitlines() if ln.strip()]
            if nb:
                edge[nb[0]] += 1
                # 在单行页面上，首行与末行是同一行。重复计数会让一页
                # 在下方"超过半数页面"的阈值中投出两票，于是四页中出现两次的
                # 篇分隔页会得到 4 票而非 2 票，从而被当作样板内容剥离。
                if len(nb) > 1:
                    edge[nb[-1]] += 1
        boiler = {ln for ln, c in edge.items() if c > len(pages) / 2}
        # #113 仅剥离页面边缘，从而保留与页眉完全相同的真实标题，
        # 这之所以奏效，是因为该标题位于页面中部。章节开篇则不然：
        # 它位于页面顶部，恰是页眉所在之处。因此当长章节的标题就是页眉时，
        # 每一份副本都在边缘，都会落入 `boiler`，真正的开篇便随页眉一同被删除——
        # 该章节随后从 detect_structure() 中消失，且没有任何日志。
        #
        # 对带数字的样板行保留边缘处的首次出现，其余丢弃：
        # 首次是开篇，其余是页眉。数字是判断信号，因为无编号的页眉
        # （"DESIGNING SYSTEMS"、"O'Reilly Media"）没有数字，
        # 因此这些页眉仍按原有逻辑全部移除。使用 str.isdigit() 而非仅 ASCII
        # 匹配，是为了让本提取器支持的天城文、孟加拉文等其他非 ASCII
        # 章节数字也计入其中。
        # ponytail：带编号的页眉（"Section 3.2"、"Smith 2019"）
        # 会残留一份副本；若此问题显现，可复用提取器自身的 _chapter_number，
        # 前提是无循环导入地引入它。
        numbered_boiler = {
            ln for ln in boiler if any(ch.isdigit() for ch in ln)
        }
        seen_numbered: set[str] = set()
        kept = []
        for p in pages:
            lines = p.splitlines()
            nb_idx = [i for i, ln in enumerate(lines) if ln.strip()]
            first = nb_idx[0] if nb_idx else None
            last = nb_idx[-1] if nb_idx else None
            for i, ln in enumerate(lines):
                # 页眉/页脚与页码只出现在页面边缘——这也正是 `boiler`
                # 唯一的采集位置。从每一行中移除样板字符串，
                # 意味着当页眉重复章节标题时（常见排版），
                # 页面中部的真实标题会随页眉一同被删除。
                if i in (first, last):
                    s = ln.strip()
                    if s in numbered_boiler and s not in seen_numbered:
                        seen_numbered.add(s)
                    elif s in boiler or _PDF_PAGE_NUM.match(s):
                        continue
                kept.append(ln)
        text = "\n".join(kept)
    else:
        text = text.replace("\f", "\n")
    # ponytail：朴素的连字符还原；可能把真正带连字符的跨行复合词
    # （"well-\nknown" -> "wellknown"）接在一起。若出现问题，可改用基于词典的拆分。
    return _PDF_HYPHEN_WRAP.sub(r"\1\2", text)


def extract_with_pdftotext(pdf_path: str) -> str | None:
    if not shutil.which("pdftotext"):
        return None
    try:
        pdf_path = os.path.abspath(pdf_path)
        result = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", pdf_path, "-"],
            capture_output=True, text=True, timeout=120,
            encoding="utf-8", errors="replace",
        )
        if result.returncode == 0 and result.stdout.strip():
            return clean_pdftotext(result.stdout)
    except Exception as e:
        print(f"  [warn] extract_with_pdftotext failed: {type(e).__name__}: {e}", file=sys.stderr)
    return None


def looks_image_only(pdf_path: str, pages: int = 5) -> bool:
    """对无可提取文本的 PDF 做尽力而为的预检。

    初始采样成本低。开头无文本并不能证明更长的文档就是纯图像的，
    因此在下结论前先检查其余页面。
    页数未知或探测失败时，交回常规提取链处理。
    """
    if not shutil.which("pdftotext"):
        return False
    try:
        result = subprocess.run(
            ["pdftotext", "-f", "1", "-l", str(pages), "-enc", "UTF-8", os.path.abspath(pdf_path), "-"],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
        )
        if result.returncode != 0 or result.stdout.strip():
            return False
        total_pages = count_pages(pdf_path)
        if total_pages <= 0:
            return False
        if total_pages <= pages:
            return True
        remaining = subprocess.run(
            ["pdftotext", "-f", str(pages + 1), "-enc", "UTF-8", os.path.abspath(pdf_path), "-"],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
        )
        return remaining.returncode == 0 and not remaining.stdout.strip()
    except Exception:
        return False


def count_pdf_images(pdf_path: str) -> int | None:
    """统计不同的嵌入图像（``pdfimages -list``）；文本提取不会读取其中任何一张。

    在多页上绘制的同一图像对象（如徽标）只计一次。内联图像没有对象 id，
    因此每次出现都计数。模板图像（1 位 ``/ImageMask`` 图像，常见于双色扫描）
    计入；``mask`` 与 ``smask`` 行属于另一图像，不计入。
    当 pdfimages 缺失或失败时返回 None，使计数保持未知，
    而不会被误读为零。"""
    if not shutil.which("pdfimages"):
        return None
    try:
        result = subprocess.run(
            ["pdfimages", "-list", os.path.abspath(pdf_path)],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
        )
    except Exception as e:
        print(f"  [warn] pdfimages -list failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None
    if result.returncode != 0:
        return None
    objects = set()
    inline = 0
    # 两行表头之后依次为：页码 类型 宽 高 颜色 分量 bpc 编码
    # 插值 对象-id 代次 ...；内联图像将 "[inline]" 打印为 id。
    for line in result.stdout.splitlines()[2:]:
        fields = line.split()
        if len(fields) < 11 or fields[2] not in ("image", "stencil"):
            continue
        if fields[10] == "[inline]":
            inline += 1
        elif len(fields) > 11:
            objects.add((fields[10], fields[11]))
    return len(objects) + inline


def extract_with_pypdf(pdf_path: str) -> str | None:
    try:
        import pypdf
        text_parts = []
        with open(pdf_path, "rb") as f:
            reader = pypdf.PdfReader(f)
            for page in reader.pages:
                try:
                    text_parts.append(page.extract_text() or "")
                except Exception:
                    text_parts.append("")
        # 用换页符连接各页，使 clean_pdftotext 不仅能还原连字符，
        # 还能剥离各页重复的页眉/页脚。
        return clean_pdftotext("\f".join(text_parts))
    except ImportError:
        return None
    except Exception as e:
        print(f"  [warn] extract_with_pypdf failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def extract_pypdf_page_records(pdf_path: str) -> list[dict] | None:
    """独立提取物理页面，用于可选的证据引用。

    此处有意与 ``extract_with_pypdf`` 分开：后者的跨页清理及其返回的全文本
    保持逐字节稳定。文本层的顺序既不是经过验证的表格布局，
    也不是 ``full_text.txt`` 中的偏移量。
    """
    try:
        import pypdf

        records = []
        with open(pdf_path, "rb") as stream:
            reader = pypdf.PdfReader(stream)
            for number, page in enumerate(reader.pages, start=1):
                reasons = []
                try:
                    raw = page.extract_text() or ""
                except Exception:
                    raw = ""
                    reasons.append("page_extraction_failed")
                text, removed = sanitize_extracted_text(raw)
                if removed:
                    reasons.append("sanitized_invisible_text")
                if not text.strip():
                    reasons.append("empty_page_text")
                if _POSSIBLE_JOINED_DECIMALS.search(text):
                    reasons.append("possible_joined_decimal_cells")
                records.append({
                    "physical_page": number,
                    "text": text,
                    "extraction_method": "pypdf",
                    "low_confidence_reasons": reasons,
                    "requires_manual_review": bool(reasons),
                })
        return records
    except ImportError:
        return None
    except Exception as exc:
        print(
            f"  [warn] extract_pypdf_page_records failed: "
            f"{type(exc).__name__}: {exc}", file=sys.stderr,
        )
        return None


def pdf_outline_titles(pdf_path: str) -> list[str]:
    """从 PDF 内嵌大纲（书签）中提取顶层标题；若无大纲或 pypdf 不可用则返回 []。
    带子项且为 "Part" 的顶层条目会被其子项替换，
    因此 "Part I > Chapter 1..7" 产出的是各章节而非各篇。"""
    try:
        import pypdf
        reader = pypdf.PdfReader(pdf_path)
        outline = reader.outline
    except Exception:
        return []
    titles = []
    for index, item in enumerate(outline):
        if isinstance(item, list):
            continue  # 前一条目的子项
        title = (getattr(item, "title", "") or "").strip()
        children = outline[index + 1] if index + 1 < len(outline) else None
        if _PART_HEADER.match(title) and isinstance(children, list):
            titles.extend(
                (c.title or "").strip() for c in children if not isinstance(c, list)
            )
        elif title:
            titles.append(title)
    return [t for t in titles if t]


def pdf_outline_all_titles(pdf_path: str) -> list[str]:
    """按文档顺序返回 PDF 大纲中的所有书签标题。"""
    try:
        import pypdf
        reader = pypdf.PdfReader(pdf_path)
        outline = reader.outline
    except Exception:
        return []
    if not outline:
        return []

    def walk(items: list) -> list[str]:
        titles: list[str] = []
        index = 0
        while index < len(items):
            item = items[index]
            if isinstance(item, list):
                titles.extend(walk(item))
                index += 1
                continue
            title = (getattr(item, "title", "") or "").strip()
            if title:
                titles.append(title)
            index += 1
            if index < len(items) and isinstance(items[index], list):
                titles.extend(walk(items[index]))
                index += 1
        return titles

    return walk(outline)


def extract_with_pdfminer(pdf_path: str) -> str | None:
    try:
        from pdfminer.high_level import extract_text
        text = extract_text(pdf_path)  # 已按页以换页符分隔
        return clean_pdftotext(text) if text else text
    except ImportError:
        return None
    except Exception as e:
        print(f"  [warn] extract_with_pdfminer failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def extract_with_docling(pdf_path: str) -> str | None:
    """使用 Docling 进行感知布局的提取。最适合含表格与代码的技术类图书。"""
    try:
        from docling.document_converter import DocumentConverter
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import PdfFormatOption
    except ImportError:
        return None

    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = False
    pipeline_options.do_table_structure = True

    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
        }
    )
    result = converter.convert(pdf_path)
    return result.document.export_to_markdown()


def count_pages(pdf_path: str) -> int:
    """使用逐级更安全的回退方案返回 PDF 的页数。"""
    # 先尝试 pdfinfo。
    if shutil.which("pdfinfo"):
        try:
            pdf_path = os.path.abspath(pdf_path)
            result = subprocess.run(
                ["pdfinfo", "-enc", "UTF-8", pdf_path],
                capture_output=True,
                text=True,
                encoding="utf-8", errors="replace",
                timeout=15,
            )
            for line in result.stdout.splitlines():
                if line.startswith("Pages:"):
                    return int(line.split(":")[1].strip())
        except Exception:
            # 可选的 pdfinfo 查询失败或返回非数字输出；继续尝试 Python 回退方案。
            pass

    # 回退：用 pypdf 统计页数。
    try:
        import pypdf

        with open(pdf_path, "rb") as f:
            return len(pypdf.PdfReader(f).pages)
    except Exception:
        pass

    # 最终回退：pdfminer.extract_text() 用换页符保留页面边界，
    # 因此无需额外的 PDF 页数统计依赖即可推导出页数。
    try:
        from pdfminer.high_level import extract_text

        text = extract_text(pdf_path)
        if text:
            return text.count("\f") + (0 if text.endswith("\f") else 1)
    except Exception:
        # 所有页数统计方法都是尽力而为；保留历史上返回 0 的行为。
        pass

    return 0
