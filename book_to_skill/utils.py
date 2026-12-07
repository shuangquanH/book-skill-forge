from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import statistics
import sys
import tempfile
from collections import Counter

import shutil
import zipfile
from pathlib import Path

from book_to_skill.exceptions import ExtractionError

from book_to_skill.config import (
    OUTPUT_DIR,
    OUTPUT_TEXT,
    OUTPUT_META,
    WORDS_PER_TOKEN,
    CJK_CHARS_PER_TOKEN,
    SUPPORTED_EXTENSIONS,
    TEXT_EXTENSIONS,
    HTML_EXTENSIONS,
    CALIBRE_EBOOK_EXTENSIONS,
    supported_formats_message,
)
from book_to_skill.dependencies import (
    normalize_install_mode,
    prepare_dependencies,
    run_dependency_check,
)
from book_to_skill.text import read_text_file
from book_to_skill.html import extract_html_file
from book_to_skill.docx import extract_docx
from book_to_skill.rtf import extract_rtf
from book_to_skill.calibre import extract_with_ebook_convert
from book_to_skill.pdf import (
    _PART_HEADER,
    extract_with_docling,
    extract_with_pdftotext,
    extract_with_pypdf,
    extract_with_pdfminer,
    extract_pypdf_page_records,
    looks_image_only,
    count_pages,
    count_pdf_images,
    pdf_outline_titles,
    pdf_outline_all_titles,
)
from book_to_skill.epub import (
    extract_with_ebooklib,
    extract_with_zipfile,
    count_epub_chapters,
    count_epub_images,
)
from book_to_skill.sanitize import sanitize_extracted_text


# 封面与装饰性图片在文学类书籍中很常见，因此仅当源文档包含超过五张图片时，
# 才提示图片被丢弃。
_IMAGE_NOTICE_THRESHOLD = 5


def report_dropped_images(filename: str, images_dropped: int | None) -> int | None:
    """当源文档包含足够多的图片、丢弃会造成影响时发出警告。"""
    if images_dropped is not None and images_dropped > _IMAGE_NOTICE_THRESHOLD:
        print(
            f"  [warn] {filename} contains {images_dropped} image(s); "
            "their content is not extracted",
            file=sys.stderr,
        )
    return images_dropped


# CJK 码点：表意文字及其扩展、假名、谚文、CJK 标点以及
# 全角形式。这些字符不以空白分隔，因此对中文/日文书籍按“单词”计数会
# 将其压缩成寥寥几个 token；应直接按字符计数。
#
# 最后一个区间是第 2、3 平面（U+20000-U+3FFFF），即表意文字
# 增补平面；这里整段取用而非逐块枚举，
# 以免未来的扩展区像扩展 H 那样被静默漏掉
# （U+31350-U+323AF）。该区间内没有任何非表意字符：emoji、
# 数学字母数字符号与区域指示符都位于第 1 平面，
# 不在本区间内。文言文、粤语、中国香港与
# 中国台湾的地名/人名，以及日本的人名用汉字的字形均取自该区间。若不包含它，
# 这些字符会落入按空白分词的分支，在该分支中连续无空格的
# 一串字符会被视为一个“单词”：与 #103 在 BMP 中修复的问题相同，
# 低估约 1000 倍，只不过发生在更高一个平面。
# 包含康熙部首区间（U+2F00-U+2FDF），是因为部分中文
# 电子书会用部首字形呈现普通汉字——如将“网”写作 ⽹（U+2F79）、将“大”写作 ⼤
# （U+2F24）、将“一”写作 ⼀（U+2F00）——全文均如此；
# 若不包含该区间，这类书籍仍会落入按空白分词的分支。
_CJK_RE = re.compile(
    r"[⼀-⿟　-〿぀-ヿ㐀-䶿一-鿿"
    r"가-힣豈-﫿＀-￯"
    r"\U00020000-\U0003FFFF]"
)


def estimate_tokens(text: str) -> int:
    """使用确定性启发式估算 ``text`` 的 token 数。

    拉丁字母/以空白分隔的文本按单词计数（``words /
    WORDS_PER_TOKEN``——项目长期沿用的比例）。CJK 字符直接按
    ``CJK_CHARS_PER_TOKEN`` 计数，因为它们很少或完全不含空白；
    否则无空格的中文/日文书籍会被估算为仅有几个 token，
    成本预估将低估约 1000 倍。有意保持无第三方依赖，
    以确保同一本书始终得到相同的结果。
    """
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    if not cjk:
        return int(len(text.split()) / WORDS_PER_TOKEN)
    latin_words = len(_CJK_RE.sub(" ", text).split())
    return int(latin_words / WORDS_PER_TOKEN + cjk / CJK_CHARS_PER_TOKEN)


# 显式章节标题："Chapter 5"、"Capítulo 5: ..."、"Chapter 1. Intro"。
# 还包含法语/德语/意大利语/荷兰语/越南语的章节词（chapitre/kapitel/
# capitolo/hoofdstuk/chương），与同时新增的 ToC 语言保持一致。"ch.?"
# 放在最后，以便更长的词完整匹配。捕获编号（限制为
# 1..99，从而排除 "2025." 这类年份）及其后同一行的内容，以便
# 排除散文正文。
_EXPLICIT_CHAPTER = re.compile(
    r"^\s*(?:chapter|unit|lesson|module|lecture|part|chapitre|kapitel|cap[ií]tulo|capitolo|hoofdstuk|chương|ch\.?)\s*(?:(\d{1,2})|(?P<roman>[IVXLCDMivxlcdm]{1,7}))\b(?P<rest>.*)$",
    re.IGNORECASE,
)
# 标题中的编号后应接行尾、标点（“. : - —”）或
# 首字母大写的标题词。小写续写（“Chapter 6 explores...”、
# “Chapter 8 are relevant...”）属于正文/交叉引用，而非标题。
# 大写字符类采用 À-Þ，以识别以 Ü/Û 开头的标题（德语中很常见，例如 “Überblick”）。
_HEADING_TAIL = re.compile(r"^\s*$|^\s*[.:\-—–]|^\s+(?![a-z])")
# 去除 Markdown/AsciiDoc 标记后使用相同的尾部规则。此处的小写词
# 是标题（"## Chapter 1 title"），而非上面规则要拒绝的裸行交叉引用
# （"Chapter 6 explores..."）。
_MARKED_LOWER_TITLE = re.compile(r"^\s+\S")
# 以句号开头的尾部——例如 "Chapter 4. References are
# indicated by the `&` symbol…"、"Chapter 17.) We have seen…"——是受列宽限制而折行的
# 正文，除非它读起来像标题。以下两种形态基于
# Rust Book 源码（rust-lang/book，MIT OR Apache-2.0，112 个文件）测量：在这些文件中，
# 数字扫描接受了 13 行，其中每一行都是正文或代码：
#   * 10-14 个单词的分句（"Chapter 4. References are indicated by the `&`"
#     symbol and borrow the value they"）；以及
#   * 单独的 "Chapter 6."，用于结束上一行开始的句子。
# 本仓库 fixtures 与测试中最长的句号尾部标题为 5 个
# 单词（"Chapter 1. Introduction to Building AI"）。（Issue #237）
_PERIOD_TAIL = re.compile(r"^\s*\.[)\"'”’\]]*(\s|$)")
_TAIL_WORD = re.compile(r"[^\s]*[0-9A-Za-z][^\s]*")
_TITLE_TAIL_MAX_WORDS = 8
# 表示句子/段落结束的行。当上一行并非以此结束时，
# 下一行是其延续，而不是新标题的开始。
_SENTENCE_END = re.compile(r"[.!?…:;\"'”’)\]]\s*$")


# 罗马数字章节标题："I: Loomings"、"II. The Carpet-Bag"。
# 行首单独出现大写形式是安全的——没有常见英文单词是合法的
# 大写罗马数字。小写形式（"i: Loomings"）仅在
# Markdown 标题中接受（"## i. introduction"），以避免恰好是合法罗马数字的
# 单词造成误报（"vi: the editor" → 6）。
_ROMAN_HEAD = re.compile(r"^\s*([IVXLCDM]+)\s*[:.]\s+[A-ZÀ-Þ0-9\"“(]")
_LC_MD_ROMAN = re.compile(r"^\s*#{1,6}\s+([ivxlcdm]+)\s*[:.]\s+[A-Za-zÀ-Þ\"“(]")
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}

# 可选的 Markdown / AsciiDoc 标题前缀（"## Chapter 1"、"== Section"）。
# 在 _chapter_number() 中作为第二轮处理剥离，以免影响已能内联处理前缀的
# CJK/泰语/韩语匹配器。（Issue #91）
_MD_HEADING_PREFIX = re.compile(r"^(#{1,6}|={1,6})\s+")

# 中文章节标题。两种常见形式：
#   1. 显式形式 "第N章" / "第 3 回" / "第十二节" / "第一讲"——第 + 数字 +
#      章节量词（章回卷节篇讲）；
#   2. 由 CJK 序数词加分隔符引导的 Markdown 标题，例如
#      "## 一 · 缘起" 或 "## 第一讲"——常见于 CJK 电子书与讲义。
# 仅限 CJK 数字，因此上方的拉丁/罗马数字检测完全不受影响
# （例如 "## 5 Setup" 在此仍不会被当作标题）。detect_structure()
# 会按编号去重，因此 "##" 标题与重复的 "###" 子序号会合并
# 为同一个章节。
_CN_NUM_VALUES = {
    "〇": 0, "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_NUM_UNITS = {"十": 10, "百": 100, "千": 1000}
_CN_NUM_CLASS = "〇零一二两三四五六七八九十百千"

# 康熙部首数字 → CJK 表意数字。部分中文电子书
# （例如某些阅读器平台）会用 U+2F00 区块中的康熙部首来编码数字，
# 而非 CJK 统一表意文字——例如 "第⼀章" 使用
# U+2F00（⼀）而非 U+4E00（一）。NFKC 不会映射这些字符，因此需在章节检测前
# 显式规范化。仅列出存在对应康熙部首形式的数字
# （三/四/五/六/七/九没有部首形式）。
_KANGXI_NUMERAL_TRANS = {
    0x2F00: ord("一"),  # ⼀ KANGXI RADICAL ONE
    0x2F06: ord("二"),  # ⼆ KANGXI RADICAL TWO
    0x2F0B: ord("八"),  # ⼋ KANGXI RADICAL EIGHT
    0x2F17: ord("十"),  # ⼗ KANGXI RADICAL TEN
}
# 全角阿拉伯数字（U+FF10–U+FF19）在日文排版中很常见，
# 例如 "第１章"。int() 已经能够解析它们（str.isdigit() 为 True），因此只需
# 正则表达式的字符类接受这些数字即可。
_FW_DIGITS = "０-９"
_CN_CHAPTER = re.compile(rf"^\s*第\s*([0-9{_FW_DIGITS}{_CN_NUM_CLASS}]+)\s*[章回卷节篇讲]")
_MD_CN_HEADING = re.compile(rf"^#{{1,6}}\s+第?\s*([{_FW_DIGITS}{_CN_NUM_CLASS}]+)\s*[·、.:：章回卷节篇讲]")

# 泰语章节标题："บทที่ 3"、"บทที่ ๑๒"、"ตอนที่ ๘๗"、"ภาคที่ 2"。
# 泰语数字（U+0E50-U+0E59）与阿拉伯数字一样是位置计数——与上述中文
# 数字不同，它们无需单位组合，只需重映射数字。支持可选的
# Markdown "#" 前缀，以便在转换后的电子书中识别 "## บทที่ ๑"。
_TH_DIGITS = "๐-๙"
_TH_DIGIT_MAP = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_TH_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?(?:บทที่|ตอนที่|ภาคที่|บท|ตอน|ภาค)\s*([0-9{_TH_DIGITS}]+)\b"
)

# 印地语（天城文）章节标题："अध्याय 1"、"अध्याय १"、"## अध्याय 2"。
# अध्याय（"章节"）+ 数字。天城文数字（U+0966-U+096F）与阿拉伯数字一样
# 是位置计数，因此与泰语相同，只需重映射数字，无需组合。
# 支持可选的 Markdown "#" 前缀，以便在转换后的电子书中识别 "## अध्याय १"。
# 仅限数字形式（不包括 "पहला अध्याय" 这类文字序数），并要求
# 后接数字，以避免仅包含 अध्याय 一词的正文被误匹配。
_HI_DIGITS = "०-९"
_HI_DIGIT_MAP = str.maketrans("०१२३४५६७८९", "0123456789")
_HI_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?अध्याय\s*([0-9{_HI_DIGITS}]+)\b"
)

