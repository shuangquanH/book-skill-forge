class ExtractionError(Exception):
    """单个文件无法提取时抛出（批量模式下为非致命错误）。"""
