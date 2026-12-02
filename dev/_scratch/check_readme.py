# -*- coding: utf-8 -*-
"""检查 README 是否还残留旧片段 / 版本号是否全部就位。"""
p = r"E:/【01】自研软件/【26-19】本地影视中心/README.md"
s = open(p, encoding="utf-8").read()
print("残留 DLDSS 片段:", "就以为搜完了" in s)
print("v2.1.1 出现次数:", s.count("v2.1.1"))
print("v2.1.2 出现次数:", s.count("v2.1.2"))
print("2611300141:", s.count("2611300141"))
print("2611300142:", s.count("2611300142"))
print("898:", s.count("898"), " 899:", s.count("899"), " 930:", s.count("930"))
i = s.find("浏览位置会记住")
print("-----")
print(s[i - 60:i + 620])
