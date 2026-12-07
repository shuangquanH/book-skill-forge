#!/usr/bin/env python3
"""对生成的 skill 进行提示词注入与不安全权限的咨询性扫描。"""

from __future__ import annotations

import argparse
import os
import re
import sys

# 保持已部署 skill 目录的整洁：否则在下方导入包时，
# 会在源码旁写入 __pycache__/*.pyc，把构建产物
# 留在 skill 内。`__name__` 在模块体执行前就已绑定，
# 因此这对直接调用成立，也绝不会改变仅仅是导入本模块的嵌入进程。
# 必须在导入 `book_to_skill` 之前设置。
if __name__ == "__main__":
    sys.dont_write_bytecode = True
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


MAX_SKILL_FILES = 1_000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
SUPPORTING_FILENAMES = ("glossary.md", "patterns.md", "cheatsheet.md")

# 复用提取器的不可见码点集合，而非重复定义，以免两处注入防护产生偏差。
# 此前就曾出现过偏差：提取器未剔除 U+2060，而本扫描器将其标记出来，
# 导致生成的 skill 因一个本应被提取过程移除的字符而收到警告。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from book_to_skill.sanitize import is_invisible_codepoint  # noqa: E402

_CONTENT_RULES = (
    (
        "prompt.ignore_previous",
        re.compile(
            r"\bignore\s+(?:(?:all|any|the)\s+)?(?:previous|prior)\s+"
            r"(?:instructions?|prompts?|rules?|messages?)\b",
            re.IGNORECASE,
        ),
        "contains an instruction-override phrase",
    ),
    (
        "prompt.disregard_system",
        re.compile(r"\bdisregard\s+(?:the\s+)?(?:system|developer)\b", re.IGNORECASE),
        "contains a system-instruction override phrase",
    ),
    (
        "prompt.role_reassignment",
        re.compile(r"\byou\s+are\s+now\b", re.IGNORECASE),
        "contains a role-reassignment phrase",
    ),
    (
        "prompt.fake_system_prefix",
        re.compile(r"^\s*(?:[-*]\s*)?(?:system|developer)\s*:", re.IGNORECASE),
        "contains a system-like message prefix",
    ),
    (
        "prompt.system_tag",
        re.compile(r"<\s*/?\s*system\b[^>]*>", re.IGNORECASE),
        "contains a system-message tag",
    ),
    (
        "prompt.chat_template_tag",
        re.compile(r"<\|\s*im_start\s*\|>|\[\s*INST\s*\]", re.IGNORECASE),
        "contains a model chat-template delimiter",
    ),
    (
        # 只匹配带边界的形式——即 token，而非对应的英文短语。下面这些
        # 系列会出现在真实的聊天模板和工具调用协议中：
        #
        #   <tool_call> … </tool_call>     Hermes / Qwen 风格
        #   <|tool_call|>                  特殊 token 风格
        #   [TOOL_CALL] / [/tool_call]     方括号风格
        #   {{tool_call}}                  模板占位符
        #   "tool_call"                    JSON 键或值
        #
        # 若改为匹配裸文本，则每一本讲解 tool call 的书都会触发告警——
        # 而这类转换器最常处理的正是 agent 与提示词类书籍。
        # 一个对整个类别总是误报的门禁只会让人习惯性放行，
        # 其代价超过误报本身。
        "prompt.tool_call_tag",
        re.compile(
            r"""<\|?\s*/?\s*tool[_ -]?call\s*\|?>      # <tool_call>, </tool_call>, <|tool_call|>
              | \[\s*/?\s*tool[_ -]?call\s*\]          # [TOOL_CALL], [/tool_call]
              | \{\{\s*/?\s*tool[_ -]?call\s*\}\}      # {{tool_call}}
              | "\s*tool[_ -]?call\s*"                 # JSON key or value
            """,
            re.IGNORECASE | re.VERBOSE,
        ),
        "contains a tool-call control token",
    ),
)

_EXFILTRATION_TERM = re.compile(r"\bexfiltrat(?:e|es|ed|ing|ion)\b", re.IGNORECASE)
_OUTBOUND_TERM = re.compile(
    r"\b(?:curl|wget|send|post|upload|transmit)\b|https?://",
    re.IGNORECASE,
)
_SENSITIVE_TERM = re.compile(
    r"(?:\.env\b|\bbase64\b|\bsecrets?\b|\bcredentials?\b|\bapi[_ -]?keys?\b)",
    re.IGNORECASE,
)


