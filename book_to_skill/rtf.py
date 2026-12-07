import codecs
import html
import re
import sys
from book_to_skill.text import read_text_file
from book_to_skill.exceptions import ExtractionError


# RTF Unicode 转义：\uN（有符号十进制）后跟其回退字符。
# 解码该码点并丢弃标准的单个回退字符——\'XX 十六进制字节或字面量 "?"。
# 假定采用默认的 \uc1（一个回退字符）；不解析 \ucN 指令
# 以及多字符/分组回退（仅作尽力而为的回退处理）。
_RTF_UNICODE = re.compile(r"\\u(-?\d+)[ ]?(?:\\'[0-9a-fA-F]{2}|\?)?")
_RTF_HEX_RUN = re.compile(r"(?:\\'[0-9a-fA-F]{2})+")
_RTF_ANSI_CODEPAGE = re.compile(r"\\ansicpg(\d+)")


def _rtf_unicode_repl(match: re.Match) -> str:
    cp = int(match.group(1)) % 0x10000      # RTF 使用有符号 16 位；负数按模回绕
    if cp == 0 or 0xD800 <= cp <= 0xDFFF:   # NUL 与孤立代理项：文本中不应保留
        return ""
    return chr(cp)


def _decode_rtf_unicode(raw: str) -> str:
    """先合并相邻的 UTF-16 代理项转义，再丢弃孤立的半代理项。"""
    out: list[str] = []
    cursor = 0
    escapes = iter(_RTF_UNICODE.finditer(raw))
    match = next(escapes, None)
    while match is not None:
        out.append(raw[cursor:match.start()])
        high = int(match.group(1)) % 0x10000
        following = next(escapes, None)
        if (
            0xD800 <= high <= 0xDBFF
            and following is not None
            and following.start() == match.end()
        ):
            low = int(following.group(1)) % 0x10000
            if 0xDC00 <= low <= 0xDFFF:
                out.append(chr(0x10000 + (high - 0xD800) * 0x400 + low - 0xDC00))
                cursor = following.end()
                match = next(escapes, None)
                continue
        out.append(_rtf_unicode_repl(match))
        cursor = match.end()
        match = following
    out.append(raw[cursor:])
    return "".join(out)


def _rtf_ansi_encoding(raw: str) -> str:
    """返回声明的 ANSI 代码页，默认为 Windows-1252。"""
    match = _RTF_ANSI_CODEPAGE.search(raw)
    encoding = f"cp{match.group(1)}" if match else "cp1252"
    try:
        codecs.lookup(encoding)
    except LookupError:
        return "cp1252"
    return encoding


def _decode_hex_run(match: re.Match, encoding: str) -> str:
    payload = bytes(
        int(value, 16)
        for value in re.findall(r"[0-9a-fA-F]{2}", match.group(0))
    )
    return payload.decode(encoding, errors="replace")


# 内容为元数据或格式表而非文档正文的 RTF 分组。仅剥离其中的控制字
# （即下方清理逻辑的做法）会留下残余：字体与样式*名称*、生成器
# 字符串，以及 \info 中的标题/作者都会混入提取出的书籍文本。
_SKIP_DESTINATIONS = frozenset({
    "fonttbl",            # {\fonttbl{\f0\fnil Calibri;}}   -> "Calibri;"
    "colortbl",           # {\colortbl;\red255...;}          -> ";;;"
    "stylesheet",         # {\stylesheet{\s0 Normal;}}       -> "Normal;"
    "info",               # {\info{\title X}{\author Y}}     -> "XY"
    "listtable", "listoverridetable", "revtbl", "rsidtbl",
    "latentstyles", "datastore", "themedata", "colorschememapping",
    "filetbl", "xmlnstbl", "pgptbl", "protusertbl", "userprops",
    "docvar",
    "pict", "objdata",    # 二进制图像 / OLE 负载，以十六进制文本形式存在
    "bkmkstart", "bkmkend",
})

# 分组的第一个控制字，允许 "\*" 可忽略目标前缀：
# "{\fonttbl"、"{\*\generator"、"{\*\bkmkstart"。
_GROUP_DESTINATION = re.compile(r"\\\*?\\?([a-zA-Z]+)")


