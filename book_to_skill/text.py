from __future__ import annotations
import sys
from pathlib import Path

# 字节序标记，按长度降序排列：UTF-32 LE 的 BOM（"ff fe 00 00"）以
# UTF-16 LE 的 BOM（"ff fe"）开头，因此必须先检查 UTF-32 再检查 UTF-16。
_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)


def read_text_file(path: str) -> str | None:
    try:
        data = Path(path).read_bytes()
    except Exception as e:
        print(f"  [warn] read_text_file failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None

    # 存在 BOM 时按 BOM 解码（utf-16/utf-32 编解码器会剥离 BOM 并
    # 自动选择字节序）。
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            try:
                return data.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                # BOM 是明确的编码声明。此处若尝试 cp1252 或
                # latin-1，会静默地把损坏数据当作乱码接受。
                print(f"  [warn] read_text_file: invalid {encoding} data after BOM", file=sys.stderr)
                return None

    # 无 BOM：回退到此前针对无 BOM 文件的解码链。
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None
