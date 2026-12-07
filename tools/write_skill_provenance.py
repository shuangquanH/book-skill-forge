#!/usr/bin/env python3
"""向生成的 skill 目录写入可选的 provenance.json（模式 1）。

复制提取器已记录在 metadata.json 中的各来源指纹
（filename、sha256、format、extraction_method），并补充提取模式、生成器版本和生成日期。
此处不做哈希计算、不调用模型，也不写入任何书籍正文。仅使用标准库。

该文件只是元数据：SKILL.md 和章节文件从不依赖它，因此缺少 provenance.json 的
skill 仍然是有效的 skill。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

SCHEMA_VERSION = 1
PROVENANCE_FILENAME = "provenance.json"
GENERATOR_NAME = "book-skill-forge"

_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_VERSION_RE = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
_REPO_ROOT = Path(__file__).resolve().parents[1]


def generator_version() -> str:
    """从当前仓库的 pyproject.toml 读取版本；缺失时返回 "unknown"。"""
    try:
        text = (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    match = _VERSION_RE.search(text)
    return match.group(1) if match else "unknown"


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def build_provenance(metadata: Any, *, version: str, generated_on: str) -> dict[str, Any]:
    """从解析后的 metadata.json 构建清单字典。当某个来源缺少有效 sha256 时抛出
    ValueError，因为无法追溯至原始字节的清单，还不如没有清单。"""
    if not isinstance(metadata, dict):
        raise ValueError("metadata.json must contain a JSON object")
    raw_sources = metadata.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ValueError("metadata.json has no sources[] fingerprints")

    sources: list[dict[str, Any]] = []
    for index, src in enumerate(raw_sources):
        if not isinstance(src, dict):
            raise ValueError(f"sources[{index}] is not an object")
        sha256 = src.get("sha256")
        if not isinstance(sha256, str) or not _SHA256_RE.fullmatch(sha256):
            raise ValueError(f"sources[{index}] has no valid sha256 fingerprint")
        sources.append(
            {
                "filename": _text_or_none(src.get("filename")),
                "sha256": sha256,
                "format": _text_or_none(src.get("format")),
                "extraction_method": _text_or_none(src.get("extraction_method")),
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "generator": {"name": GENERATOR_NAME, "version": version},
        "generated_on": generated_on,
        "extraction_mode": _text_or_none(metadata.get("extraction_mode")),
        "total_sources": len(sources),
        "sources": sources,
    }


def write_provenance(
    metadata_path: Path,
    skill_dir: Path,
    *,
    version: str | None = None,
    generated_on: str | None = None,
) -> Path:
    """以原子方式写入 skill_dir/provenance.json。

    内容先写入同目录下的临时文件，再用 os.replace 移动到目标位置，
    这样预先放置在目标处的符号链接会被替换，而不会被跟随到 skill 外部的文件。"""
    if not skill_dir.is_dir():
        raise ValueError(f"{skill_dir} is not a directory")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    payload = build_provenance(
        metadata,
        version=version if version is not None else generator_version(),
        generated_on=(
            generated_on
            if generated_on is not None
            else datetime.now(timezone.utc).date().isoformat()
        ),
    )
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

    target = skill_dir / PROVENANCE_FILENAME
    fd, tmp_name = tempfile.mkstemp(dir=skill_dir, prefix=".provenance-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        # mkstemp 创建的文件权限为 0600，os.replace 会保留该权限：
        # 清单文件不会被设为全局可读。
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return target


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("metadata", help="Path to the extraction workdir metadata.json")
    parser.add_argument("skill_dir", help="Generated skill directory to write provenance.json into")
    args = parser.parse_args(argv)
    try:
        target = write_provenance(Path(args.metadata), Path(args.skill_dir))
    except (OSError, ValueError) as exc:
        print(f"ERROR provenance not written: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
