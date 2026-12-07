from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from book_to_skill.config import OUTPUT_DIR
from book_to_skill.exceptions import ExtractionError


def extract_with_ebook_convert(input_path: str) -> str | None:
    if not shutil.which("ebook-convert"):
        return None

    # 每次调用都在 OUTPUT_DIR 下转换到各自的临时目录。工作目录由一批中的每个源
    # 共享——当显式设置 BOOK_SKILL_WORKDIR 时也由多次独立运行共享——因此任何可
    # 通过可预测名称访问的输出都可能被先前运行遗留的文件满足：一次报告成功却
    # 未写入任何内容的转换，会返回那个较早文件的文本，并以当前源的名称记录。
    # 仅用基于 pid 的计数器是不够的，因为 pid 在两个解释器之间复用后会退回同一
    # 名称；新建的 TemporaryDirectory 在本调用之外无法寻址。退出时清理也避免了
    # 每个源一份完整中间文本在工作目录中堆积。
    #
    # 无法创建目录时应抛出异常而非吞掉：此处返回 None 将与"转换成功但未写入
    # 内容"无法区分，而这正是本函数要拒绝的静默失败形态。
    try:
        tmp_ctx = tempfile.TemporaryDirectory(dir=OUTPUT_DIR, prefix="ebook-convert-")
    except OSError as e:
        raise ExtractionError(
            f"cannot create a conversion directory under {OUTPUT_DIR}: {e}"
        ) from e

    with tmp_ctx as tmp_name:
        output_path = Path(tmp_name) / "ebook-convert-output.txt"
        try:
            input_path = os.path.abspath(input_path)
            result = subprocess.run(
                ["ebook-convert", input_path, str(output_path)],
                capture_output=True, text=True, timeout=300
            )
            # 在 with 块退出前读取：清理操作会删除该目录。
            if result.returncode == 0 and output_path.exists():
                text = output_path.read_text(encoding="utf-8", errors="replace")
                if text.strip():
                    return text
        except Exception as e:
            print(f"  [warn] extract_with_ebook_convert failed: {type(e).__name__}: {e}", file=sys.stderr)
    return None
