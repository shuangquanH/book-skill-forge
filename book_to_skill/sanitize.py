from __future__ import annotations

import unicodedata


# 用于隐藏"文档携带型提示注入"的不可见码点。按攻击形态分组，
# 以便每一项背后的判断依据都可复核。
#
# 1. 零宽与不可见间隔符。渲染时不可见，因此夹在其中的文字对阅读页面的人不可见，
#    但对模型而言一目了然。
_ZERO_WIDTH_CODEPOINTS = frozenset({
    0x200B,  # ZERO WIDTH SPACE
    0x200C,  # ZERO WIDTH NON-JOINER
    0x200D,  # ZERO WIDTH JOINER
    0x2060,  # WORD JOINER
    0xFEFF,  # ZERO WIDTH NO-BREAK SPACE / 位置 0 之外的 BOM
    0x00AD,  # SOFT HYPHEN —— 除换行处外不可见
    0x034F,  # COMBINING GRAPHEME JOINER —— 完全无渲染效果
    0x180E,  # MONGOLIAN VOWEL SEPARATOR
    0x2061,  # FUNCTION APPLICATION
    0x2062,  # INVISIBLE TIMES
    0x2063,  # INVISIBLE SEPARATOR
    0x2064,  # INVISIBLE PLUS
})

# 2. 双向格式控制符——即 Trojan Source 类
#    （CVE-2021-42574）。它们不改变模型读取的字符序列，
#    而是改变人类"看到"的顺序。精心构造的一行可以显示为无害的学习建议，
#    而模型却读到注入的指令，导致批准生成 skill 的审阅者与加载它的 agent
#    所见不一致。移除它们可使渲染顺序与逻辑顺序一致。
#
#    合法的从右到左书籍不受影响：Unicode 双向算法
#    从字符自身推导方向，因此阿拉伯文和希伯来文即使没有这些字符
#    仍会从右向左渲染。仅丢弃显式嵌入、覆盖和隔离符，
#    连续性正文基本从不需要它们。
_BIDI_CONTROL_CODEPOINTS = frozenset({
    0x200E,  # LEFT-TO-RIGHT MARK
    0x200F,  # RIGHT-TO-LEFT MARK
    0x061C,  # ARABIC LETTER MARK
    0x202A,  # LEFT-TO-RIGHT EMBEDDING
    0x202B,  # RIGHT-TO-LEFT EMBEDDING
    0x202C,  # POP DIRECTIONAL FORMATTING
    0x202D,  # LEFT-TO-RIGHT OVERRIDE
    0x202E,  # RIGHT-TO-LEFT OVERRIDE
    0x2066,  # LEFT-TO-RIGHT ISOLATE
    0x2067,  # RIGHT-TO-LEFT ISOLATE
    0x2068,  # FIRST STRONG ISOLATE
    0x2069,  # POP DIRECTIONAL ISOLATE
})

# 3. 并非格式控制符（因此基于类别的过滤器会漏掉）但仍渲染为空白宽度的字符。
#    与空格不同，它们属于字母，因此能在空白规范化后留存，可用于填充隐藏文本。
_INVISIBLE_LETTER_CODEPOINTS = frozenset({
    0x115F,  # HANGUL CHOSEONG FILLER
    0x1160,  # HANGUL JUNGSEONG FILLER
    0x3164,  # HANGUL FILLER
    0xFFA0,  # HALFWIDTH HANGUL FILLER
})

# 5. 已弃用/注释类格式控制符。均为 Cf 类别、
#    Default_Ignorable，且渲染为空——与第 1 组相同的不可见
#    格式控制形态，只是原列表遗漏的区块。
#    它们对提取出的书籍正文毫无用处。
_ANNOTATION_FORMAT_CODEPOINTS = frozenset({
    0x206A,  # INHIBIT SYMMETRIC SWAPPING
    0x206B,  # ACTIVATE SYMMETRIC SWAPPING
    0x206C,  # INHIBIT ARABIC FORM SHAPING
    0x206D,  # ACTIVATE ARABIC FORM SHAPING
    0x206E,  # NATIONAL DIGIT SHAPES
    0x206F,  # NOMINAL DIGIT SHAPES
    0xFFF9,  # INTERLINEAR ANNOTATION ANCHOR
    0xFFFA,  # INTERLINEAR ANNOTATION SEPARATOR
    0xFFFB,  # INTERLINEAR ANNOTATION TERMINATOR
})

