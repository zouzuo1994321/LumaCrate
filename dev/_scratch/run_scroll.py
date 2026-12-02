# -*- coding: utf-8 -*-
import runpy, sys, traceback
try:
    runpy.run_path(r"E:/【01】自研软件/【26-19】本地影视中心/dev/stress_scroll_v214.py",
                   run_name="__main__")
except SystemExit as e:
    print("SystemExit %r" % (e,))
except Exception:
    print("[EXC]\n" + traceback.format_exc())
