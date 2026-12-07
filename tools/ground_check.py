#!/usr/bin/env python3
"""将生成的 skill 与提取出的源文本对照核验（保真门禁）。

作为 scan_generated_skill.py 的配套工具：安全扫描器查找提示词注入，
本检查器则验证 skill 中关于书籍的论断确实出现在提取的全文中，
且数字与其后跟随的列表一致。之所以需要它，是因为一次性生成章节摘要（第 7 步）时，
可能会用模型记忆填充所要求的 'Worked Example' 位置或分类计数，
而不是依据所给的章节文本。

检查项：
  * claim audit —— 每条 grounding claim 的词项都必须出现在其声明章节在源文本的行号范围内
    （换页符不会合并，因此无法跨页边界拼出某个短语）。
  * worked-example provenance —— 含有 'Worked Example' 小节的章节文件，
    必须至少有一条 grounding claim 记录其词项（迫使生成方说明示例来源）。
  * count-vs-list —— 'two prescriptive (Design, Planning, Positioning)' 却列了三项；
    当数字引出的括号列表与其数量不符时，这是记忆错误，而非风格选择。

用法：python3 tools/ground_check.py SKILL_DIR --source FULL_TEXT --grounding GROUNDING_JSON

grounding.json 由生成方写入工作目录中 full_text.txt 的旁边
（见 SKILL.md 的第 7 步 / 第 9.5b 步）：

  {
    'chapters': {'01': {'start': 1183, 'end': 4152, 'title': 'The ...'}, ...},
    'claims':   [{'id': 'c01', 'chapter': '01', 'claim': '...', 'terms': [...]}]
  }

start/end 是 full_text.txt 中从 1 开始、含端点的行号。

退出码：0 = 已核验，1 = 有需针对源文本修正的问题，2 = 输入有误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Finding:
    """一条保真错误：类型、文件、从 1 开始的行号，以及可据以修复的消息。"""

    kind: str
    path: str
    line: int
    message: str


class GroundingError(Exception):
    """当输入无法读取或清单格式有误时抛出。"""


NUMERALS = {
    'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
    'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12,
}

_WS = re.compile(r'\s+')
_COUNT_LIST = re.compile(
    r'\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})\s+'
    r'([A-Za-z][A-Za-z -]{1,60}?)\s*\(([^()\n]*)\)'
)
_WORKED_EXAMPLE_HEADING = re.compile(r'^#+\s*Worked Example\b', re.MULTILINE)
_CHAPTER_FILE = re.compile(r'ch(\d+)')
_ALL_MD = ('glossary.md', 'patterns.md', 'cheatsheet.md', 'SKILL.md')


_HYPHEN_BREAK = re.compile(r'(\w)- (\w)')


def _norm(text):
    """为词项检索规范化提取产物与空白。

    pdftotext 会把作者原本的 ASCII 撇号输出为排版撇号（U+2019），
    并把跨行断开的词写成 'coun- ter'。此处将两者还原，使真实短语不会因排版差异被拒。
    无空格的连字符（'well-known'）则予以保留。
    """
    text = text.replace('\u2019', "'").replace('\u2018', "'")
    text = _HYPHEN_BREAK.sub(r'\1\2', text)
    return _WS.sub(' ', text).strip().lower()


def _numeral_to_int(token):
    if token.isdigit():
        return int(token)
    return NUMERALS.get(token.lower())


def _chapter_number(name):
    match = _CHAPTER_FILE.search(name)
    return str(int(match.group(1))) if match else None


def _load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise GroundingError('cannot read %s: %s' % (path, exc))


def _load_source(path):
    try:
        return Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError as exc:
        raise GroundingError('cannot read source %s: %s' % (path, exc))


def _page_line_ranges(pages):
    """返回每页的 (start_line, end_line)；行号从 1 开始且含端点。"""
    ranges = []
    cursor = 1
    for page in pages:
        count = len(page.splitlines())
        if count:
            ranges.append((cursor, cursor + count - 1))
            cursor += count
        else:
            ranges.append((cursor, cursor - 1))
    return ranges


def _spans_overlap(page_start, page_end, span_start, span_end):
    return page_start <= span_end and page_end >= span_start


def _split_list_items(inner):
    """按顶层逗号拆分括号列表，并识别最后一个 ' and '
    （例如 '(a, b and c)' 是三项）。存在歧义时返回 []。"""
    items = [part.strip() for part in inner.split(',')]
    items = [item for item in items if item]
    if not items:
        return []
    if len(items) > 1 and ' and ' in items[-1] and items[-1].count(' and ') == 1:
        head, tail = items[-1].split(' and ', 1)
        items = items[:-1] + [head.strip(), tail.strip()]
    return [item for item in items if len(item) > 1]


def audit_claims(manifest, pages, ranges):
    """对每条 claim 的判定：SUPPORTED / WRONG_CHAPTER / UNFOUND（以 Finding 形式返回）。"""
    findings = []
    chapters = manifest.get('chapters') or {}
    claims = manifest.get('claims') or []
    if not isinstance(chapters, dict):
        raise GroundingError('grounding chapters must be an object')
    chapter_ids = {str(int(key)): value for key, value in chapters.items()}
    normalized = [_norm(page) for page in pages]
    for claim in claims:
        claim_id = claim.get('id', '?')
        expected = str(int(claim.get('chapter', '0')))
        span = chapter_ids.get(expected)
        if span is None:
            findings.append(Finding(
                'ERROR', 'grounding.json', 0,
                'claim %s declares chapter %s which has no span in the manifest'
                % (claim_id, expected)))
            continue
        span_start, span_end = int(span['start']), int(span['end'])
        terms = [t for t in (claim.get('terms') or []) if t.strip()]
        found_expected = False
        found_elsewhere = set()
        for idx, page_norm in enumerate(normalized):
            page_start, page_end = ranges[idx]
            if not _spans_overlap(page_start, page_end, span_start, span_end):
                continue
            if any(_norm(t) and _norm(t) in page_norm for t in terms):
                found_expected = True
                break
        if not found_expected:
            for idx, page_norm in enumerate(normalized):
                page_start, page_end = ranges[idx]
                for other_id, other in chapter_ids.items():
                    if other_id == expected:
                        continue
                    o_start, o_end = int(other['start']), int(other['end'])
                    if not _spans_overlap(page_start, page_end, o_start, o_end):
                        continue
                    if any(_norm(t) and _norm(t) in page_norm for t in terms):
                        found_elsewhere.add(other_id)
        if not found_expected and found_elsewhere:
            where = ', '.join(sorted(found_elsewhere))
            findings.append(Finding(
                'ERROR', 'grounding.json', 0,
                'WRONG_CHAPTER %s: expected chapter %s but terms occur only in '
                'chapter(s) %s: %s' % (claim_id, expected, where, claim.get('claim', ''))))
        elif not found_expected:
            findings.append(Finding(
                'ERROR', 'grounding.json', 0,
                'UNFOUND %s: chapter %s text contains none of the claimed terms '
                '(%s) - %s' % (claim_id, expected, ', '.join(terms) or '(no terms)',
                               claim.get('claim', ''))))
    return findings


def _skill_markdown(skill_dir):
    """门禁读取的 Markdown 文件。此处若出现符号链接，意味着检查看不到真实文件，
    因此予以拒绝而非跟随（退出码 2），与 scan_generated_skill.py 的判定一致。
    跟随符号链接会读取到 skill 目录之外的文本。"""
    files = [skill_dir / name for name in _ALL_MD if (skill_dir / name).exists()]
    chapter_dir = skill_dir / 'chapters'
    if chapter_dir.exists():
        if chapter_dir.is_symlink() or not chapter_dir.is_dir():
            raise GroundingError('chapters must be a real directory, not a symbolic link')
        files += sorted(chapter_dir.glob('*.md'))
    for file in files:
        if file.is_symlink():
            raise GroundingError('%s is a symbolic link; refusing to read outside the skill'
                                 % file.relative_to(skill_dir))
    return [file for file in files if file.is_file()]


def audit_worked_examples(manifest, skill_dir, findings):
    """'Worked Example' 小节必须至少有一条属于其章节的 grounding claim，
    以确保生成方已说明需要核验的内容。"""
    chapters = manifest.get('chapters') or {}
    expected_ids = {str(int(key)) for key in chapters}
    claimed_ids = {str(int(c.get('chapter', '0'))) for c in (manifest.get('claims') or [])}
    for file in _skill_markdown(skill_dir):
        if file.parent.name != 'chapters':
            continue
        text = file.read_text(encoding='utf-8', errors='replace')
        heading = _WORKED_EXAMPLE_HEADING.search(text)
        if not heading:
            continue
        number = _chapter_number(file.name)
        if number is None or number not in expected_ids:
            continue
        if number not in claimed_ids:
            line = text[: heading.start()].count('\n') + 1
            findings.append(Finding(
                'ERROR', str(file.relative_to(skill_dir)), line,
                'no grounding terms recorded for the Worked Example in chapter %s'
                % number))


def audit_count_lists(skill_dir, findings):
    """扫描每个 Markdown 文件中的 'N word (a, b, c)' 形式，找出列表项数与
    数字不一致的情况——该计数来自模型记忆，而非文本本身。"""
    for file in _skill_markdown(skill_dir):
        try:
            text = file.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            for match in _COUNT_LIST.finditer(line):
                expected = _numeral_to_int(match.group(1))
                if expected is None or expected > 15:
                    continue
                items = _split_list_items(match.group(3))
                if len(items) < 2:
                    continue
                if len(items) != expected:
                    headword = ' '.join(match.group(2).split())
                    findings.append(Finding(
                        'ERROR', str(file.relative_to(skill_dir)), line_no,
                        'counts %s %s but lists %d item(s): %s'
                        % (expected, headword, len(items), ', '.join(items[:8]))))


def ground_skill(skill_dir, source, grounding):
    """依据源文本和 grounding 清单核验生成的 skill 目录。"""
    skill_dir = Path(skill_dir)
    manifest = _load_json(grounding)
    if 'chapters' not in manifest:
        raise GroundingError('grounding manifest has no chapters object')
    pages = _load_source(source).split('\f')
    ranges = _page_line_ranges(pages)
    findings = []
    findings.extend(audit_claims(manifest, pages, ranges))
    audit_worked_examples(manifest, skill_dir, findings)
    audit_count_lists(skill_dir, findings)
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('path', help='Generated skill directory')
    parser.add_argument('--source', required=True, help='Extracted full_text.txt')
    parser.add_argument('--grounding', required=True, help='grounding.json manifest')
    args = parser.parse_args(argv)
    try:
        findings = ground_skill(args.path, args.source, args.grounding)
    except GroundingError as exc:
        print('ERROR grounding check incomplete: %s' % exc, file=sys.stderr)
        return 2
    if findings:
        for finding in findings:
            location = '%s:%s' % (finding.path, finding.line) if finding.line else finding.path
            print('  %s %s %s' % (finding.kind, location, finding.message))
        print('Grounding check found %d finding(s): fix them against the source text, '
              'not by editing the findings away.' % len(findings))
        print('No files were modified by this check.')
        return 1
    print('Grounding check passed: claims land in their chapters and counts match their lists.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