# 孟加拉语章节标题："অধ্যায় 1"、"অধ্যায় ১"、"## অধ্যায় 2"。
# অধ্যায়（"章节"）+ 数字。孟加拉语数字（U+09E6-U+09EF）与上述
# 天城文数字一样是位置计数，因此只需重映射数字。支持可选的 Markdown
# "#" 前缀，以便在转换后的电子书中识别 "## অধ্যায় ১"。要求后接数字
# 可避免仅包含 অধ্যায় 一词的正文被误匹配。
_BN_DIGITS = "০-৯"
_BN_DIGIT_MAP = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_BN_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?অধ্যায়\s*([0-9{_BN_DIGITS}]+)\b"
)

# 奥迪亚语章节标题："ଅଧ୍ୟାୟ 1"、"ଅଧ୍ୟାୟ ୧"、"## ଅଧ୍ୟାୟ 2"。
# ଅଧ୍ୟାୟ（"章节"）+ 数字。与孟加拉语放在一起，因为两者都属于
# 东婆罗米文字且词形相近，但两种文字位于不同的
# 区块（奥迪亚语 U+0B00-U+0B7F，孟加拉语 U+0980-U+09FF），因此两个模式
# 不会看到对方的文本。奥迪亚语数字（U+0B66-U+0B6F）是位置计数，因此
# 只需重映射数字。要求后接数字可避免仅使用
# 词形变化形式的正文（如 "ଅଧ୍ୟାୟରେ"，带方位格后缀）被误匹配。
_OR_DIGITS = "୦-୯"
_OR_DIGIT_MAP = str.maketrans("୦୧୨୩୪୫୬୭୮୯", "0123456789")
_OR_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?ଅଧ୍ୟାୟ\s*([0-9{_OR_DIGITS}]+)\b"
)

# 泰米尔语章节标题："அத்தியாயம் 1"、"அத்தியாயம் ௧"、"## அத்தியாயம் 2"。
# அத்தியாயம்（"章节"）+ 数字。泰米尔语数字（U+0BE6-U+0BEF）与上述
# 天城文/孟加拉语区块一样是位置计数，因此只需重映射数字。
# 支持可选的 Markdown "#" 前缀。要求后接数字可避免仅使用
# 该词（或如 "அத்தியாயத்தில்" 这类词干不同的屈折形式）的正文
# 被误匹配。
_TA_DIGITS = "௦-௯"
_TA_DIGIT_MAP = str.maketrans("௦௧௨௩௪௫௬௭௮௯", "0123456789")
_TA_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?அத்தியாயம்\s*([0-9{_TA_DIGITS}]+)\b"
)

# 僧伽罗语章节标题："පරිච්ඡේදය 1"、"අධ්‍යාය ෨"、"## පරිච්ඡේදය 2"。
# 使用了两个词：පරිච්ඡේදය 与梵语借词 අධ්‍යාය。与
# 泰米尔语相邻，因为它是斯里兰卡的另一种文字。现代僧伽罗语用 ASCII
# 数字印刷；为历史文本包含 Lith 数字（U+0DE6-U+0DEF），
# 并与其他印度文字区块一样进行重映射。
#
# අධ්‍යාය 中的连接符被设为可选匹配，这是有意为之：该词
# 在 ධ්‍ය 合字内部带有 ZERO WIDTH JOINER，但
# sanitize_extracted_text() 会在 detect_structure() 运行前剥离 U+200D，因此
# 到达此模式的拼写不含连接符，尽管每个真实
# 源文件都有。"\u200d?" 可同时匹配两者，使该模式在
# 未经清洗就调用 _chapter_number() 的场景下仍然有效。
#
# අධ්‍යාය 与天城文 अध्याय、古吉拉特语 અધ્યાય 以及
# 古木基文 ਅਧਿਆਇ 的转写相同，但僧伽罗语位于 U+0D80-U+0DFF，这些区块
# 均不与其重叠，因此各匹配器不会看到对方的文本。要求后接数字
# 可避免仅对词做屈折变化的正文（"පරිච්ඡේදයේ"、"අධ්‍යායේ"）被误匹配。
_SI_DIGITS = "෦-෯"
_SI_DIGIT_MAP = str.maketrans("෦෧෨෩෪෫෬෭෮෯", "0123456789")
_SI_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?(?:පරිච්ඡේදය|අධ්\u200d?යාය)\s*([0-9{_SI_DIGITS}]+)\b"
)

# 泰卢固语章节标题："అధ్యాయము 1"、"అధ్యాయం ౧"、"## అధ్యాయం 2"。
# 该章节词有两种常见拼写——అధ్యాయము（正式）与 అధ్యాయం
# （现代），词干同为 అధ్యాయ——因此两种词尾都予以匹配。泰卢固语数字
# （U+0C66-U+0C6F）与上述其他印度文字区块一样是位置计数，因此只需
# 重映射数字。要求完整词后接数字可避免正文（或使用
# 不同后缀的屈折形式，如 "అధ్యాయంలో"）被误匹配。
_TE_DIGITS = "౦-౯"
_TE_DIGIT_MAP = str.maketrans("౦౧౨౩౪౫౬౭౮౯", "0123456789")
_TE_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?అధ్యాయ(?:ము|ం)\s*([0-9{_TE_DIGITS}]+)\b"
)

# 卡纳达语章节标题："ಅಧ್ಯಾಯ 1"、"ಅಧ್ಯಾಯ ೧"、"## ಅಧ್ಯಾಯ 2"。
# ಅಧ್ಯಾಯ（"章节"）+ 数字。卡纳达语数字（U+0CE6-U+0CEF）与上述
# 其他印度文字区块一样是位置计数，因此只需重映射数字。要求
# 词后接数字可避免仅使用屈折形式的正文
# （"ಅಧ್ಯಾಯದಲ್ಲಿ"，带格后缀）被误匹配。
_KN_DIGITS = "೦-೯"
_KN_DIGIT_MAP = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")
_KN_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?ಅಧ್ಯಾಯ\s*([0-9{_KN_DIGITS}]+)\b"
)

# 马拉雅拉姆语章节标题："അധ്യായം 1"、"അധ്യായം ൧"、"## അദ്ധ്യായം 2"。
# 该章节词有两种常见拼写——അധ്യായം（现代）与 അദ്ധ്യായം
# （旧式 ദ്ധ 拼写），仅在合字上不同——因此两种词干都予以匹配。
# 马拉雅拉姆语数字（U+0D66-U+0D6F）与上述其他印度文字区块一样
# 是位置计数，因此只需重映射数字。要求完整词
# （包括末尾的 ം）后接数字，可避免仅使用
# "അധ്യായത്തിൽ" 这类屈折形式的正文被误匹配。
_ML_DIGITS = "൦-൯"
_ML_DIGIT_MAP = str.maketrans("൦൧൨൩൪൫൬൭൮൯", "0123456789")
_ML_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?അ(?:ധ്|ദ്ധ്)യായം\s*([0-9{_ML_DIGITS}]+)\b"
)

# 古吉拉特语章节标题："પ્રકરણ 1"、"અધ્યાય ૧"、"## પ્રકરણ 2"。
# 古吉拉特语用两个不同的词表示"章节"——પ્રકરણ（现代书籍中常见）
# 与 અધ્યાય（古典/宗教著作）——因此两者都匹配。અધ્યાય 与
# 天城文 अध्याय（上述印地语区块）转写相同，但码点不同
# （U+0A85.. 与 U+0905..），因此两种文字不会冲突。古吉拉特语
# 数字（U+0AE6-U+0AEF）与上述其他印度文字区块一样是位置计数，因此
# 只需重映射数字。与马拉雅拉姆语不同，其屈折形式保留
# 整个词（"પ્રકરણમાં" 即原词 + માં），因此要求其后紧跟数字
# 才能避免正文被误匹配。
_GU_DIGITS = "૦-૯"
_GU_DIGIT_MAP = str.maketrans("૦૧૨૩૪૫૬૭૮૯", "0123456789")
_GU_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?(?:પ્રકરણ|અધ્યાય)\s*([0-9{_GU_DIGITS}]+)\b"
)

# 旁遮普语（古木基文）章节标题："ਕਾਂਡ 1"、"ਅਧਿਆਇ ੧"、"## ਕਾਂਡ 2"。
# 与上述古吉拉特语类似，旁遮普语用两个不同的词表示"章节"——ਕਾਂਡ
# （书籍中常用）与 ਅਧਿਆਇ——因此两者都匹配。ਅਧਿਆਇ 形似古吉拉特语
# અધ્યાય 与天城文 अध्याय，但三种文字互不重叠（古木基文
# U+0A00-U+0A7F、古吉拉特语 U+0A80-U+0AFF、天城文 U+0900-U+097F），因此三者
# 模式不会看到对方的文本。古木基文数字（U+0A66-U+0A6F）
# 是位置计数，因此只需重映射数字。要求词后紧跟数字
# 可避免正文被误匹配，无论其在词后使用
# 后置词（"ਕਾਂਡ ਵਿੱਚ"）还是词形变化（"ਕਾਂਡਾਂ"）。
_PA_DIGITS = "੦-੯"
_PA_DIGIT_MAP = str.maketrans("੦੧੨੩੪੫੬੭੮੯", "0123456789")
_PA_CHAPTER = re.compile(
    rf"^\s*(?:#{{1,6}}\s+)?(?:ਕਾਂਡ|ਅਧਿਆਇ)\s*([0-9{_PA_DIGITS}]+)\b"
)

# 俄语（西里尔文）章节标题："Глава 1"、"ГЛАВА 12"、"## Глава 2"。
# "Глава"（"章节"）+ 数字。西里尔文使用普通阿拉伯数字，因此——
# 与上述天城文/孟加拉语区块不同——无需重映射数字。之所以
# 使用专用匹配器（而非把该词加入 _EXPLICIT_CHAPTER），
# 是因为该分支仅支持拉丁词，且即使加入，其编号仍会在那里被读取。
# 要求空白后接数字，可避免仅使用
# 词形变化形式的正文（"В этой главе…"、"Главная страница"）被误匹配。
_RU_CHAPTER = re.compile(r"^\s*(?:#{1,6}\s+)?глава\s+([0-9]+)\b", re.IGNORECASE)

# 希腊语章节标题："Κεφάλαιο 1"、"ΚΕΦΑΛΑΙΟ 12"、"## Κεφάλαιο 2"。
# "Κεφάλαιο"（"章节"）+ 数字。希腊语使用普通阿拉伯数字，因此与
# 上述俄语区块一样无需重映射数字。第 4 个字母写作
# [άα]，因为希腊语全大写时会去掉重音（"ΚΕΦΑΛΑΙΟ" 中是普通 Α 而非 Ά），
# 仅靠大小写折叠无法连接 Ά↔Α。要求空白后接数字
# 可避免仅使用该词（还包括 "capital"、"Το κεφάλαιο αυτό…"）的正文
# 被误匹配。
_EL_CHAPTER = re.compile(r"^\s*(?:#{1,6}\s+)?κεφ[άα]λαιο\s+([0-9]+)\b", re.IGNORECASE)

# 希伯来语章节标题："פרק 1"、"פרק 12"、"## פרק 2"。
# פרק（"章节"）+ 数字。希伯来语无大小写之分，并使用普通阿拉伯
# 数字，因此既无需大小写折叠，也无需数字重映射。从右向左书写
# 不影响该模式：正则读取的是文件中存储的逻辑顺序，
# 即 פ-ר-ק 后接数字；sanitize_extracted_text() 会在 detect_structure() 看到该行前
# 移除所有双向控制符（RLM/RLE/PDF）。要求
# 空白后接数字可避免正文误匹配——该词还可表示
# "关节"，且带前缀及复数形式（"בפרק"、"פרקים"）后面不接
# 数字。宗教文本中常见的 Gematria 编号（"פרק א"）属于另一套
# 字母到数字的映射，此处有意不予处理。
_HE_CHAPTER = re.compile(r"^\s*(?:#{1,6}\s+)?פרק\s+([0-9]+)\b")