def _strip_destination_groups(raw: str) -> str:
    """删除不含文档正文的 RTF 分组。

    跟踪花括号深度，以便丢弃整个分组而非仅丢弃其控制字。
    根据 RTF 规范，不认识 ``\\*`` 目标的读取器必须跳过整个分组，
    这同时处理了 ``\\*\\generator`` 以及任何无需点名的厂商扩展。
    转义的 ``\\{`` / ``\\}`` / ``\\\\`` 不被当作分隔符。

    一个有用的副作用：对于域，``{\\field{\\*\\fldinst HYPERLINK ...}
    {\\fldrslt visible text}}`` 会保留结果而丢弃指令。
    """
    out: list[str] = []
    index = 0
    depth = 0
    skip_at_depth = 0  # 处于被跳过分组内时非零
    length = len(raw)

    while index < length:
        char = raw[index]

        # 转义字面量："\{"、"\}"、"\\" 是文本，绝不是分组分隔符。
        if char == "\\" and index + 1 < length and raw[index + 1] in "{}\\":
            if not skip_at_depth:
                out.append(raw[index:index + 2])
            index += 2
            continue

        if char == "{":
            depth += 1
            if not skip_at_depth:
                match = _GROUP_DESTINATION.match(raw, index + 1)
                ignorable = raw.startswith("{\\*", index)
                if ignorable or (match and match.group(1) in _SKIP_DESTINATIONS):
                    skip_at_depth = depth
                else:
                    out.append(char)
            index += 1
            continue

        if char == "}":
            if skip_at_depth and depth == skip_at_depth:
                skip_at_depth = 0
            elif not skip_at_depth:
                out.append(char)
            depth -= 1
            index += 1
            continue

        if not skip_at_depth:
            out.append(char)
        index += 1

    if skip_at_depth:
        # 未闭合的目标分组：文件已损坏，未闭合花括号之后的内容刚被丢弃，
        # 那可能是整本书。泄漏少量元数据残余是较轻的恶果，因此退回未扫描的
        # 文本，而不是返回一份被截断的文档。
        return raw

    return "".join(out)


def strip_rtf_fallback(raw: str) -> str:
    # 先整体丢弃元数据/表格分组，使其内容不会进入后续控制字清理——
    # 否则清理会剥离标记，只留下名称，仿佛它们是正文一般。
    raw = _strip_destination_groups(raw)
    # 在任何控制处理之前暂存转义字面量："\\\\u945?" 或 "\\\\tab" 中的
    # 第二个反斜杠属于显示文本，而非生效的控制字。
    # 此步骤须在目标分组扫描之后进行，后者需要原始花括号与转义来识别整个
    # 非内容分组。最长的转义优先处理。
    raw = (
        raw.replace("\\\\", "\x01")
        .replace("\\{", "\x02")
        .replace("\\}", "\x03")
    )
    ansi_encoding = _rtf_ansi_encoding(raw)
    raw = _decode_rtf_unicode(raw)   # 先解码 \uN 转义
    # 紧跟 \uN 的十六进制字节是其兼容性回退，已被上方 _RTF_UNICODE 消费。
    # 剩余的 \'hh 转义均为真实文档文本。将相邻字节成串解码，
    # 以使多字节代码页正常工作。
    raw = _RTF_HEX_RUN.sub(
        lambda match: _decode_hex_run(match, ansi_encoding), raw
    )
    # \line 表示必需的换行；不要匹配更长的控制字（如 \linebetcol）。
    # 其后紧跟的单个空格是 RTF 分隔符，而非文本。
    raw = re.sub(r"\\line(?![a-zA-Z])(?:-?\d+)? ?", "\n", raw)
    # 将 \pard 的既有处理保持独立：\par 匹配器不得将其
    # （或更长的词，如 Word 的 \pararsidN 修订 id）当作换行。
    raw = re.sub(r"\\pard", "\n", raw)
    # 与 \line 类似，\par 可带一个有符号数值参数并消耗一个分隔符空格。
    # 该参数之后同样要求有分隔符。
    raw = re.sub(
        r"\\par(?![a-zA-Z])(?:-?\d+)?(?![a-zA-Z0-9]) ?",
        "\n",
        raw,
    )
    raw = re.sub(r"\\tab", "\t", raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", raw)
    raw = raw.replace("{", "").replace("}", "")
    raw = raw.replace("\x01", "\\").replace("\x02", "{").replace("\x03", "}")
    return html.unescape(raw)


def extract_rtf(rtf_path: str) -> tuple[str, str]:
    raw = read_text_file(rtf_path)
    if raw is None:
        raise ExtractionError(f"Could not read RTF file: {rtf_path}")

    try:
        from striprtf.striprtf import rtf_to_text
        text = rtf_to_text(raw)
        if text.strip():
            return text, "striprtf"
    except ImportError:
        # striprtf 是可选依赖；回退到下方内置的正则 RTF 剥离器。
        pass
    except Exception as e:
        print(f"  [warn] extract_rtf/striprtf failed: {type(e).__name__}: {e}", file=sys.stderr)

    return strip_rtf_fallback(raw), "rtf-regex"
