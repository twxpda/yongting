# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 全唐人狂朝
"""把构建目录压成发布 zip；强制 UTF-8 文件名，避免中文乱码。"""
import sys
import zipfile
from pathlib import Path


def main():
    src = Path(sys.argv[1]).resolve()
    dst = Path(sys.argv[2]).resolve()
    if not src.is_dir():
        raise SystemExit("找不到目录：%s" % src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                arc = Path(src.name) / p.relative_to(src)
                z.write(p, arc.as_posix())
    print("已生成：%s（%d 个文件）" % (dst, len(z.namelist())))


if __name__ == "__main__":
    main()