# 亚美尼亚语章节标题："Գլուխ 1"、"ԳԼՈՒԽ 12"、"## Գլուխ 2"。
# "Գլուխ"（"章节"）+ 数字，使用普通阿拉伯数字，因此无需
# 重映射。亚美尼亚语区分大小写，且与上述希腊语不同，其大小写映射
# 可精确往返（"Գլուխ".upper() == "ԳԼՈՒԽ" 逐字母对应），因此单纯的
# re.IGNORECASE 已足够，无需字母字符类。该词还可表示
# "头部"，因此通过要求*空白*后接数字来把关：
# 屈折形式会省略词干元音 ու（"գլխում"），因而没有相同前缀；
# 复数形式则保留原词，这正是 \s+ 的重要性所在——它阻止
# "Գլուխներ 5"（"chapters 5"）被读作第 5 章。
_HY_CHAPTER = re.compile(r"^\s*(?:#{1,6}\s+)?գլուխ\s+([0-9]+)\b", re.IGNORECASE)

# 格鲁吉亚语章节标题："თავი 1"、"ᲗᲐᲕᲘ 12"、"## თავი 2"。
# "თავი"（"章节"）+ 数字，使用普通阿拉伯数字，因此无需
# 重映射。格鲁吉亚语看似无大小写之分，但有第二种格：Mtavruli
# 大写字母（U+1C90-U+1CBF）用于全大写样式，Unicode 将其与
# Mkhedruli 配对，因此 re.IGNORECASE 可桥接两者（"თავი".upper() == "ᲗᲐᲕᲘ"），无需
# 显式分支。与上述亚美尼亚语 "Գլուխ" 类似，该词也可表示
# "头部"，因此通过要求空白后接数字来把关：屈折
# 形式会改变词尾（"თავში"，"in the chapter"），而复数保留
# 原词，这正是 \s+ 的重要性——它阻止 "თავები 5"（"chapters 5"）
# 被读作第 5 章。
_KA_CHAPTER = re.compile(r"^\s*(?:#{1,6}\s+)?თავი\s+([0-9]+)\b", re.IGNORECASE)

# 韩语章节标题："제1장 총칙"、"## 제4장 근로시간과 휴식"、"제6장의2 …"。
# 제 + 阿拉伯数字 + 量词（장 章 / 편 部 / 절 节 / 관
# 小节），并带有可选的 "의N" 分支后缀，韩国法条用它表示
# 插入章节（제6장의2）。现代韩语用阿拉伯数字编号章节，
# 因此与中文分支不同，无需数字组合。支持可选的 Markdown
# "#" 前缀，以便在转换后的电子书中识别 "## 제1장"。
#
# 尾部组是 _HEADING_TAIL 的韩语对应实现：韩语没有字母
# 大小写，因此现有的"首字母大写的标题词"判断不适用。
# 要求行尾、标点或"空白后接内容"，正是区分
# 标题与正文交叉引用的依据，因为韩语助词直接附着
# 在名词后（"제5장에서"、"제2장의"），中间没有空格。
_KO_CHAPTER = re.compile(
    r"^\s*(?:#{1,6}\s+)?제\s*([0-9]+)\s*[장편절관](?:\s*의\s*[0-9]+)?(?:\s*$|[.:\-]|\s+\S)"
)

# 波斯语章节标题："فصل ۱"、"فصل اول"、"بخش ۲: مفاهیم"、
# "فصل بیست و یکم"、"فصل سی و چهارمخداحافظ…"（长形式上 PDF 粘连）。
# 标签为 فصل / بخش。数字可以是 ASCII、波斯数字（U+06F0–U+06F9）或
# 阿拉伯-印度数字（U+0660–U+0669）；int() 三者均可解析。文字数字使用一个
# 小型序数表（1–34），并采用最长前缀匹配，使复合词
# （"بیست و یکم"）与十几（"یازدهم"）易于维护。Markdown "#" 前缀
# 由 `_chapter_number` 的第二轮处理（Issue #91）。
#
# 尾部规则（波斯语没有字母大小写，无法使用拉丁风格的 `_HEADING_TAIL`）：
#   - 数字形式：行尾 / 标点 / 带空格的标题（韩语风格）；
#   - 1–10 的短文字序数：要求分隔符（空格、标点、ZWNJ 或行尾），
#     以免 "فصل اولویت‌ها" / "فصل اولیه" 被读作第 1 章；
#   - 十几与复合序数：还允许标题字母直接粘连——PDF 提取器
#     常会丢失空格，而较长的序数不太可能是某个单词的前缀。
_FA_DIGITS = "۰-۹٠-٩"  # Persian then Arabic-Indic
_FA_ONES = (
    "اول", "دوم", "سوم", "چهارم", "پنجم", "ششم", "هفتم", "هشتم", "نهم", "دهم",
)
# 用于 "بیست و" / "سی و" 之后的个位词（用 یکم，不用 اول）。
_FA_COMPOUND_ONES = (
    "یکم", "دوم", "سوم", "چهارم", "پنجم", "ششم", "هفتم", "هشتم", "نهم",
)
_FA_TEENS = (
    "یازدهم", "دوازدهم", "سیزدهم", "چهاردهم", "پانزدهم",
    "شانزدهم", "هفدهم", "هجدهم", "نوزدهم",
)
# 阿拉伯语章节标题："الفصل 1"、"الفصل ١"、"الفصل الأول"、"الباب الثالث"、"باب ٢"。
# 阿拉伯语复用上方的波斯语匹配器，而非另建一个：两种
# 语言共享文字*和*章节词 فصل，因此无法通过区块判断像
# 婆罗米模式区分奥迪亚语与孟加拉语那样将二者分开。阿拉伯语
# 增加的是定冠词——"الفصل" 是标准标题形式，
# 而 ال 正是波斯语标签不接受的部分——此外还有 باب（"门"），
# 它是古典与宗教著作中的章节词。
#
# 拼写变体（أ/إ/آ 写作 ا，ى 写作 ي）由 _AR_FOLD 归一，而非
# 逐一列举，因此表中每个数字只保留一条。该归一是
# 逐码点进行的，因此匹配偏移量仍然有效，也不会干扰
# 波斯语：没有任何波斯语序数键包含这四个字母，而且
# 波斯语的 ی（U+06CC）与阿拉伯语的 ي（U+064A）是不同码点。
#
# 上限：1-20。更高的复合形式（"الحادي والعشرون"）可在需要时
# 沿用与波斯语复合序数相同的循环结构。
_AR_ONES = (
    "الاول", "الثاني", "الثالث", "الرابع", "الخامس",
    "السادس", "السابع", "الثامن", "التاسع", "العاشر",
)
# 11-19 由个位数 + عشر 构成，例外是 11 用 الحادي 而非 الاول。
_AR_TEEN_ONES = ("الحادي",) + _AR_ONES[1:9]
_AR_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي"})

# 两种语言中的 1-10：短到足以作为普通单词的前缀，
# 例如 "فصل اولیه"、"الفصل الاولى"，因此其后必须有分隔符。
_FA_ONES_SET = frozenset(_FA_ONES + _AR_ONES)
# 短文字序数（1–10）之后：行尾、空白、标点或 ZWNJ。
_FA_SHORT_ORDINAL_TAIL = re.compile(r"^(?:$|\s|[.:\-—–：]|\u200c)")


def _fa_ordinal_map() -> dict[str, int]:
    """波斯语序数 1–34 与阿拉伯语序数 1–20，含拼写变体。"""
    m: dict[str, int] = {}
    for i, w in enumerate(_FA_ONES, 1):
        m[w] = i
    for i, w in enumerate(_FA_TEENS, 11):
        m[w] = i
    m["هیجدهم"] = 18  # common alternate spelling of هجدهم
    # 仅收录连写的 "بیستم"——"بیست ام" / "بیست‌ام" 并非常见拼写
    # （不同于 30 的 "سی ام" / "سی‌ام"），因此有意不建立映射。
    m["بیستم"] = 20
    m["سی ام"] = 30
    m["سی‌ام"] = 30  # 波斯语排版中常见的 ZWNJ 拼写
    for i, w in enumerate(_FA_COMPOUND_ONES, 1):
        m[f"بیست و {w}"] = 20 + i
        m[f"سی و {w}"] = 30 + i
    # 阿拉伯语序数 1-20，采用 _AR_FOLD 规范化后的拼写。
    for i, w in enumerate(_AR_ONES, 1):
        m[w] = i
    for i, w in enumerate(_AR_TEEN_ONES, 11):
        m[f"{w} عشر"] = i
    m["العشرون"] = 20
    m["العشرين"] = 20  # 间接格形式，在标题中同样常见
    # sanitize_extracted_text() 会剥离 U+200C（它被视作提示注入填充符），
    # 且发生在 detect_structure() 运行之前，因此带 ZWNJ 的键永远无法通过
    # 管线到达。为每个这样的键同时注册剥离后的拼写，
    # 使排版形式与检测实际接收到的形式都能
    # 解析为相同的章节号。
    for key, value in list(m.items()):
        m.setdefault(key.replace("\u200c", ""), value)
    return m


_FA_ORDINALS = _fa_ordinal_map()
# 最长优先，使 "چهاردهم" 优先于 "چهارم"，"بیست و یکم" 优先于任何更短的匹配。
_FA_ORDINAL_KEYS = sorted(_FA_ORDINALS, key=len, reverse=True)
_FA_LABEL_REST = re.compile(r"^\s*(?:ال)?(?:فصل|بخش|باب)\s+(.*)$")
_FA_DIGIT_HEAD = re.compile(rf"^([0-9{_FA_DIGITS}]+)(.*)$")
# 数字形式：与韩语的尾部防护思路相同（没有拉丁字母大小写可依赖）。
_FA_DIGIT_TAIL = re.compile(r"^(?:\s*$|[.:\-—–：]|\s+\S)")


def _fa_chapter_number(s: str) -> int | None:
    """返回波斯语/阿拉伯语的章节号（1–99 的数字 / 文字序数），否则返回 None。"""
    m = _FA_LABEL_REST.match(s)
    if not m:
        return None
    rest = m.group(1)
    dm = _FA_DIGIT_HEAD.match(rest)
    if dm:
        n = int(dm.group(1))
        if 1 <= n <= 99 and _FA_DIGIT_TAIL.match(dm.group(2)) is not None:
            return n
        return None
    rest = rest.translate(_AR_FOLD)
    for key in _FA_ORDINAL_KEYS:
        if not rest.startswith(key):
            continue
        tail = rest[len(key):]
        # 1–10 的短序数需要分隔符；十几与复合序数可能被 PDF 粘连。
        if key in _FA_ONES_SET and _FA_SHORT_ORDINAL_TAIL.match(tail) is None:
            return None
        return _FA_ORDINALS[key]
    return None


# 常见语言的目录标题行。锚定整行
# （^\s*X\s*$），这样行内的 "the contents of this chapter" 不会误匹配。
_TOC_HEADERS = (
    "table of contents", "contents", "índice", "sumário",   # EN / ES / PT
    "sumario",                                              # PT（无重音——OCR/去音标结果，类似下方的 indice）
    "table des matières",                                   # French
    "inhaltsverzeichnis",                                   # German
    "indice", "sommario",                                   # 意大利语（无重音——与上方的 índice 不同）
    "inhoudsopgave",                                        # Dutch
)
_TOC_CJK_PATTERN = r"目[ \t\u3000]*(?:录|錄|次)"
_TOC_PATTERN = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:"
    + "|".join([*(re.escape(h) for h in _TOC_HEADERS), _TOC_CJK_PATTERN])
    + r")\s*$",
    re.IGNORECASE | re.MULTILINE,
)

# 结构提取会看到所选层级的所有标题，包括
# 书籍的框架性章节。这些完整标题防护仅移除惯例性的
# 前置/后置内容；诸如 "Indexing Strategies" 与
# "Glossary of Terms" 这类教学性标题必须保留为章节。
_FRONT_MATTER_HEADERS = (
    "cover",
    "preface",
    "foreword",
    "acknowledgements",
    "acknowledgments",
    "dedication",
    "copyright",
    "epigraph",
    "prologue",
)
_BACK_MATTER_HEADERS = (
    "bibliography",
    "references",
    "works cited",
    "further reading",
    "index",
    "glossary",
    "notes",
    "endnotes",
    "footnotes",
    "colophon",
    "about the author",
    "about the authors",
)
_NON_CHAPTER_HEADERS = frozenset((*_FRONT_MATTER_HEADERS, *_BACK_MATTER_HEADERS))
_NON_CHAPTER_PREFIX = re.compile(r"^(?:appendix|appendices)\b", re.IGNORECASE)


