import sys

# 保持已部署 skill 目录的整洁：否则在下方导入包时，
# 会在源码旁写入 __pycache__/*.pyc，把构建产物
# 留在 skill 内。`__name__` 在模块体执行前就已绑定，
# 因此这对直接调用成立，也绝不会改变仅仅是导入本模块的嵌入进程。
# 必须在导入 `book_to_skill` 之前设置。
if __name__ == "__main__":
    sys.dont_write_bytecode = True
from book_to_skill.utils import main as utils_main
from book_to_skill.pdf_inspector_integration import (
    enrich_pdf_inspector_metadata,
    install_pdf_inspector_hook,
)


def main():
    # 强制 stdout/stderr 使用 UTF-8，避免 Windows 控制台出现 UnicodeEncodeError
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            # 若流不支持 reconfigure（例如测试时的 mock 流），则忽略
            pass

    # pdf-inspector 是可选的加速/信任层。当它不可用时，
    # 该钩子为空操作，原有提取链的行为保持不变。
    install_pdf_inspector_hook()
    utils_main()
    enrich_pdf_inspector_metadata()


# 暴露 main 供打包后的控制台脚本入口点使用
if __name__ == "__main__":
    main()