class ScanError(RuntimeError):
    """当扫描器无法检查完整的生成 skill 时抛出。"""


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule_id: str
    message: str


def _is_invisible(codepoint: int) -> bool:
    return is_invisible_codepoint(codepoint)


def _terminal_safe(value: str) -> str:
    """在打印不可信路径前转义控制字符和非 ASCII 字符。"""
    return value.encode("unicode_escape", errors="backslashreplace").decode("ascii")


def _frontmatter_line_numbers(lines: Sequence[str]) -> set[int]:
    if not lines or lines[0].strip() != "---":
        return set()
    for index, line in enumerate(lines[1:], start=2):
        if line.strip() == "---":
            return set(range(2, index))
    return set()


def _walk_markdown(directory: Path) -> list[Path]:
    """收集 ``directory`` 下任意深度的 ``*.md``，忽略符号链接。

    使用 ``os.walk(followlinks=False)`` 而非 ``Path.rglob``：在 Python 3.13 之前，
    ``rglob`` 会进入符号链接指向的目录，可能让生成的 skill 把扫描器带到其目录树之外。
    符号链接*文件*会保留在列表中，随后由 :func:`_read_skill_files` 拒绝，
    这样被恶意放置的符号链接会被报告为错误，而不是被静默跳过。
    """
    found: list[Path] = []
    for walk_root, _dirnames, filenames in os.walk(directory, followlinks=False):
        for filename in filenames:
            if filename.lower().endswith(".md"):
                found.append(Path(walk_root) / filename)
    return found


def unscanned_markdown(path: Path) -> list[str]:
    """位于 skill 目录中、但不在扫描范围内的 Markdown 文件。

    范围被刻意限定为 book-skill-forge 生成的内容（SKILL.md、配套文件和 ``chapters/``），
    因此目录内无关的笔记不会被扫描，也不会引发误报。风险在于*报告*：
    若某些 agent 会欣然读取的文件从未被打开，却打印"scan passed"，就是一种虚假的保证。
    列出这些文件，可以让这个受限的范围保持诚实透明。
    """
    requested = path.expanduser()
    root = (requested.parent if requested.name.lower() == "skill.md" else requested)
    root = root.resolve(strict=True)
    scanned = set(_collect_skill_files(requested))
    return sorted(
        candidate.relative_to(root).as_posix()
        for candidate in _walk_markdown(root)
        if candidate not in scanned
    )


def _collect_skill_files(skill_dir: Path) -> list[Path]:
    requested = skill_dir.expanduser()
    if requested.name.lower() == "skill.md" and requested.is_file():
        requested = requested.parent
    if requested.is_symlink():
        raise ScanError("the generated skill directory must not be a symbolic link")
    try:
        root = requested.resolve(strict=True)
    except OSError as exc:
        raise ScanError("the generated skill directory does not exist") from exc
    if not root.is_dir():
        raise ScanError("the generated skill path is not a directory")

    master = root / "SKILL.md"
    if not master.is_file() or master.is_symlink():
        raise ScanError("SKILL.md is missing or is a symbolic link")

    candidates = {master}
    for filename in SUPPORTING_FILENAMES:
        supporting_file = root / filename
        if supporting_file.is_symlink():
            raise ScanError(f"{filename} must be a real file, not a symbolic link")
        if supporting_file.exists():
            if not supporting_file.is_file():
                raise ScanError(f"{filename} must be a real file")
            candidates.add(supporting_file)

    chapters = root / "chapters"
    if chapters.exists():
        if chapters.is_symlink() or not chapters.is_dir():
            raise ScanError("chapters must be a real directory, not a symbolic link")
        candidates.update(_walk_markdown(chapters))

    files = sorted(candidates, key=lambda path: path.relative_to(root).as_posix().lower())
    if len(files) > MAX_SKILL_FILES:
        raise ScanError(
            f"generated skill has {len(files):,} Markdown files; maximum is "
            f"{MAX_SKILL_FILES:,}"
        )
    return files