def _is_non_chapter_section(title: str) -> bool:
    """判断 *title* 是否为惯例性的书籍框架内容，而非章节。"""
    normalized = title.strip()
    return (
        normalized.casefold() in _NON_CHAPTER_HEADERS
        or bool(_TOC_PATTERN.fullmatch(normalized))
        or bool(_NON_CHAPTER_PREFIX.match(normalized))
        or bool(_PART_HEADER.match(normalized))
    )


# ATX 风格标题："# Title"、"## Section"，AsciiDoc "= Title"、"== Section"。
# 标记后必须有空格，借此区分 AsciiDoc 的 "== X" 与
# reStructuredText 下划线 "====="（无空格）——后者有意
# 忽略（RST 下划线标题不在支持范围内）。
_ATX_HEADING = re.compile(r"^(#{1,6}|={1,6})\s+(.+?)\s*#*$")
# Setext/RST 下划线：整行都是 "="（层级 1）或 "-"（层级 2），长度
# >= 2。将其正上方一行标记为标题。
_SETEXT_UNDERLINE = re.compile(r"^(={2,}|-{2,})$")


# 围栏代码块的开始或结束行：三个及以上反引号或
# 波浪号。捕获的标记可使结束符与开始符对应。
_CODE_FENCE = re.compile(r"^(`{3,}|~{3,})")


def _closed_fence_line_numbers(lines: list[str]) -> set[int]:
    """返回实际已闭合的围栏代码块内的行索引。

    未闭合的围栏被视为普通文本，而不是吞掉其后的所有内容。提取过程经常会丢失结束围栏，
    而一本讲 Markdown 的书本身就可能包含孤立的围栏——旧的实时切换扫描会从该处起
    丢弃直到文档末尾的所有标题。把少量代码行当作正文，
    代价远小于丢失一本书的大部分结构。

    按 CommonMark，结束围栏必须使用相同字符、长度不小于开始围栏，且后面没有信息字符串。
    这样更长的围栏就能安全地包含较短围栏的示例，而不会让示例标题暴露出来。



    """
    inside: set[int] = set()
    opener: tuple[str, int] | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        match = _CODE_FENCE.match(stripped)
        if not match:
            continue
        marker = match.group(1)
        if opener is None:
            opener = (marker, index)
        elif (
            marker[0] == opener[0][0]
            and len(marker) >= len(opener[0])
            and not stripped[match.end():]
        ):
            # 连同围栏标记行本身一并包含。
            inside.update(range(opener[1], index + 1))
            opener = None
    return inside


# 编号标题只有在编号系统性强且
# 各节包含足够一章的文本时才算章节。两者缺一不可，因为单独任一条件
# 都无法区分两种形态：三步教程同样编号系统，
# 同样从 1 递增，而单独一个长节并不构成编号方案。
# 实测各节正文长度中位数：教程步骤约 20 字符，文档
# 章节约 500，论文小节约 2,000，真实书籍章节约 5,000。下限
# 比所见最小真实章节低一个数量级，并比
# 最大教程步骤高一个数量级。
_MIN_NUMBERED_TITLES = 3
_MIN_NUMBERED_BODY_CHARS = 200


def _numbered_titles_are_structural(
    entries: list[tuple[str, int, str]], heading_lines: list[int], lines: list[str]
) -> bool:
    """判断某一层级中数字开头的标题是章节还是列表项。

    有意不依据数字本身。从 1 开始的递增序列既能描述 "Step 1 / Step 2 / Step 3"，
    也同样能描述论文的小节；若要求序列连续不断，那么当提取过程漏掉一个标题、
    章节列表从 0 开始，或多来源语料中编号重新开始时会丢掉整本书。


    """
    if len(entries) < _MIN_NUMBERED_TITLES:
        return False
    ordered = sorted(heading_lines)
    bodies = []
    for _, index, _ in entries:
        after = [ln for ln in ordered if ln > index]
        end = after[0] if after else len(lines)
        bodies.append(sum(len(ln) for ln in lines[index + 1:end]))
    return statistics.median(bodies) >= _MIN_NUMBERED_BODY_CHARS


def _structural_chapter_headings(text: str) -> list[str]:
    """返回 Markdown/AsciiDoc/RST 源码中类似章节的结构标题。

    识别 ATX 标题（"# Title"、"== Section"）以及 setext/RST 下划线标题
    （标题行正下方是一行 "=" 或 "-"）。按层级对不同的（经大小写规范化的）标题分组，
    并返回拥有至少 2 个不同标题的最浅层级——在常见的 "# Book Title / ## Chapter"
    布局中，顶层只出现一次，这样即可选出真正的章节层级。

    防误报措施：跳过围栏代码块内的标题；拒绝以裸数字开头的 ATX 标题
    （"## 5 Setup"）或仅由标点构成的标题（"=====" 表格边框）；setext 下划线
    只有在紧邻一行非空标题、且该标题长度不小于下划线时才计数（因此分隔线、
    表格边框以及前置内容中的 "---" 不会误匹配）。



    """
    lines = text.splitlines()
    # 将规范化后的标题映射到其原始表示。dict 的插入
    # 顺序使返回的样例与源码顺序一致，同时保留
    # 先前不区分大小写的去重行为。
    levels: dict[int, dict[str, str]] = {}
    # 数字开头的标题先暂缓，最后按层级判断（见
    # _numbered_titles_are_structural）："## 1. Introduction" 与 "## 5 Setup"
    # 字符串形态相同，仅凭该行无法判断。
    numbered: dict[int, list[tuple[str, int, str]]] = {}
    heading_lines: list[int] = []
    fenced = _closed_fence_line_numbers(lines)
    prev = ""  # 上一条非围栏行（已 strip）；setext 标题候选
    for index, line in enumerate(lines):
        if index in fenced:
            prev = ""
            continue
        s = line.strip()
        # Setext/RST 下划线："="（层级 1）或 "-"（层级 2），直接位于
        # 标题行之下，且标题长度不小于下划线。
        if (
            _SETEXT_UNDERLINE.match(s)
            and prev
            and not _SETEXT_UNDERLINE.match(prev)
            and len(s) >= len(prev)
            # 仅由标点构成的标题绝不是章节。连续两个分隔线
            # （"***" 在 "---" 之上）、ASCII 表格横线、一行
            # 点号，或位于下划线之上的表格边框都会到达
            # 此处。下方 ATX 分支已用相同判断拒绝它们；
            # setext 分支过去没有对应判断，因此相同的字符串
            # 在此处被算作标题，而在彼处不会。
            and re.search(r"\w", prev)
        ):
            depth = 1 if s[0] == "=" else 2
            heading_lines.append(index)
            if not _is_non_chapter_section(prev):
                levels.setdefault(depth, {}).setdefault(prev.casefold(), prev)
            prev = ""
            continue
        # ATX 标题（"# Title"、"== Section"）。
        m = _ATX_HEADING.match(s)
        if m:
            title = m.group(2).strip().lower()
            depth = len(m.group(1))
            # 拒绝空标题与全标点标题（"=====" 表格边框）。
            if title and re.search(r"\w", title):
                heading_lines.append(index)
                if not _is_non_chapter_section(title):
                    if title[0].isdigit():
                        numbered.setdefault(depth, []).append((title, index, s))
                    else:
                        levels.setdefault(depth, {}).setdefault(title, s)
            # ATX 标题行不会成为下一行的 setext 标题。
            prev = ""
            continue
        prev = s
    for depth, entries in numbered.items():
        if _numbered_titles_are_structural(entries, heading_lines, lines):
            level = levels.setdefault(depth, {})
            for title, _, sample in entries:
                level.setdefault(title, sample)
    if not levels:
        return []
    for depth in sorted(levels):
        if len(levels[depth]) >= 2:
            return list(levels[depth].values())
    # 没有任何层级拥有 >= 2 个不同标题：内容很少的文档（例如每层一个
    # 标题）。全部计入——此路径仅在数字章节检测已返回 0 时作为回退运行，
    # 因此不会抬高真实书籍的章节数。
    return [
        title
        for depth in sorted(levels)
        for title in levels[depth].values()
    ]


def _structural_chapter_count(text: str) -> int:
    """统计 Markdown/AsciiDoc/RST 源码中类似章节的结构标题数量。"""
    return len(_structural_chapter_headings(text))


def _cn_numeral_to_int(s: str) -> int | None:
    """将中文（或 ASCII 数字）章节序号解析为 int（1..999）。"""
    if s.isdigit():
        n = int(s)
        return n if 1 <= n <= 999 else None
    section = current = 0
    for ch in s:
        if ch in _CN_NUM_VALUES:
            current = _CN_NUM_VALUES[ch]
        elif ch in _CN_NUM_UNITS:
            section += (current or 1) * _CN_NUM_UNITS[ch]
            current = 0
        else:
            return None
    total = section + current
    return total if 1 <= total <= 999 else None


def _int_to_roman(n: int) -> str:
    table = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
             (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
             (5, "V"), (4, "IV"), (1, "I")]
    out = []
    for val, sym in table:
        while n >= val:
            out.append(sym)
            n -= val
    return "".join(out)


def _roman_to_int(s: str) -> int | None:
    """将罗马数字转换为 int；若不是规范形式则返回 None。"""
    s = s.upper()
    total = prev = 0
    for ch in reversed(s):
        v = _ROMAN_VALUES.get(ch)
        if v is None:
            return None
        total += -v if v < prev else v
        prev = max(prev, v)
    if total == 0 or total > 200:
        return None
    # 通过往返转换拒绝非规范形式（"IIII"、"VV"）。
    return total if _int_to_roman(total) == s else None


def _is_prose_period_tail(tail: str, prev_line: str | None) -> bool:
    """当句号尾部是折行的句子而非标题时返回 True。

    先由上下文决定：独立成行的文本（上方没有内容，或上一行以句子结束）保留其标题身份。
    当段落延续到该行时，尾部必须读起来像标题——单独的 "Chapter 6."
    以及超过 `_TITLE_TAIL_MAX_WORDS` 个单词的分句都属于折行的句子。
    （Issue #237）

    """
    if not _PERIOD_TAIL.match(tail):
        return False
    if not prev_line or _SENTENCE_END.search(prev_line):
        return False
    words = _TAIL_WORD.findall(tail)
    return not words or len(words) > _TITLE_TAIL_MAX_WORDS


