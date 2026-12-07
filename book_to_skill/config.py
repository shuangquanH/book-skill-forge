import os
import tempfile
from pathlib import Path

def default_output_dir() -> Path:
    """每次运行的工作目录，对当前进程唯一。

    名称中包含 PID，因此同时运行的两次提取不会互相覆盖。
    此前所有运行共用同一个固定路径（$TMPDIR/book_skill_work），
    于是后完成的运行会静默覆盖前一次的 full_text.txt 和 metadata.json ——
    轮询 metadata.json 的 agent 可能拿到*另一份文档*的提取结果而不报错，
    进而基于错误的来源构建 skill。

    该目录名刻意与旧的固定路径同级，而非其子目录。
    这样旧的清理逻辑删除 "book_skill_work" 时只会一无所获，
    而不会误删正在运行的并发任务。

    BOOK_SKILL_WORKDIR 仍可完全覆盖此设置。
    """
    return Path(tempfile.gettempdir()) / f"book_skill_work-{os.getpid()}"


# 用 `or` 而非 get() 的默认值：否则 BOOK_SKILL_WORKDIR 若被设为空字符串，
# 就会变成 Path("")，也就是当前目录——运行过程
# 会往里填充内容并将其 chmod 为 0700。
OUTPUT_DIR = Path(os.environ.get("BOOK_SKILL_WORKDIR") or default_output_dir())
OUTPUT_TEXT = OUTPUT_DIR / "full_text.txt"
OUTPUT_META = OUTPUT_DIR / "metadata.json"

WORDS_PER_TOKEN = 0.75  # approximate (Latin / whitespace-delimited text)
# CJK 文字几乎或完全不含空白，因此按词切分会把它们
# 低估数个数量级。改为直接按此字符/token 比率统计 CJK 码点
# （见 utils.py 中的 estimate_tokens）。
CJK_CHARS_PER_TOKEN = 1.5  # approximate for cl100k-style tokenizers

TEXT_EXTENSIONS = {".txt", ".text", ".md", ".markdown", ".rst", ".adoc", ".asciidoc"}
HTML_EXTENSIONS = {".html", ".htm", ".xhtml"}
CALIBRE_EBOOK_EXTENSIONS = {".mobi", ".azw", ".azw3"}
SUPPORTED_EXTENSIONS = {
    ".pdf", ".epub", ".docx", ".rtf",
    *TEXT_EXTENSIONS,
    *HTML_EXTENSIONS,
    *CALIBRE_EBOOK_EXTENSIONS,
}

PYTHON_DEPENDENCIES = {
    "pdf_inspector": "pdf-inspector>=1.15,<2",
    "docling": "docling",
    "pypdf": "pypdf",
    "pdfminer": "pdfminer.six",
    "ebooklib": "ebooklib",
    "bs4": "beautifulsoup4",
    "docx": "python-docx",
    "striprtf": "striprtf",
    "trafilatura": "trafilatura",
}


def supported_formats_message() -> str:
    return ", ".join(sorted(SUPPORTED_EXTENSIONS))
