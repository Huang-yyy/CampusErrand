# -*- coding: utf-8 -*-
"""通用 pptx -> pdf 导出(Python 传 unicode 路径,避开 ps1 中文路径乱码)。"""
import os
import sys

try:
    import win32com.client
except ImportError:
    print("NEED_WIN32COM"); sys.exit(2)

src = os.path.abspath(sys.argv[1])
dst = os.path.abspath(sys.argv[2])

for prog in ("KWPP.Application", "PowerPoint.Application"):
    try:
        app = win32com.client.Dispatch(prog)
        try:
            app.Visible = 1
        except Exception:
            pass
        break
    except Exception:
        app = None
if app is None:
    print("NO_COM"); sys.exit(3)

try:
    pres = app.Presentations.Open(src, True, False, False)
    pres.SaveAs(dst, 32)  # 32 = ppSaveAsPDF
    n = pres.Slides.Count
    pres.Close()
    print(f"PDF_OK via {prog} slides={n} bytes={os.path.getsize(dst)}")
finally:
    app.Quit()
