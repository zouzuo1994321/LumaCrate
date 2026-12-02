# -*- coding: utf-8 -*-
"""验证「随机排序」下分页是否稳定 —— 滚动换窗口会换 offset 重查，若不稳定就会整屏跳变。

只读，不写库。
"""
import os
import sys

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("LMC_CONFIG", r"C:/Users/zouzu/AppData/Local/Temp/lmc_probe_cfg/settings.json")

import database as db  # noqa: E402


def ids(sort, off, lim, seed=None):
    rows = db.search_media(sort=sort, asc=False, offset=off, limit=lim)
    return [r["id"] for r in rows]


def main():
    print("总条数", db.count_media({}))
    for sort in ("random", "sort_title", "added"):
        a = ids(sort, 0, 10)
        b = ids(sort, 0, 10)
        c = ids(sort, 0, 30)[:10]
        d = ids(sort, 20, 10)
        e = ids(sort, 0, 30)[20:30]
        print("\n--- sort=%s ---" % sort)
        print("  两次 offset=0 limit=10 相同：%s" % (a == b))
        print("  offset=0,limit=30 前10 == offset=0,limit=10：%s" % (c == a))
        print("  offset=20,limit=10 == 同一批的前10-20：%s" % (d == e))
        if c != a:
            print("    A:", a[:6])
            print("    C:", c[:6])
        if d != e:
            print("    D:", d[:6])
            print("    E:", e[:6])

    print("\n--- random 连续三次同参 ---")
    for i in range(3):
        print("  ", ids("random", 0, 8))

    print("\n--- random 相邻窗口（模拟滚动）---")
    w1 = ids("random", 0, 27)
    w2 = ids("random", 9, 27)      # 向下滚一行（9 列）
    overlap = [x for x in w2[:18]]
    print("  w1[9:27] =", w1[9:27][:6])
    print("  w2[0:18] =", overlap[:6])
    print("  重叠一致：%s" % (w1[9:27] == overlap[:18]))


if __name__ == "__main__":
    main()