def _match_chapter_number(
    line: str, prev_line: str | None = None, heading_marked: bool = False
) -> int | None:
    """如果该行是真正的章节标题，则返回章节号；
    该行不带 Markdown/AsciiDoc 标题前缀（调用方会先剥离）。

    `prev_line` 是紧邻的上一行（为空或位于围栏块内时为 None），仅在
    处理裸句号尾部时参考。`heading_marked` 表示该行在剥离前带有
    显式 "#"/"==" 前缀——显式标题按原样信任，因此 "## Chapter 4. References
    are indicated by the `&` symbol…" 仍会计数，包括 "## Chapter 1 title"
    这类句首大写的标题。同样的尾部若出现在裸行上则仍视为正文。
    （Issue #237）

    """
    # 将康熙部首数字（⼀⼆⼋⼗）规范化为表意文字，以便识别用
    # U+2F00 区块编码章节号的中文电子书。
    s = line.strip().translate(_KANGXI_NUMERAL_TRANS)

    if len(s) > 80:
        return None

    # 许多技术书籍使用的纯数字章节标题，
    # 例如 "1  Introduction" 或 "12  Advanced Topics"。
    #
    # 要求章节号后至少有两个空格，以避免
    # 将 "1. Item" 这类普通编号列表项当作章节。
    #
    # unified-diff 的 hunk 行恰好以这种形态开头
    # 例如："1  + use crate::trpl::StreamExt;"、"12  - use std::io::prelude::*;"）。
    # 其第一个非空白字符是 diff 标记，而章节标题不会以
    # 该字符开头，因此可由标记判断。围栏块已由调用方跳过；
    # 这里覆盖的是没有围栏的代码。（Issue #237）
    plain = re.match(r"^([1-9]\d{0,2})\s{2,}(\S)", s)
    if plain and plain.group(2) not in "+-":
        return int(plain.group(1))

    m = _EXPLICIT_CHAPTER.match(s)
    if m and (
        _HEADING_TAIL.match(m.group("rest"))
        or (heading_marked and _MARKED_LOWER_TITLE.match(m.group("rest")))
    ):
        if not heading_marked and _is_prose_period_tail(m.group("rest"), prev_line):
            return None
        if m.group(1):
            return int(m.group(1))
        return _roman_to_int(m.group("roman").upper())

    rm = _ROMAN_HEAD.match(s) or _LC_MD_ROMAN.match(s)
    if rm:
        return _roman_to_int(rm.group(1))

    cm = _CN_CHAPTER.match(s) or _MD_CN_HEADING.match(s)
    if cm:
        return _cn_numeral_to_int(cm.group(1))

    tm = _TH_CHAPTER.match(s)
    if tm:
        return int(tm.group(1).translate(_TH_DIGIT_MAP))

    hm = _HI_CHAPTER.match(s)
    if hm:
        return int(hm.group(1).translate(_HI_DIGIT_MAP))

    bm = _BN_CHAPTER.match(s)
    if bm:
        return int(bm.group(1).translate(_BN_DIGIT_MAP))
    orm = _OR_CHAPTER.match(s)
    if orm:
        return int(orm.group(1).translate(_OR_DIGIT_MAP))
    tam = _TA_CHAPTER.match(s)
    if tam:
        return int(tam.group(1).translate(_TA_DIGIT_MAP))
    sim = _SI_CHAPTER.match(s)
    if sim:
        return int(sim.group(1).translate(_SI_DIGIT_MAP))
    tem = _TE_CHAPTER.match(s)
    if tem:
        return int(tem.group(1).translate(_TE_DIGIT_MAP))
    knm = _KN_CHAPTER.match(s)
    if knm:
        return int(knm.group(1).translate(_KN_DIGIT_MAP))
    mlm = _ML_CHAPTER.match(s)
    if mlm:
        return int(mlm.group(1).translate(_ML_DIGIT_MAP))
    gum = _GU_CHAPTER.match(s)
    if gum:
        return int(gum.group(1).translate(_GU_DIGIT_MAP))
    pam = _PA_CHAPTER.match(s)
    if pam:
        return int(pam.group(1).translate(_PA_DIGIT_MAP))
    rum = _RU_CHAPTER.match(s)
    if rum:
        return int(rum.group(1))
    elm = _EL_CHAPTER.match(s)
    if elm:
        return int(elm.group(1))
    hem = _HE_CHAPTER.match(s)
    if hem:
        return int(hem.group(1))
    hym = _HY_CHAPTER.match(s)
    if hym:
        return int(hym.group(1))
    kam = _KA_CHAPTER.match(s)
    if kam:
        return int(kam.group(1))

    km = _KO_CHAPTER.match(s)
    if km:
        return int(km.group(1))

    fa = _fa_chapter_number(s)
    if fa is not None:
        return fa

    return None


def _chapter_number(line: str, prev_line: str | None = None) -> int | None:
    """如果该行是真正的章节标题，则返回章节号。

    `prev_line` 是紧邻的上一行（为空或位于围栏块内时为 None）；
    其用法见 `_match_chapter_number`。

    支持阿拉伯数字（"Chapter 5"、"Capítulo 5: ..."）、罗马数字
    （"I: Loomings"、"## i. introduction"、"II. The Carpet-Bag"）、
    中文（"第三章 …"、"## 一 · …"、"## 第一讲"）、泰语（"บทที่ 3"、
    "## บทที่ ๑"）、印地语（"अध्याय 1"、"अध्याय १"、"## अध्याय 2"）、
    孟加拉语（"অধ্যায় 1"、"অধ্যায় ১"、"## অধ্যায় 2"）、
    奥迪亚语（"ଅଧ୍ୟାୟ 1"、"ଅଧ୍ୟାୟ ୧"、"## ଅଧ୍ୟାୟ 2"）、
    泰米尔语（"அத்தியாயம் 1"、"அத்தியாயம் ௧"、"## அத்தியாயம் 2"）、
    僧伽罗语（"පරිච්ඡේදය 1"、"අධ්‍යාය ෨"、"## පරිච්ඡේදය 2"）、
    泰卢固语（"అధ్యాయము 1"、"అధ్యాయం ౧"、"## అధ్యాయం 2"）、
    卡纳达语（"ಅಧ್ಯಾಯ 1"、"ಅಧ್ಯಾಯ ೧"、"## ಅಧ್ಯಾಯ 2"）、
    马拉雅拉姆语（"അധ്യായം 1"、"അധ്യായം ൧"、"## അദ്ധ്യായം 2"）、
    古吉拉特语（"પ્રકરણ 1"、"અધ્યાય ૧"、"## પ્રકરણ 2"）、
    旁遮普语（"ਕਾਂਡ 1"、"ਅਧਿਆਇ ੧"、"## ਕਾਂਡ 2"）、
    俄语（"Глава 1"、"ГЛАВА 12"、"## Глава 2"）、
    希腊语（"Κεφάλαιο 1"、"ΚΕΦΑΛΑΙΟ 12"、"## Κεφάλαιο 2"）、
    希伯来语（"פרק 1"、"פרק 12"、"## פרק 2"）、
    亚美尼亚语（"Գլուխ 1"、"ԳԼՈՒԽ 12"、"## Գլուխ 2"）、
    格鲁吉亚语（"თავი 1"、"ᲗᲐᲕᲘ 12"、"## თავი 2"）、
    韩语（"제1장 총칙"、"## 제4장 근로시간과 휴식"），以及
    波斯语（"فصل ۱"、"فصل اول"、"فصل بیست و یکم"、"بخش ۲: مفاهیم"、
    "## فصل ۱: مقدمه"、PDF 粘连的 "فصل سی و چهارمخداحافظ…"）、
    阿拉伯语（"الفصل ١"、"الفصل الأول"、"الباب الثالث"、"باب ٢"）等标题样式——每种
    都可可选地带有 Markdown/AsciiDoc 标题标记
    （"## Chapter 1" 与 "Chapter 1" 一样都是章节标题）。
    """
    match = _match_chapter_number(line, prev_line)
    if match is not None:
        return match
    # 第二轮：Markdown/AsciiDoc 标题前缀（"## Chapter 1"、
    # "== Section"）会让上述匹配器看不到标题——CJK
    # 匹配器能内联容忍前缀，但拉丁/泰语/韩语匹配器锚定
    # 行首。剥离前缀后重试，使 --mode technical
    # （Docling 以 Markdown 输出标题）检测到与纯文本提取
    # 相同的章节。（Issue #91）
    #
    # 此处不传入上一行，并将该行标记为带标题标记：
    # 显式 "#"/"==" 前缀是一种结构化声明，因此其中的句号尾部
    # 例如："## Chapter 6. Enums"、"## Chapter 4. References are indicated by…"）
    # 按原样信任。
    s = line.strip()
    md = _MD_HEADING_PREFIX.match(s)
    if md:
        return _match_chapter_number(s[md.end():], heading_marked=True)
    return None


def _line_title_text(line: str) -> str:
    """将源码行规范化为标题文本（若该行是标题）。"""
    stripped = line.strip()
    match = _ATX_HEADING.match(stripped)
    return match.group(2).strip() if match else stripped


_TOC_LEADER = re.compile(r"\.{3,}")
_PAGE_CHAPTER_HEADER = re.compile(r"^\d+\s*\|\s*Chapter\s+\d", re.IGNORECASE)
_CHAPTER_MARKER = re.compile(r"^\s*CHAPTER\s+\d+\s*$", re.IGNORECASE)
_OUTLINE_CHAPTER_PREFIX = re.compile(r"^chapter\s+\d+[.:]?\s*", re.IGNORECASE)


def _outline_bare_title(outline_title: str) -> str:
    return _OUTLINE_CHAPTER_PREFIX.sub("", outline_title.strip(), count=1).strip()


def _normalized_heading(line: str) -> str:
    return _line_title_text(line).strip().rstrip(".").casefold()


def _is_disqualified_chapter_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _PAGE_CHAPTER_HEADER.match(stripped):
        return True
    if _TOC_LEADER.search(stripped):
        return True
    return False


def _chapter_start_at(lines: list[str], title_line: int) -> int:
    if title_line > 0 and _CHAPTER_MARKER.match(lines[title_line - 1].strip()):
        return title_line - 1
    return title_line


def _line_matches_outline_title(lines: list[str], index: int, outline_title: str) -> int | None:
    """若 *outline_title* 从 *index* 开始，则返回从 0 计数的起始行，否则返回 None。"""
    if _is_disqualified_chapter_line(lines[index]):
        return None
    bare = _outline_bare_title(outline_title)
    full_cf = outline_title.strip().casefold()
    bare_cf = bare.casefold()
    line = lines[index].strip()
    heading_cf = _normalized_heading(lines[index])

    if heading_cf == bare_cf or heading_cf == full_cf or line.casefold() == bare_cf:
        return _chapter_start_at(lines, index)

    if index + 1 < len(lines) and not _is_disqualified_chapter_line(lines[index + 1]):
        combined = f"{line} {lines[index + 1].strip()}".casefold()
        if combined == bare_cf or combined == full_cf:
            return _chapter_start_at(lines, index)

    if _CHAPTER_MARKER.match(line):
        for look in range(index + 1, min(index + 4, len(lines))):
            if _is_disqualified_chapter_line(lines[look]):
                continue
            if _normalized_heading(lines[look]) == bare_cf:
                return index
            if look + 1 < len(lines) and not _is_disqualified_chapter_line(lines[look + 1]):
                pair = f"{lines[look].strip()} {lines[look + 1].strip()}".casefold()
                if pair == bare_cf:
                    return index
                # 较长的显示标题可能折行到第三行。
                if look + 2 < len(lines) and not _is_disqualified_chapter_line(lines[look + 2]):
                    triple = f"{pair} {lines[look + 2].strip().casefold()}"
                    if triple == bare_cf:
                        return index

    # 字距拉开的标题：源文档中扩大的字符间距会使 pdftotext 输出
    # "C h ư ơn g 2 1  T i ê u ..." 这类带不规则空格的结果，
    # 且常折行到第二行。比较时移除所有空白；
    # 完全相等仍能拒绝 ToC 行（点线引导符 + 页码）以及
    # 较短的章节号（"Chương 2" 与 "C h ư ơn g 2 1 ..."）。
    if not _looks_letter_spaced(line):
        return None
    full_sq = "".join(full_cf.split())
    line_sq = "".join(line.casefold().split())
    if line_sq == full_sq:
        return _chapter_start_at(lines, index)
    if (
        index + 1 < len(lines)
        and not _is_disqualified_chapter_line(lines[index + 1])
        and line_sq + "".join(lines[index + 1].casefold().split()) == full_sq
    ):
        return _chapter_start_at(lines, index)
    return None


def _looks_letter_spaced(line: str) -> bool:
    """当大量 token 都是单字符时返回 True（"C h ư ơn g 2 1 ..."）。"""
    tokens = line.split()
    singles = sum(1 for token in tokens if len(token) == 1)
    return singles >= 3 and singles * 10 >= len(tokens) * 3


def _find_outline_chapter_start(lines: list[str], title: str, start: int) -> int | None:
    """大纲章节在提取文本中起始行的从 0 计数索引。"""
    for index in range(start, len(lines)):
        found = _line_matches_outline_title(lines, index, title)
        if found is not None:
            return found
    return None


def _is_isolated_heading_line(lines: list[str], index: int) -> bool:
    if not lines[index].strip():
        return False
    prev_blank = index == 0 or not lines[index - 1].strip()
    next_blank = index + 1 >= len(lines) or not lines[index + 1].strip()
    return prev_blank and next_blank


def _is_chapter_content_boundary(
    lines: list[str], index: int, range_end_titles: frozenset[str]
) -> bool:
    """当书籍级或部级框架标题结束章节正文时返回 True。"""
    stripped = lines[index].strip()
    if not stripped or _PAGE_CHAPTER_HEADER.match(stripped):
        return False
    heading_cf = _normalized_heading(lines[index])
    # 以小写字母开头的行是折行的正文延续（"contents."），
    # 而非 "Contents" 或 "Index" 这类前置/后置内容标题。
    if heading_cf in range_end_titles and not stripped[0].islower():
        return True
    title = _line_title_text(lines[index])
    if _PART_HEADER.match(title) or _NON_CHAPTER_PREFIX.match(title):
        return _is_isolated_heading_line(lines, index)
    return False


