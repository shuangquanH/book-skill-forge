from __future__ import annotations

import importlib.metadata
import json
import os
import sys
from pathlib import Path
from typing import Any

from book_to_skill.exceptions import ExtractionError

_MIN_NATIVE_CONFIDENCE = 0.90
_INSPECTIONS: dict[str, dict[str, Any]] = {}


def _normalise_pdf_type(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "unknown"
    # 同时处理 Python 绑定字符串（"text_based"）与类似枚举的值
    # （例如 "PdfType.TextBased"），不依赖某个特定库版本。
    text = text.split(".")[-1]
    out = []
    for index, char in enumerate(text):
        if index and char.isupper() and text[index - 1].islower():
            out.append("_")
        out.append(char.lower())
    return "".join(out).replace("-", "_")


def _package_version() -> str | None:
    try:
        return importlib.metadata.version("pdf-inspector")
    except importlib.metadata.PackageNotFoundError:
        return None


def _ocr_reasons(entries: Any) -> list[dict[str, Any]]:
    normalised: list[dict[str, Any]] = []
    for entry in entries or []:
        page = getattr(entry, "page", None)
        reasons = list(getattr(entry, "reasons", None) or [])
        normalised.append({"page": page, "reasons": reasons})
    return normalised


def inspect_pdf(path: str | Path) -> tuple[str | None, dict[str, Any] | None]:
    """当安装了 Firecrawl pdf-inspector 时，用它检查 PDF。

    返回的 Markdown 刻意保守：只有当 pdf-inspector 将文档判定为原生文本、
    没有需走 OCR 的页面或编码问题，且置信度较高时，才认为可用。
    其余情况只返回元数据，使现有的兜底提取链保持权威。
    """
    try:
        import pdf_inspector
    except ImportError:
        return None, None

    try:
        result = pdf_inspector.process_pdf(str(path))
        pdf_type = _normalise_pdf_type(getattr(result, "pdf_type", None))
        confidence = float(getattr(result, "confidence", 0.0) or 0.0)
        pages_needing_ocr = list(getattr(result, "pages_needing_ocr", None) or [])
        has_encoding_issues = bool(getattr(result, "has_encoding_issues", False))
        markdown = getattr(result, "markdown", None)

        native_markdown_trusted = bool(
            isinstance(markdown, str)
            and markdown.strip()
            and pdf_type == "text_based"
            and confidence >= _MIN_NATIVE_CONFIDENCE
            and not pages_needing_ocr
            and not has_encoding_issues
        )

        metadata: dict[str, Any] = {
            "engine": "pdf-inspector",
            "version": _package_version(),
            "pdf_type": pdf_type,
            "confidence": round(confidence, 4),
            "native_markdown_trusted": native_markdown_trusted,
            "pages_needing_ocr": pages_needing_ocr,
            "ocr_reasons_by_page": _ocr_reasons(
                getattr(result, "ocr_reasons_by_page", None)
            ),
            "pages_with_tables": list(
                getattr(result, "pages_with_tables", None) or []
            ),
            "pages_with_columns": list(
                getattr(result, "pages_with_columns", None) or []
            ),
            "has_encoding_issues": has_encoding_issues,
            "is_complex_layout": bool(getattr(result, "is_complex_layout", False)),
            "page_count": int(getattr(result, "page_count", 0) or 0),
        }
    except Exception as exc:
        print(
            f"  [warn] pdf-inspector preflight failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return None, None

    return (markdown if native_markdown_trusted else None), metadata


def _looks_like_pdf(path: Path) -> bool:
    if path.suffix.lower() == ".pdf":
        return True
    try:
        with path.open("rb") as handle:
            return handle.read(4) == b"%PDF"
    except OSError:
        return False


def _result_from_inspector(
    utils_module: Any,
    input_path: Path,
    markdown: str,
    inspection: dict[str, Any],
) -> dict[str, Any] | None:
    text, removed_invisible = utils_module.sanitize_extracted_text(markdown)
    if removed_invisible:
        print(
            f"  [security] removed {removed_invisible} invisible Unicode "
            f"code point(s) from {input_path.name}",
            file=sys.stderr,
        )
    if not text.strip():
        return None

    confidence = inspection.get("confidence", 0.0)
    print(
        f"Mode: text — using pdf-inspector "
        f"(native text, confidence {confidence:.2f})... OK"
    )

    structure = utils_module.detect_structure(text)
    if hasattr(utils_module, "apply_pdf_outline"):
        structure = utils_module.apply_pdf_outline(structure, str(input_path))
    print(
        f"  chapters: {structure['chapters_detected']} "
        f"({structure['chapters_method']})"
    )

    pages = inspection.get("page_count") or utils_module.count_pages(str(input_path))
    tokens = utils_module.estimate_tokens(text)
    images_dropped = None
    if hasattr(utils_module, "count_pdf_images") and hasattr(
        utils_module, "report_dropped_images"
    ):
        images_dropped = utils_module.report_dropped_images(
            input_path.name, utils_module.count_pdf_images(str(input_path))
        )
    try:
        file_size_mb = os.path.getsize(input_path) / (1024 * 1024)
        # 此处延迟导入，而不从（可能是伪造的）utils 命名空间中取值：
        # 现有测试会传入一个最小化的 SimpleNamespace 作为 utils_module，
        # 而哈希只是磁盘文件的纯函数——不应依赖于钩子安装时所用的 utils 对象。
        from book_to_skill.utils import _sha256_file
        file_sha256 = _sha256_file(str(input_path))
    except OSError as exc:
        raise ExtractionError(
            f"Could not read file size for {input_path.name}: {exc}"
        ) from exc

    return {
        "source_file": str(input_path.resolve()),
        "filename": input_path.name,
        "format": "pdf",
        "extraction_method": "pdf-inspector",
        "fallback_reason": None,
        "file_size_mb": round(file_size_mb, 2),
        "sha256": file_sha256,
        "pages": pages,
        "pages_label": "pages",
        "chars": len(text),
        "words": len(text.split()),
        "estimated_tokens": tokens,
        "images_dropped": images_dropped,
        "text": text,
        **structure,
    }


def _fallback_reason(inspection: dict[str, Any]) -> str:
    if inspection.get("pdf_type") != "text_based":
        return f"classified as {inspection.get('pdf_type', 'unknown')}"
    if inspection.get("has_encoding_issues"):
        return "encoding issues detected"
    if inspection.get("pages_needing_ocr"):
        pages = ", ".join(str(p) for p in inspection["pages_needing_ocr"][:8])
        suffix = "..." if len(inspection["pages_needing_ocr"]) > 8 else ""
        return f"OCR recommended for page(s) {pages}{suffix}"
    if float(inspection.get("confidence", 0.0) or 0.0) < _MIN_NATIVE_CONFIDENCE:
        return f"confidence below {_MIN_NATIVE_CONFIDENCE:.2f}"
    return "native Markdown was not trustworthy"


def install_pdf_inspector_hook(utils_module: Any | None = None) -> None:
    """包装 ``extract_single_file``，不改动原有的提取器。

    当 pdf-inspector 判定安全时，文本模式 PDF 可走原生 Markdown 快速路径。
    技术类 PDF 与不确定的文档则继续走现有的
    Docling/pdftotext/pypdf/pdfminer 实现，保持不变。
    """
    if utils_module is None:
        from book_to_skill import utils as utils_module

    original = utils_module.extract_single_file
    if getattr(original, "_book_to_skill_pdf_inspector_hook", False):
        return

    def wrapped(input_path: Path, extraction_mode: str, install_mode: str) -> dict[str, Any]:
        inspection_key = str(input_path.resolve())
        _INSPECTIONS.pop(inspection_key, None)

        if not _looks_like_pdf(input_path):
            return original(input_path, extraction_mode, install_mode)

        markdown, inspection = inspect_pdf(input_path)
        if inspection is not None:
            _INSPECTIONS[inspection_key] = inspection

        if extraction_mode == "text" and markdown and inspection:
            result = _result_from_inspector(utils_module, input_path, markdown, inspection)
            if result is not None:
                return result

        if inspection is not None:
            print(
                f"pdf-inspector: {_fallback_reason(inspection)}; "
                "using the existing extraction chain.",
                file=sys.stderr,
            )
        return original(input_path, extraction_mode, install_mode)

    wrapped._book_to_skill_pdf_inspector_hook = True  # type: ignore[attr-defined]
    wrapped._book_to_skill_original = original  # type: ignore[attr-defined]
    utils_module.extract_single_file = wrapped


def enrich_pdf_inspector_metadata(metadata_path: str | Path | None = None) -> None:
    """将检查/溯源信息写入本次运行已有的 ``metadata.json``。"""
    if not _INSPECTIONS:
        return

    if metadata_path is None:
        from book_to_skill.config import OUTPUT_META

        metadata_path = OUTPUT_META

    path = Path(metadata_path)
    if not path.exists():
        return

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"  [warn] could not enrich PDF metadata: {exc}", file=sys.stderr)
        return

    matched = 0
    for source in payload.get("sources", []):
        source_file = source.get("source_file")
        if not source_file:
            continue
        inspection = _INSPECTIONS.get(str(Path(source_file).resolve()))
        if inspection is None:
            continue
        source["pdf_inspector"] = inspection
        matched += 1

    if matched == 1 and payload.get("total_sources") == 1:
        only_source = payload.get("sources", [{}])[0]
        if "pdf_inspector" in only_source:
            payload["pdf_inspector"] = only_source["pdf_inspector"]

    if not matched:
        return

    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _reset_state_for_tests() -> None:
    _INSPECTIONS.clear()

