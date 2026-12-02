# -*- coding: utf-8 -*-
import runpy, sys, traceback

LOG = r"C:/Users/zouzu/AppData/Local/Temp/smoke_run.log"
_f = open(LOG, "w", encoding="utf-8", buffering=1)
sys.stdout = _f
sys.stderr = _f
try:
    runpy.run_path(r"E:/【01】自研软件/【26-19】本地影视中心/dev/smoke_v1430.py",
                   run_name="__main__")
except SystemExit as e:
    print("\n[SystemExit] %r" % (e,))
except Exception:
    print("\n[EXC]\n" + traceback.format_exc())
_f.flush()
_f.close()