# 本文件其他分组均未覆盖的 Default_Ignorable 载体。与下方
# _VARIATION_SELECTOR_RANGES 中的变体选择符类似，它们附加在基字符之后
# 且渲染为空，因此连续的一串可编码读者永远看不到的载荷；
# 与之不同的是，它们分散在三个区块和两个类别中，
# 因此单一范围或 Cf 过滤器都无法将其一网打尽。
# 上方的 U+180E 属于同一个蒙古文区块，这使得其旁边的自由变体选择符
# 成为遗漏而非有意的取舍。
#
# 根据 DerivedCoreProperties.txt，这些是谓词尚未覆盖的
# 已分配 Default_Ignorable_Code_Point 条目——并非永久封闭该属性的集合。
# U+180F 直到 Unicode 14.0 才被分配，因此更新的 UCD 可能增加更多；
# 静态列表是本文件已经做出的权衡。
#
# 丢弃它们的代价与 _VARIATION_SELECTOR_RANGES 已接受的代价相同：
# 丢失仍会渲染的字符上的字形整形提示。这确实意味着真正的蒙古文和高棉文
# 文本整形结果会不同，因此可见的近邻字符不在此集合中——
# U+180A MONGOLIAN NIRUGU、U+17B6 KHMER VOWEL SIGN AA、
# U+1BC9F DUPLOYAN PUNCTUATION CHINOOK FULL STOP——
# 以及 Unicode 因承载含义而从 Default_Ignorable 中剔除的 Cf 码点：
# 阿拉伯文与凯提文数字记号，以及埃及象形文字连接符。
# 这与 #178 围绕 U+2800 所划的界限一致。
_DEFAULT_IGNORABLE_CARRIER_CODEPOINTS = frozenset({
    0x180B,   # MONGOLIAN FREE VARIATION SELECTOR ONE
    0x180C,   # MONGOLIAN FREE VARIATION SELECTOR TWO
    0x180D,   # MONGOLIAN FREE VARIATION SELECTOR THREE
    0x180F,   # MONGOLIAN FREE VARIATION SELECTOR FOUR（Unicode 14.0 中分配）
    0x17B4,   # KHMER VOWEL INHERENT AQ
    0x17B5,   # KHMER VOWEL INHERENT AA
    0x1BCA0,  # SHORTHAND FORMAT LETTER OVERLAP
    0x1BCA1,  # SHORTHAND FORMAT CONTINUING OVERLAP
    0x1BCA2,  # SHORTHAND FORMAT DOWN STEP
    0x1BCA3,  # SHORTHAND FORMAT UP STEP
})

_INVISIBLE_CODEPOINTS = (
    _ZERO_WIDTH_CODEPOINTS
    | _BIDI_CONTROL_CODEPOINTS
    | _INVISIBLE_LETTER_CODEPOINTS
    | _ANNOTATION_FORMAT_CODEPOINTS
    | _DEFAULT_IGNORABLE_CARRIER_CODEPOINTS
)

# 4. Unicode 标签区块。原本用于语言标签，如今被用来将整个 ASCII 载荷
#    伪装成不可见的"标签"字符夹带进来。
_TAG_BLOCK_START = 0xE0000
_TAG_BLOCK_END = 0xE007F

# 5. 变体选择符。与标签区块相同的夹带手法，只是换到了更能穿过各类处理链的区块：
#    每个选择符承载 256 个值之一，因此跟在任意基字符之后的一串选择符
#    可编码任意载荷，同时完全不渲染。它们属于组合字符而非格式控制符，
#    因此捕获 Cf 的基于类别的过滤器会完全漏掉它们。
#
#    丢弃它们仅损失已渲染字符上的表情/文本呈现提示，
#    这比上方 U+200D 通过拆分 emoji ZWJ 序列已经接受的损失更小。
_VARIATION_SELECTOR_RANGES = (
    (0xFE00, 0xFE0F),    # VARIATION SELECTOR-1 .. -16
    (0xE0100, 0xE01EF),  # VARIATION SELECTOR-17 .. -256（补充）
)

# 7. 行间注释控制符。符合规范的渲染器会隐藏锚点与终止符之间的注释，
#    因此人类永远看不到的文本仍会被模型完整读取——
#    这正是本模块要弥合的同一道裂缝。
# 6. 已弃用的格式控制符。属于 Cf 类别且 Default_Ignorable，
#    在提取出的书籍正文中无合法用途；由 #182 贡献。
_DEPRECATED_FORMAT_RANGE = (0x206A, 0x206F)

_ANNOTATION_CODEPOINTS = frozenset({
    0xFFF9,  # INTERLINEAR ANNOTATION ANCHOR
    0xFFFA,  # INTERLINEAR ANNOTATION SEPARATOR
    0xFFFB,  # INTERLINEAR ANNOTATION TERMINATOR
})

# 8. 乐谱连梁与乐句控制符：零宽格式字符，
#    不仅可用于乐谱，也可在任意位置填充隐藏文本。
_MUSICAL_FORMAT_RANGE = (0x1D173, 0x1D17A)