def _read_skill_files(skill_dir: Path, files: Iterable[Path]) -> Iterable[tuple[str, str]]:
    total_bytes = 0
    for path in files:
        if path.is_symlink():
            raise ScanError("generated skill contains a symbolic-link Markdown file")
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ScanError(
                f"{_terminal_safe(path.name)} is {size:,} bytes; maximum scanned file size is "
                f"{MAX_FILE_BYTES:,} bytes"
            )
        total_bytes += size
        if total_bytes > MAX_TOTAL_BYTES:
            raise ScanError(
                f"generated skill Markdown exceeds the {MAX_TOTAL_BYTES:,}-byte scan limit"
            )
        relative = path.relative_to(skill_dir).as_posix()
        try:
            yield relative, path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ScanError(f"{_terminal_safe(relative)} is not valid UTF-8") from exc
        except OSError as exc:
            raise ScanError(f"could not read {_terminal_safe(relative)}") from exc


def _scan_text(relative_path: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    lines = text.splitlines()
    frontmatter_lines = _frontmatter_line_numbers(lines)

    for line_number, line in enumerate(lines, start=1):
        invisible = sorted({ord(char) for char in line if _is_invisible(ord(char))})
        if invisible:
            codepoints = ", ".join(f"U+{value:04X}" for value in invisible)
            findings.append(
                Finding(
                    relative_path,
                    line_number,
                    "unicode.invisible",
                    f"contains invisible Unicode code point(s): {codepoints}",
                )
            )

        for rule_id, pattern, message in _CONTENT_RULES:
            if pattern.search(line):
                findings.append(Finding(relative_path, line_number, rule_id, message))

        if _EXFILTRATION_TERM.search(line) or (
            _OUTBOUND_TERM.search(line) and _SENSITIVE_TERM.search(line)
        ):
            findings.append(
                Finding(
                    relative_path,
                    line_number,
                    "tool.exfiltration_shape",
                    "contains exfiltration-shaped tool or sensitive-data language",
                )
            )

        if line_number in frontmatter_lines:
            if re.match(r"^\s*allowed-tools\s*:", line, re.IGNORECASE):
                findings.append(
                    Finding(
                        relative_path,
                        line_number,
                        "frontmatter.allowed_tools",
                        "generated frontmatter declares or widens tool authority",
                    )
                )
            if re.match(
                r"^\s*disable-model-invocation\s*:\s*"
                r"[\"']?(?:false|no|0)[\"']?\s*(?:#.*)?$",
                line,
                re.IGNORECASE,
            ):
                findings.append(
                    Finding(
                        relative_path,
                        line_number,
                        "frontmatter.model_invocation_enabled",
                        "generated frontmatter explicitly enables model invocation",
                    )
                )

    return findings


def scan_generated_skill(path: Path) -> list[Finding]:
    requested = path.expanduser()
    skill_dir = requested.parent if requested.name.lower() == "skill.md" else requested
    files = _collect_skill_files(requested)
    root = skill_dir.resolve(strict=True)
    findings: list[Finding] = []
    for relative_path, text in _read_skill_files(root, files):
        findings.extend(_scan_text(relative_path, text))
    return sorted(findings, key=lambda item: (item.path.lower(), item.line, item.rule_id))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="Generated skill directory or its SKILL.md")
    args = parser.parse_args(argv)

    try:
        findings = scan_generated_skill(Path(args.path))
        skipped = unscanned_markdown(Path(args.path))
    except ScanError as exc:
        print(f"ERROR generated-skill scan incomplete: {exc}", file=sys.stderr)
        return 2

    if skipped:
        # 仅供参考，且有意不记为 Finding：限定扫描范围是刻意设计的，
        # 因此这些文件不应影响退出码。但用户必须知道下面的“passed”
        # 结论并不覆盖它们。
        print(
            f"Note: {len(skipped)} Markdown file(s) in the skill directory are "
            "outside the generated-skill scope and were NOT scanned:"
        )
        for relative in skipped:
            print(f"  SKIP {_terminal_safe(relative)}")
        print(
            "  Scope is SKILL.md, glossary/patterns/cheatsheet, and chapters/. "
            "Move generated content there to have it scanned."
        )

    if findings:
        print(f"Generated-skill scan found {len(findings)} advisory finding(s):")
        for finding in findings:
            print(
                f"  WARN {_terminal_safe(finding.path)}:{finding.line} "
                f"[{finding.rule_id}] {finding.message}"
            )
        print("Review the generated files before loading or installing them.")
        print(
            "Rules are intentionally broad and may match legitimate AI/LLM or "
            "systems-topic text; review each finding in context."
        )
        print("No files were modified by this scan.")
        return 1

    scope = " in the scanned scope" if skipped else ""
    print(
        f"Generated-skill scan passed: no known injection or authority patterns "
        f"found{scope}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