def _first_chapter_boundary(
    lines: list[str], start: int, limit: int, range_end_titles: frozenset[str]
) -> int:
    """返回 [start, limit) 中最早结束前一章节正文的行。"""
    for index in range(start, limit):
        if _is_chapter_content_boundary(lines, index, range_end_titles):
            return index
    return limit


def _range_end_title_keys(titles: list[str]) -> frozenset[str]:
    return frozenset(_normalized_heading(title) for title in titles if title.strip())


def chapter_line_ranges(
    text: str,
    chapter_titles: list[str],
    *,
    range_end_titles: list[str] | None = None,
) -> list[dict[str, int | str]]:
    """返回 *text* 中大纲章节的从 1 计数、含首尾的行范围。"""
    lines = text.splitlines()
    end_keys = _range_end_title_keys(range_end_titles or [])
    starts: list[tuple[str, int]] = []
    cursor = 0
    for title in chapter_titles:
        line_index = _find_outline_chapter_start(lines, title, cursor)
        if line_index is None:
            print(
                f"WARNING: chapter not found in extracted text: {title!r}",
                file=sys.stderr,
            )
            continue
        starts.append((title, line_index))
        cursor = line_index + 1
    if not starts:
        return []

    ranges: list[dict[str, int | str]] = []
    for index, (title, start_line) in enumerate(starts):
        next_start = starts[index + 1][1] if index + 1 < len(starts) else len(lines)
        end_exclusive = _first_chapter_boundary(
            lines, start_line + 1, next_start, end_keys
        )
        ranges.append(
            {
                "title": title,
                "start_line": start_line + 1,
                "end_line": end_exclusive,
            }
        )
    return ranges


def detect_structure(text: str) -> dict:
    """检测章节数量以及目录是否存在。

    扫描整篇文本（而非仅开头部分），并统计显式 "Chapter N"/"Capítulo N"
    标题中互不重复的章节号，拒绝正文中的
    交叉引用与编号列表项。按不同编号计数意味着目录条目
    与其正文标题不会被重复计算。

    已闭合围栏代码块内的行会被跳过，这与
    `_structural_chapter_count()` 使用相同的防护：某个包含 diff
    （"1  + use crate::trpl::StreamExt;"）的样例原本会命中数字扫描，
    导致由代码行得出的计数压过结构计数。句号
    尾部会结合上一行判断，因此折行的交叉引用
    （"...as we cover in / Chapter 6. Closures create types..."）不会被计入，
    而独立成行的标题仍会计入。（Issue #237）
    """
    lines = text.splitlines()
    fenced = _closed_fence_line_numbers(lines)

    headings = []
    numbers = set()
    part_headings = []
    part_numbers = set()
    # 每个章节号最后出现的标题，按首次出现顺序存储。若一本书
    # 的目录与正文都含有 "Chapter 1. Title"，`headings` 中会产生两条
    # 记录；后一条是正文标题，也是干净标题
    # （目录行保留点线引导符与页码，`chapter_line_ranges` 会因
    # `_is_disqualified_chapter_line` 拒绝引导符行而无法匹配）。
    numeric_titles: dict[int, str] = {}
    part_titles: dict[int, str] = {}
    prev = ""  # 上一条非空行；空行与围栏会将其清空
    for index, line in enumerate(lines):
        if index in fenced:
            prev = ""
            continue
        s = line.strip()
        if not s:
            prev = ""
            continue
        num = _chapter_number(line, prev)
        if num is not None:
            title = _MD_HEADING_PREFIX.sub("", s)
            if _PART_HEADER.match(title):
                part_numbers.add(num)
                part_headings.append(s)
                part_titles[num] = s
            else:
                numbers.add(num)
                headings.append(s)
                numeric_titles[num] = s
        prev = s
    numeric_count = len(numbers)
    # 仅当未找到数字形式的 "Chapter N" 标题时才回退到结构式
    # （Markdown/AsciiDoc）标题，因此有真实章节的书籍不受影响。
    #
    # 采用哪个分支会随计数一并报告。两者经常不一致，
    # 而错误的计数在其产物中并不可见：它会
    # 变成第 3 步的计划以及生成 skill 的章节文件。
    # 本项目中的每个解析器都会声明所用方法
    # （"Trying python-docx... OK"）；这个判断同样如此，却是
    # 唯一静默处理的。
    structural_headings_for_titles: list[str] = []
    if numeric_count >= 2:
        chapters_detected = numeric_count
        chapters_method = "numeric"
        chapter_headings_sample = headings[:10]
    else:
        # 单个孤立数字（例如书中复现的样例论文里的罗马数字，
        # 或单独的 "Part 1"）不足以抑制结构式
        # （Markdown/AsciiDoc）标题计数，因此带有 "### Unit N" 标题的
        # 课程类书籍仍可通过 max() 得到计数。
        structural_headings = _structural_chapter_headings(text)
        structural_headings_for_titles = structural_headings
        structural_count = len(structural_headings)
        # 部（Part）用于归组章节，不得在其中的结构式章节之前
        # 抢占数字分支。仅当提取结果没有其他章节证据时，
        # 才保留旧的仅按 Part 回退逻辑。
        if not numeric_count and not structural_count:
            numeric_count = len(part_numbers)
            headings = part_headings
            numeric_titles = part_titles
        chapters_detected = max(numeric_count, structural_count)
        chapters_method = (
            "structural" if structural_count > numeric_count
            else "numeric" if numeric_count
            else "none"
        )
        chapter_headings_sample = (
            structural_headings[:10]
            if chapters_method == "structural"
            else headings[:10]
        )

    # 在前约 3 万字符中查找目录标识（多语言；见 _TOC_PATTERN）
    has_toc = bool(_TOC_PATTERN.search(text[:30000]))

    # `chapter_line_ranges` 需要的是完整标题列表（而非 10 条样例）。
    # 过去只有大纲分支会发布该列表，因此数字/结构检测
    # 完全不会产生 `chapter_ranges`，SKILL.md 的第 7 步只能
    # 退回 grep，结果落在目录行上。（Issue #348）
    chapter_titles = (
        structural_headings_for_titles
        if chapters_method == "structural"
        else list(numeric_titles.values()) if chapters_method == "numeric"
        else []
    )

    return {
        "chapters_detected": chapters_detected,
        "chapters_method": chapters_method,
        "chapter_headings_sample": chapter_headings_sample,
        "has_toc": has_toc,
        **({"chapter_titles": chapter_titles} if chapter_titles else {}),
    }


def apply_pdf_outline(structure: dict, pdf_path: str) -> dict:
    """优先使用 PDF 内嵌大纲，而非文本启发式判断。

    文本扫描会把任何以数字加两个空格开头的短行
    （"1  Introduction"）当作章节标题，因此页码排版行，例如
    带编号的图表/代码清单标题和目录行，会把技术书籍膨胀到
    数百个"章节"。出版方提供的大纲具有权威性；
    PDF 没有大纲时仍以启发式方法回退。
    """
    titles = [t for t in pdf_outline_titles(pdf_path) if not _is_non_chapter_section(t)]
    if len(titles) < 2:
        return structure
    all_titles = pdf_outline_all_titles(pdf_path)
    range_end_titles = [t for t in all_titles if _is_non_chapter_section(t)]
    return {
        **structure,
        "chapters_detected": len(titles),
        "chapters_method": "outline",
        "chapter_headings_sample": titles[:10],
        "chapter_titles": titles,
        "chapter_range_end_titles": range_end_titles,
    }


def parse_arguments(argv: list[str]) -> tuple[list[str], str, str]:
    """将 argv 解析为 (input_paths, extraction_mode, install_mode)。"""
    input_paths = []
    extraction_mode = "text"
    
    args = argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--mode":
            if i + 1 < len(args):
                extraction_mode = args[i+1].lower()
                i += 2
            else:
                i += 1
        elif arg == "--install-missing":
            if i + 1 < len(args) and not args[i+1].startswith("--"):
                i += 2
            else:
                i += 1
        elif arg == "--no-install-missing":
            i += 1
        elif arg == "--pdf-page-sidecar":
            i += 1
        elif arg.startswith("-"):
            print(f"WARNING: Unknown flag '{arg}' — ignoring it.", file=sys.stderr)
            i += 1
        else:
            input_paths.append(arg)
            i += 1
            
    install_mode = normalize_install_mode(argv)
    if extraction_mode not in ("technical", "text"):
        extraction_mode = "text"
        
    return input_paths, extraction_mode, install_mode


def resolve_input_files(paths: list[str]) -> list[Path]:
    """将文件、目录与 glob 模式等路径解析为 Path 对象。

    显式文件参数会保留用户给定的顺序。展开后的
    结果（目录、glob）按确定性顺序排序，使重复运行
    产生相同输出。

    开头的 "~" 在此处展开，而非依赖 shell：glob 必须加引号才能
    未经展开地传入（"~/books/*.epub"），而加引号也会阻止
    shell 展开波浪号。`glob.glob` 与 `Path` 都把 "~" 当作
    字面目录名，因此若不在此展开，该模式会静默地
    匹配不到任何内容。
    """
    resolved = []
    for raw_path in paths:
        # 在入口处一次性规范化 "~"，使 glob 分支与
        # 下方的文件/目录分支都能看到真实路径。
        path_str = os.path.expanduser(raw_path)
        # 检查是否包含 glob 通配符
        if not Path(path_str).exists() and any(
            char in path_str for char in ("*", "?", "[")
        ):
            glob_matches = glob.glob(path_str, recursive=True)
            # 对展开后的 glob 结果进行确定性排序
            expanded = []
            for match in glob_matches:
                p = Path(match)
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
                    expanded.append(p.resolve())
            expanded.sort(key=lambda x: str(x).lower())
            resolved.extend(expanded)
        else:
            p = Path(path_str)
            if p.is_dir():
                # 对展开后的目录结果进行确定性排序
                dir_files = []
                for root, _, files in os.walk(p):
                    for file in files:
                        file_path = Path(root) / file
                        if file_path.suffix.lower() in SUPPORTED_EXTENSIONS:
                            dir_files.append(file_path.resolve())
                dir_files.sort(key=lambda x: str(x).lower())
                resolved.extend(dir_files)
            else:
                # 即使不存在也保留，以便错误检查能够报告该项
                resolved.append(p.resolve())

    # 去重，同时保留插入顺序（显式文件保留用户给定顺序）
    seen = set()
    unique_paths = []
    for path in resolved:
        resolved_path = path.resolve() if path.exists() else path
        if resolved_path not in seen:
            seen.add(resolved_path)
            unique_paths.append(resolved_path)

    return unique_paths


