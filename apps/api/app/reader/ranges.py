import re

from fastapi import HTTPException


def byte_range(value: str | None, size: int) -> tuple[int, int] | None:
    if value is None:
        return None
    invalid = HTTPException(416, "无效文件范围", headers={"Content-Range": f"bytes */{size}"})
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or size <= 0 or not any(match.groups()) or len(value) > 80:
        raise invalid
    first, last = match.groups()
    if not first:
        length = int(last)
        if length <= 0:
            raise invalid
        return max(0, size - length), size - 1
    start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise invalid
    return start, end
