# -*- coding: utf-8 -*-
"""打开一个 pptx 并保留窗口(优先 WPS,避开中文路径编码问题)。"""
import os
import sys
import win32com.client

src = os.path.abspath(sys.argv[1])
for prog in ("KWPP.Application", "PowerPoint.Application"):
    try:
        app = win32com.client.Dispatch(prog)
        try:
            app.Visible = 1
        except Exception:
            pass
        pres = app.Presentations.Open(src, False, False, True)
        print(f"OPENED via {prog}: slides={pres.Slides.Count}")
        break
    except Exception as e:
        print(f"{prog} failed: {e}")