def _sha256_file(path: str) -> str:
    """流式计算 sha256——对数 GB 的源文件保持恒定内存占用。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def reuse_is_safe(current_inputs, metadata, current_mode):
    """判断中断运行的提取工作目录是否可以安全续用。

    current_inputs：(path, fingerprint) 列表——fingerprint 是调用方
    按当前状态重新计算的各文件 sha256 hexdigest
    （hashlib.sha256(path.read_bytes()).hexdigest()；大文件可用
    _sha256_file 流式计算）。大小有意不参与匹配：
    metadata.json 只记录四舍五入到 2 位小数的 file_size_mb，因此
    无法进行精确大小比较——fingerprint 已完全涵盖大小
    信息。

    metadata：所记录运行的 metadata 字典（解析自 metadata.json）。
    current_mode：本次运行拟采用的提取模式（"technical" 或 "text"）。

    返回 (ok, reason)。仅当以下条件全部满足时 ok=True：
      - metadata["workdir"] 存在且为目录
      - metadata["extraction_mode"] == current_mode
      - 记录的 sources 与当前输入在文件名与 sha256 上
        一一对应——即重新计算的 fingerprint 与记录的 fingerprint 一致
    其他情况均返回 (False, reason)——调用方必须重新开始
    提取（不确定时询问用户），绝不能续用。
    """
    if not isinstance(metadata, dict):
        return False, "metadata.json unreadable or not an object"

    workdir = metadata.get("workdir")
    if not workdir or not os.path.isdir(workdir):
        return False, "workdir missing or unreadable"

    if metadata.get("extraction_mode") != current_mode:
        return False, (
            f"mode changed (recorded {metadata.get('extraction_mode')!r}, "
            f"current is {current_mode!r})"
        )

    recorded = metadata.get("sources") or []
    if len(recorded) != len(current_inputs):
        return False, "sources changed"

    current_pairs = [(Path(path).name, fingerprint) for path, fingerprint in current_inputs]
    current_by_name = {}
    for filename, fingerprint in current_pairs:
        current_by_name.setdefault(filename, []).append(fingerprint)

    recorded_pairs = []

    for src in recorded:
        filename = src.get("filename")
        if filename not in current_by_name:
            return False, f"sources changed (recorded {filename!r} is not in this run)"
        recorded_hash = src.get("sha256")
        if not recorded_hash:
            return False, (
                f"no recorded fingerprint for {filename} — legacy metadata "
                "(recorded before fingerprints existed)"
            )
        recorded_pairs.append((filename, recorded_hash))

    if recorded_pairs != current_pairs:
        if Counter(recorded_pairs) == Counter(current_pairs):
            return False, "sources reordered"

        recorded_name_counts = Counter(filename for filename, _ in recorded_pairs)
        current_name_counts = Counter(filename for filename, _ in current_pairs)
        if all(count == 1 for count in recorded_name_counts.values()) and all(
            count == 1 for count in current_name_counts.values()
        ):
            for filename, recorded_hash in recorded_pairs:
                if recorded_hash != current_by_name[filename][0]:
                    return False, f"content changed for {filename}"
        return False, "sources changed"

    return True, "workdir intact and all sources match the current inputs"


def extract_single_file(input_path: Path, extraction_mode: str, install_mode: str) -> dict:
    """从单个文件路径中提取文本与元数据。"""
    input_str = str(input_path)

    if not input_path.exists():
        raise ExtractionError(f"File not found: {input_str}")

    ext = input_path.suffix.lower()
    document_format = ext.lstrip(".")
    
    # 若不支持该扩展名，则嗅探 magic 字节。
    #
    # 本函数中的所有失败都必须以 ExtractionError 形式暴露：
    # main() 中的批处理循环只捕获该异常，其他异常会中止整个
    # 运行——包括那些本可成功提取的源文件。无法读取
    # 或无法打开的文件属于单个源文件的问题，因此在此转换。（下方的
    # ZipFile 分支已对 OSError 做了同样处理。）
    if ext not in SUPPORTED_EXTENSIONS:
        try:
            with open(input_str, "rb") as f:
                header = f.read(8)
        except OSError as exc:
            raise ExtractionError(
                f"Could not read {input_path.name}: {exc.strerror or exc}"
            ) from exc
        if header[:4] == b"%PDF":
            ext = ".pdf"
            document_format = "pdf"
        elif header[:2] == b"PK":
            try:
                with zipfile.ZipFile(input_str) as zf:
                    names = set(zf.namelist())
                    if "mimetype" in names and zf.read("mimetype").startswith(b"application/epub"):
                        ext = ".epub"
                        document_format = "epub"
                    elif "word/document.xml" in names:
                        ext = ".docx"
                        document_format = "docx"
                    else:
                        raise ExtractionError(
                            f"Unsupported ZIP-based format '{input_path.name}'. Supported: {supported_formats_message()}"
                        )
            except (zipfile.BadZipFile, KeyError, OSError):
                raise ExtractionError(
                    f"Unsupported ZIP-based format '{input_path.name}'. Supported: {supported_formats_message()}"
                )
        else:
            raise ExtractionError(
                f"Unsupported format '{ext or '<none>'}'. Supported: {supported_formats_message()}"
            )
            
    prepare_dependencies(ext, extraction_mode, install_mode)
    
    if ext in CALIBRE_EBOOK_EXTENSIONS and not shutil.which("ebook-convert"):
        raise ExtractionError(
            "MOBI/AZW/AZW3 extraction requires Calibre's ebook-convert command. "
            "Install Calibre and ensure ebook-convert is on PATH, then rerun this command."
        )
        
    text = ""
    method = ""
    fallback_reason = None
    pages = 0
    pages_label = "sections"
    images_dropped = None
    
    if ext == ".epub":
        print(f"Extracting EPUB: {input_str}")
        if extraction_mode == "technical":
            fallback_reason = "format_not_supported_in_technical_mode"
            print(
                "WARNING: Technical mode is not supported for EPUB; "
                "using the EPUB text extraction chain. "
                "Layout-aware extraction was not used.",
                file=sys.stderr,
            )
        text = extract_with_ebooklib(input_str)
        if text and text.strip():
            method = "ebooklib"
        else:
            print("ebooklib not available")
            print("Trying stdlib zipfile parser...", end=" ", flush=True)
            text = extract_with_zipfile(input_str)
            if text and text.strip():
                print("OK")
                method = "zipfile"
            else:
                print("FAILED")
                raise ExtractionError(
                    "Could not extract text from EPUB.\n"
                    "Install ebooklib + beautifulsoup4 for best results:\n"
                    "  pip3 install ebooklib beautifulsoup4"
                )
        pages = count_epub_chapters(input_str)
        pages_label = "spine_items"
        images_dropped = report_dropped_images(
            input_path.name, count_epub_images(input_str)
        )
    elif ext == ".pdf":
        print(f"Extracting PDF: {input_str}")
        if looks_image_only(input_str):
            raise ExtractionError(
                f"{input_path.name} looks like a scanned (image-only) PDF: its first pages "
                "contain no extractable text, only images.\n"
                "Run OCR on it first, then retry:\n"
                "  ocrmypdf input.pdf output.pdf"
            )
        if extraction_mode == "technical":
            print("Mode: technical — using Docling (layout-aware)...")
            try:
                text = extract_with_docling(input_str)
            except Exception as exc:
                fallback_reason = "docling_failed"
                print(
                    f"WARNING: Docling failed ({type(exc).__name__}: {exc}); "
                    "using the PDF text fallback chain.",
                    file=sys.stderr,
                )
                text = None
            if text and text.strip():
                method = "docling"
                print("OK")
            else:
                if fallback_reason is None:
                    if text is None:
                        fallback_reason = "docling_unavailable"
                        detail = "Docling is unavailable"
                    else:
                        fallback_reason = "docling_empty"
                        detail = "Docling produced no text"
                    print(
                        f"WARNING: {detail}; using the PDF text fallback chain.",
                        file=sys.stderr,
                    )
                extraction_mode = "text"
                
        if extraction_mode == "text" or not text:
            print("Mode: text — using pdftotext...")
            print("Trying pdftotext...", end=" ", flush=True)
            text = extract_with_pdftotext(input_str)

            if text and text.strip():
                method = "pdftotext"
                print("OK")
            else:
                print("not available")
                print("Trying pypdf...", end=" ", flush=True)
                text = extract_with_pypdf(input_str)
                if text and text.strip():
                    method = "pypdf"
                    print("OK")
                else:
                    print("not available")
                    print("Trying pdfminer.six...", end=" ", flush=True)
                    text = extract_with_pdfminer(input_str)
                    if text and text.strip():
                        method = "pdfminer"
                        print("OK")
                    else:
                        print("FAILED")
                        raise ExtractionError(
                            "Could not extract text from PDF.\n"
                            "Install one of: poppler-utils (pdftotext), pypdf, or pdfminer.six\n"
                            "  sudo apt install poppler-utils\n"
                            "  pip3 install pypdf\n"
                            "  pip3 install pdfminer.six"
                        )

                        
        pages = count_pages(input_str)
        pages_label = "pages"
        images_dropped = report_dropped_images(
            input_path.name, count_pdf_images(input_str)
        )
    elif ext in TEXT_EXTENSIONS:
        print(f"Extracting text document: {input_str}")
        text = read_text_file(input_str)
        if text is None or not text.strip():
            raise ExtractionError(f"Could not read text document: {input_path.name}")
        method = "plain-text"
        pages = 0
        pages_label = "sections"
    elif ext in HTML_EXTENSIONS:
        print(f"Extracting HTML: {input_str}")
        text = extract_html_file(input_str)
        if text is None or not text.strip():
            raise ExtractionError(f"Could not extract text from HTML: {input_path.name}")
        method = "html-parser"
        pages = 0
        pages_label = "sections"
    elif ext == ".docx":
        print(f"Extracting DOCX: {input_str}")
        text, method = extract_docx(input_str)
        pages = 0
        pages_label = "sections"
    elif ext == ".rtf":
        print(f"Extracting RTF: {input_str}")
        text, method = extract_rtf(input_str)
        pages = 0
        pages_label = "sections"
    elif ext in CALIBRE_EBOOK_EXTENSIONS:
        print(f"Extracting ebook with Calibre: {input_str}")
        text = extract_with_ebook_convert(input_str)
        if text is None or not text.strip():
            raise ExtractionError(
                f"Could not extract text from {ext}. Install Calibre and ensure ebook-convert is on PATH."
            )
        method = "ebook-convert"
        pages = 0
        pages_label = "sections"

    text, removed_invisible = sanitize_extracted_text(text)
    if removed_invisible:
        print(
            f"  [security] removed {removed_invisible} invisible Unicode "
            f"code point(s) from {input_path.name}",
            file=sys.stderr,
        )
    if not text.strip():
        raise ExtractionError(
            f"Extracted text from {input_path.name} contained no visible content "
            "after Unicode sanitization."
        )

    tokens = estimate_tokens(text)
    structure = detect_structure(text)
    if ext == ".pdf":
        structure = apply_pdf_outline(structure, input_str)
    print(
        f"  chapters: {structure['chapters_detected']} "
        f"({structure['chapters_method']})"
    )
    try:
        file_size_mb = os.path.getsize(input_str) / (1024 * 1024)
        file_sha256 = _sha256_file(input_str)
    except OSError as exc:
        raise ExtractionError(
            f"Could not read file size for {input_path.name}: {exc}"
        ) from exc
    return {
        "source_file": str(input_path.resolve()),
        "filename": input_path.name,
        "format": document_format,
        "extraction_method": method,
        "fallback_reason": fallback_reason,
        "file_size_mb": round(file_size_mb, 2),
        "sha256": file_sha256,
        pages_label: pages,
        "pages_label": pages_label,
        "pages": pages,
        "chars": len(text),
        "words": len(text.split()),
        "estimated_tokens": tokens,
        "images_dropped": images_dropped,
        "text": text,
        **structure,
    }


def prepare_output_dir(path: Path) -> None:
    """创建工作目录，防范共享临时目录的两种风险：
    在可预测路径上预先植入的符号链接，以及复用其他用户已拥有的目录
    （两者都可能暴露或篡改提取出的文档文本，
    而这些文本可能敏感）。
    """
    if path.is_symlink():
        raise ExtractionError(
            f"Refusing to use {path}: it is a symbolic link, not a real "
            "directory. Remove it or set BOOK_SKILL_WORKDIR to a private path."
        )
    if path.exists():
        if not path.is_dir():
            raise ExtractionError(f"Refusing to use {path}: it exists and is not a directory.")
        if hasattr(os, "getuid"):
            owner_uid = path.stat().st_uid
            if owner_uid != os.getuid():
                raise ExtractionError(
                    f"Refusing to use {path}: it is owned by a different user "
                    f"(uid {owner_uid}). Set BOOK_SKILL_WORKDIR to a private directory."
                )
            os.chmod(path, 0o700)
    else:
        path.mkdir(parents=True, mode=0o700)


def write_pdf_page_sidecar(sources: list[dict], output_dir: Path) -> Path | None:
    """写入可选的物理页证据，且不改变旧有输出。

    pypdf 的页面文本是独立的文本层视图，并非指向 ``full_text.txt`` 的
    字符偏移映射。当主提取器不同时，需显式标记。
    哈希在提取与本步骤之间发生变化的源文件不会获得页面
    证据，以免引用静默指向另一个 PDF 版本。
    """
    entries = []
    for source in sources:
        if source["format"] != "pdf":
            continue
        entry = {
            "source_file": source["source_file"],
            "source_sha256": source["sha256"],
            "full_text_extraction_method": source["extraction_method"],
            "page_text_extraction_method": "pypdf",
            "status": "unavailable",
            "pages": [],
        }
        try:
            if _sha256_file(source["source_file"]) != source["sha256"]:
                entry["reason"] = "source_changed_since_extraction"
            else:
                records = extract_pypdf_page_records(source["source_file"])
                if _sha256_file(source["source_file"]) != source["sha256"]:
                    entry["reason"] = "source_changed_during_page_extraction"
                elif records is None:
                    entry["reason"] = "pypdf_unavailable_or_failed"
                else:
                    entry["status"] = "ok"
                    page_count_mismatch = bool(source["pages"] and len(records) != source["pages"])
                    if page_count_mismatch:
                        entry["low_confidence_reasons"] = ["page_count_mismatch"]
                    for record in records:
                        record["source_sha256"] = source["sha256"]
                        if page_count_mismatch:
                            record["low_confidence_reasons"].append("page_count_mismatch")
                        if source["extraction_method"] != "pypdf":
                            record["low_confidence_reasons"].append(
                                "different_extractor_from_full_text"
                            )
                        record["requires_manual_review"] = bool(
                            record["low_confidence_reasons"]
                        )
                    entry["pages"] = records
        except OSError as exc:
            entry["reason"] = f"source_unreadable: {type(exc).__name__}"
        entries.append(entry)

    payload = {"schema_version": 1, "sources": entries}
    destination = output_dir / "pdf_pages.json"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=output_dir,
            prefix=".pdf_pages-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, destination)
    except OSError as exc:
        print(f"  [warn] could not write PDF page sidecar: {exc}", file=sys.stderr)
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        return None
    return destination


def print_intro() -> None:
    """每次运行开始时输出两行归属信息。

    在此处输出而非仅写入 SKILL.md，这样无论 agent 如何调用
    提取流程都能看到。内容只说明项目维护者，不提出任何
    请求——请求应放在工作交付之后的末尾。
    """
    sys.stderr.write(
        "book-skill-forge · turns a document into a structured agent skill\n"
        "free and MIT-licensed · maintained in personal time · "
        "github.com/virgiliojr94/book-to-skill\n\n"
    )


def print_usage() -> None:
    """打印独立 CLI 的用法。"""
    print(
        "Usage: book-skill-forge <path-to-document-folder-or-glob>... "
        "[--mode technical|text] [--install-missing ask|yes|no] "
        "[--pdf-page-sidecar]",
        file=sys.stderr,
    )
    print(
        "       book-skill-forge --check    # report which extractors are installed",
        file=sys.stderr,
    )
    print(f"Supported formats: {supported_formats_message()}", file=sys.stderr)


def main():
    print_intro()

    if any(arg in {"-h", "--help"} for arg in sys.argv[1:]):
        print_usage()
        sys.exit(0)

    if "--check" in sys.argv[1:]:
        sys.exit(run_dependency_check())

    if len(sys.argv) < 2:
        print_usage()
        sys.exit(1)
        
    raw_input_paths, extraction_mode, install_mode = parse_arguments(sys.argv)
    
    if not raw_input_paths:
        print("ERROR: No input document, folder, or glob pattern specified.", file=sys.stderr)
        sys.exit(1)
        
    input_files = resolve_input_files(raw_input_paths)
    
    if not input_files:
        print(f"ERROR: No supported files found matching: {', '.join(raw_input_paths)}", file=sys.stderr)
        sys.exit(1)
        
    prepare_output_dir(OUTPUT_DIR)
    
    extracted_sources = []
    combined_texts = []
    errors = []
    
    for file_path in input_files:
        try:
            res = extract_single_file(file_path, extraction_mode, install_mode)
        except ExtractionError as exc:
            print(f"WARNING: Skipping {file_path.name}: {exc}", file=sys.stderr)
            errors.append((file_path, str(exc)))
            continue
        extracted_sources.append(res)
        
        # 用清晰的分隔边界格式化文本
        separator = f"\n\n{'=' * 80}\nSOURCE: {res['filename']} (Path: {res['source_file']})\n{'=' * 80}\n\n"
        combined_texts.append(separator + res["text"])
    
    if not extracted_sources:
        print(f"\nERROR: All {len(errors)} source(s) failed extraction:", file=sys.stderr)
        for path, err in errors:
            print(f"  - {path.name}: {err}", file=sys.stderr)
        sys.exit(1)

    # 调用方可以显式复用工作目录。在替换语料前移除旧的页面证据，
    # 以免后续运行暴露来自其他 PDF 的页面。
    # 若移除失败，则保持原有语料与元数据不变。
    try:
        (OUTPUT_DIR / "pdf_pages.json").unlink(missing_ok=True)
    except OSError as exc:
        print(f"ERROR: Could not remove previous PDF page sidecar: {exc}", file=sys.stderr)
        sys.exit(1)
        
    # 合并文本
    consolidated_text = "".join(combined_texts).strip()
    
    # 保留源文件原有的行尾。在 Windows 上，默认的换行
    # 转换会把提取出的 CRLF 变成 CRCRLF，并在持久化语料被读回时
    # 破坏 setext 标题。
    with OUTPUT_TEXT.open("w", encoding="utf-8", newline="\n") as output_file:
        output_file.write(consolidated_text)
    
    # 汇总元数据
    total_file_size_mb = sum(src["file_size_mb"] for src in extracted_sources)
    total_pages = sum(src["pages"] for src in extracted_sources)
    total_chars = len(consolidated_text)
    total_words = len(consolidated_text.split())
    total_tokens = estimate_tokens(consolidated_text)
    total_images_dropped = sum(
        src["images_dropped"] or 0 for src in extracted_sources
    )
    
    # 仅根据源内容检测结构。full_text.txt 中生成的 SOURCE 横幅
    # 使用 "=" 行，否则可能被当作虚构的 setext 标题，
    # 使结果依赖源路径长度。
    structure_text = "\n\n".join(src["text"] for src in extracted_sources)
    consolidated_structure = detect_structure(structure_text)
    if len(extracted_sources) == 1 and extracted_sources[0]["chapters_method"] == "outline":
        # 大纲来自文件而非文本；重新扫描会丢失该信息。
        src = extracted_sources[0]
        consolidated_structure.update(
            {k: src[k] for k in (
                "chapters_detected",
                "chapters_method",
                "chapter_headings_sample",
                "chapter_titles",
            ) if k in src}
        )
        chapter_titles = src.get("chapter_titles")
        if chapter_titles:
            end_titles = src.get("chapter_range_end_titles")
            consolidated_structure["chapter_ranges"] = chapter_line_ranges(
                consolidated_text,
                chapter_titles,
                range_end_titles=end_titles,
            )
    elif consolidated_structure.get("chapter_titles"):
        # 数字/结构检测基于 `structure_text` 运行，其行号
        # 与 `consolidated_text` 不对齐（SOURCE 横幅只存在于后者），
        # 因此必须通过在最终写入 full_text.txt 的文本中
        # 按标题搜索来解析行范围。
        # （Issue #348）
        consolidated_structure["chapter_ranges"] = chapter_line_ranges(
            consolidated_text,
            consolidated_structure["chapter_titles"],
        )
    structural_sources = [
        src for src in extracted_sources
        if src["chapters_method"] == "structural" and src["chapters_detected"] >= 2
    ]
    if (
        len(extracted_sources) > 1
        and structural_sources
        and all(src["chapters_method"] != "numeric" for src in extracted_sources)
    ):
        # 每个源文件都已选定自己的章节层级。重新扫描
        # 合并后的语料时，若多本书都有 H2 章节，反而会选中 H1 的书名标题
        # （issue #272）。某个源文件中孤立的标题可能只是书名，
        # 因此不会计入章节数。
        consolidated_structure["chapters_detected"] = sum(
            src["chapters_detected"] for src in structural_sources
        )
        consolidated_structure["chapter_headings_sample"] = [
            heading
            for src in structural_sources
            for heading in src["chapter_headings_sample"]
        ][:10]
        consolidated_structure["chapters_method"] = "structural"
    # has_toc 是逐源文件的属性，因此必须按源文件合并，
    # 而不能从合并语料重新推导。detect_structure 只扫描前约
    # 3 万字符，因为目录位于书籍的前置内容中——
    # 但在合并语料上，该窗口只覆盖第一个源文件，
    # 因此后续书籍中的目录不可见，答案会随输入顺序而
    # 改变。每个源文件的结果都已扫描过自己的前置内容，
    # 因此对其取逻辑或即可。
    consolidated_structure["has_toc"] = any(
        src["has_toc"] for src in extracted_sources
    )
    
    metadata = {
        "source_file": "Consolidated from multiple sources" if len(extracted_sources) > 1 else extracted_sources[0]["source_file"],
        "filename": "multi-source" if len(extracted_sources) > 1 else extracted_sources[0]["filename"],
        "format": "mixed" if len(extracted_sources) > 1 else extracted_sources[0]["format"],
        "extraction_method": "multi-method" if len(extracted_sources) > 1 else extracted_sources[0]["extraction_method"],
        "extraction_mode": extraction_mode,
        "file_size_mb": round(total_file_size_mb, 2),
        "pages": total_pages,
        "chars": total_chars,
        "words": total_words,
        "estimated_tokens": total_tokens,
        "estimated_tokens_human": f"~{total_tokens // 1000}K",
        "images_dropped": total_images_dropped,
        # 自描述，以便使用者能准确清理本次运行创建的目录，
        # 而无需重新推导每次运行的默认路径。
        "workdir": str(OUTPUT_DIR),
        "output_text": str(OUTPUT_TEXT),
        "total_sources": len(extracted_sources),
        "sources": [
            {
                "source_file": src["source_file"],
                "filename": src["filename"],
                "format": src["format"],
                "extraction_method": src["extraction_method"],
                "fallback_reason": src["fallback_reason"],
                "file_size_mb": src["file_size_mb"],
                "sha256": src["sha256"],
                "pages": src["pages"],
                "pages_label": src["pages_label"],
                "chars": src["chars"],
                "words": src["words"],
                "estimated_tokens": src["estimated_tokens"],
                "images_dropped": src["images_dropped"],
                "chapters_detected": src["chapters_detected"],
                "chapters_method": src["chapters_method"],
                "chapter_headings_sample": src["chapter_headings_sample"],
                **(
                    {"chapter_titles": src["chapter_titles"]}
                    if "chapter_titles" in src
                    else {}
                ),
                **(
                    {
                        "chapter_ranges": chapter_line_ranges(
                            src["text"],
                            src["chapter_titles"],
                            range_end_titles=src.get("chapter_range_end_titles"),
                        )
                    }
                    if "chapter_titles" in src
                    else {}
                ),
                "has_toc": src["has_toc"]
            }
            for src in extracted_sources
        ],
        **consolidated_structure,
    }
    
    # encoding="utf-8" 是必需的，而非装饰性设置：payload 以
    # ensure_ascii=False 输出，因此任何非 ASCII 的章节标题、文件名或路径
    # 都会原样到达编码器。若不指定，write_text() 会回退到
    # 区域编码，并在 Windows cp1252 环境或 LC_ALL=C 下抛出
    # UnicodeEncodeError——而且是在所有源文件都已提取完毕之后。
    OUTPUT_META.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    page_sidecar = None
    if "--pdf-page-sidecar" in sys.argv[1:]:
        page_sidecar = write_pdf_page_sidecar(extracted_sources, OUTPUT_DIR)
    
    page_line = f"   Total Pages: {total_pages}"
    print("\nExtraction complete:")
    print(f"   Sources : {len(extracted_sources)} processed")
    print(f"   Size    : {total_file_size_mb:.2f} MB")
    print(page_line)
    print(f"   Words   : {total_words:,}")
    print(f"   Tokens  : ~{total_tokens // 1000}K")
    print(
        f"   Chapters: {consolidated_structure['chapters_detected']} detected overall "
        f"({consolidated_structure['chapters_method']})"
    )
    if consolidated_structure["chapters_method"] == "structural" and (
        consolidated_structure["chapters_detected"] <= 1 and total_words > 5000
    ):
        # 数字式 "Chapter N" 标题未找到任何内容，而结构式回退
        # 对一篇足够长的文档只返回一个节。这种组合
        # 绝大多数情况下是检测失败，而非单章书籍，
        # 且在其产物中不可见。
        print(
            "   WARN    : only one section found in a document this long — chapter "
            "detection likely failed; check the headings before generating."
        )
    print(f"   ToC     : {'yes' if consolidated_structure['has_toc'] else 'not detected'}")
    if not consolidated_structure["has_toc"]:
        print(
            "   WARN    : No table of contents detected — chapter mapping in Step 3 "
            "will rely on heading scan only, which may miss or duplicate sections."
        )
    print(f"\n   Workdir -> {OUTPUT_DIR}")
    print(f"   Text    -> {OUTPUT_TEXT}")
    print(f"   Meta    -> {OUTPUT_META}")
    if page_sidecar is not None:
        print(f"   PDF pages -> {page_sidecar}")
    if errors:
        print(f"\n   WARNING: {len(errors)} source(s) skipped due to errors:")
        for path, err in errors:
            print(f"     - {path.name}: {err}")
