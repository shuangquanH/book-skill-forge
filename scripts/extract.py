#!/usr/bin/env python3
"""
从文档文件中提取文本，供 book-skill-forge 处理。
向后兼容的入口包装脚本。
"""

import os
import sys

# 保持已部署 skill 目录的整洁：否则在下方导入包时，
# 会在源码旁写入 __pycache__/*.pyc，把构建产物
# 留在 skill 内。`__name__` 在模块体执行前就已绑定，
# 因此这对直接调用成立，也绝不会改变仅仅是导入本模块的嵌入进程。
# 必须在导入 `book_to_skill` 之前设置。
if __name__ == "__main__":
    sys.dont_write_bytecode = True

# 强制 stdout/stderr 使用 UTF-8，以免提取文本、署名行的分隔符
# 以及依赖检查的符号（✓ / ✗）在默认使用旧代码页的
# Windows 控制台（例如 GBK / cp936）上引发 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        # 非标准或已关闭的标准流（例如测试中被捕获的流）无法重新配置。
        pass

# 确保项目根目录（'book_to_skill' 包所在目录）位于 sys.path 中，
# 这样无论工作目录在哪里，都能可靠地导入这个模块化包。
sys.path.insert(0, str(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from book_to_skill.cli import main

if __name__ == "__main__":
    main()