# 9. 康熙部首（U+2F00–U+2FDF）。当 PDF 的嵌入字体子集没有正确的 Unicode 映射时，
#    会在本应是字符的位置输出部首，于是 "判断力" 被提取为 "判断⼒"，
#    而页面上看起来毫无异常。流程仍报告成功，但此后每一次 grep、章节标题匹配
#    和主题索引都作用在无法被检索的文本上（#274）。
#
#    该区块中的每个码点都带有 Unicode 兼容性分解，
#    因此 NFKC 就是全部映射——既无需维护与 Unicode 同步的表，
#    也无需逐部首做出需要辩护的判断。
#
#    折叠刻意限定在该区块内。若对整段文本应用 NFKC，
#    还会改写全角形式、连字、带圈数字和 CJK 兼容汉字：
#    这些都是 sanitize.py 不得触碰的合法正文
#    （参见 test_normalization_is_scoped_to_kangxi_radicals）。
#
#    CJK 部首补充（U+2E80–U+2EF3）是问题的另一半，
#    但刻意*不*在此处折叠。Unicode 未为该区块定义分解，
#    其映射只能靠人工整理的表而非直接查找——
#    而且有些条目根本不应折叠，因为 U+2EEB 之流是普通的日文汉字
#    （⻫ 是 匀，而非 二 的部首形态）。
_KANGXI_RADICAL_RANGE = (0x2F00, 0x2FDF)


def _kangxi_radical_fold() -> dict[int, str]:
    """将每个具有兼容形式的康熙部首映射到其对应汉字。"""
    fold: dict[int, str] = {}
    for codepoint in range(_KANGXI_RADICAL_RANGE[0], _KANGXI_RADICAL_RANGE[1] + 1):
        radical = chr(codepoint)
        ideograph = unicodedata.normalize("NFKC", radical)
        if ideograph != radical:
            fold[codepoint] = ideograph
    return fold


# 通过 str.translate 应用，因此只触及列出的码点。
_KANGXI_RADICAL_FOLD = str.maketrans(_kangxi_radical_fold())


def fold_cjk_radicals(text: str) -> str:
    """将康熙部首替换为其所代表的汉字。

    之所以从 :func:`sanitize_extracted_text` 中单独暴露，是因为这是
    可读性修复而非安全剥离：不删除任何内容，因此不应计入
    :func:`sanitize_extracted_text` 报告的不可见码点数量。
    """
    return text.translate(_KANGXI_RADICAL_FOLD)


def is_invisible_codepoint(codepoint: int) -> bool:
    """若码点渲染为空且应被剥离，则返回 True。

    单独暴露是为了让生成 skill 的扫描器能精确标记提取时被剥离的内容。
    当两个集合出现偏差时，提取器放过的字符会被扫描器警告——
    更糟的是，两层都不覆盖该字符。
    """
    # 显式集合已包含注释类和已弃用的控制符。
    if codepoint in _INVISIBLE_CODEPOINTS:
        return True
    # 其余所有范围都起始于 BMP 变体选择符或其之上。
    if codepoint < _VARIATION_SELECTOR_RANGES[0][0]:
        return False
    return (
        _VARIATION_SELECTOR_RANGES[0][0] <= codepoint <= _VARIATION_SELECTOR_RANGES[0][1]
        or _MUSICAL_FORMAT_RANGE[0] <= codepoint <= _MUSICAL_FORMAT_RANGE[1]
        or _TAG_BLOCK_START <= codepoint <= _TAG_BLOCK_END
        or _VARIATION_SELECTOR_RANGES[1][0] <= codepoint <= _VARIATION_SELECTOR_RANGES[1][1]
    )


def sanitize_extracted_text(text: str) -> tuple[str, int]:
    """移除用于文档携带型提示注入的不可见码点。

    康熙部首会在过程中折叠为对应汉字（参见
    :func:`fold_cjk_radicals`），因为它们是损坏字符而非攻击，
    因此不计入返回的移除总数。
    """
    if text.isascii():
        return text, 0

    # 仅替换需要改动的不同字符，避免对多语言文本中每个可见字符
    # 都执行转换查找。
    cleaned = text
    for codepoint in map(ord, set(text)):
        if is_invisible_codepoint(codepoint):
            cleaned = cleaned.replace(chr(codepoint), "")
        elif codepoint in _KANGXI_RADICAL_FOLD:
            cleaned = cleaned.replace(chr(codepoint), _KANGXI_RADICAL_FOLD[codepoint])

    # 每个康熙部首折叠为一个汉字，因此只有删除才会改变长度。
    return cleaned, len(text) - len(cleaned)
