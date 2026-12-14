"""统计通过率与 Cohen's kappa —— 两列「通过/不通过」算一致性。

用法：
  python3 stats.py scores_v10_32.csv            # 只看通过率
  python3 stats.py scores_v10_32.csv manual.csv # 再和人工分表算 kappa
两张表都只要两列：ID, 判定（判定里出现「通过」算通过，「不通过」算不通过）。
"""
import csv
import sys


def load(path):
    """读一张表，返回 {ID: 1/0}。1=通过，0=不通过。

    读之前先校验每行字段数：理由列里带裸逗号会让 DictReader 静默错位
    （曾经发生过，见 RULES-CHANGELOG），错位时宁可报错也不出数。
    """
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise SystemExit(f"{path} 是空表")
    width = len(rows[0])
    for i, r in enumerate(rows[1:], 2):
        if len(r) != width:
            raise SystemExit(f"{path} 第 {i} 行有 {len(r)} 列，表头是 {width} 列——CSV 引号错位，先修文件再算")
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            v = (row.get("判定") or "").strip()
            if not v:
                continue
            # 「不通过（硬约束…）」要先判，否则会被「通过」先匹配上
            out[row["ID"].strip()] = 0 if v.startswith("不通过") else 1 if "通过" in v else None
    return {k: v for k, v in out.items() if v is not None}


def kappa(a, b):
    """Cohen's kappa：先算两人各自的口径，再算观测一致率和随机一致率。"""
    ids = sorted(set(a) & set(b))
    n = len(ids)
    if n == 0:
        return 0.0, 0.0, 0
    # pe=1 表示两人都全通过或全不通过，kappa 在数学上无定义（分母为 0），按 0 记并提示
    po = sum(a[i] == b[i] for i in ids) / n            # 观测一致率
    pa1 = sum(a[i] for i in ids) / n                   # A 判通过的比例
    pb1 = sum(b[i] for i in ids) / n                   # B 判通过的比例
    pe = pa1 * pb1 + (1 - pa1) * (1 - pb1)             # 随机也一致的概率
    return (po - pe) / (1 - pe) if pe != 1 else 0.0, po, n


def report(path):
    d = load(path)
    passed = sum(d.values())
    print(f"{path}：{passed}/{len(d)} 通过（{passed / len(d) * 100:.0f}%）")
    print("  不通过：", [k for k, v in sorted(d.items()) if v == 0] or "无")
    return d


if __name__ == "__main__":
    main = report(sys.argv[1])
    if len(sys.argv) > 2:
        other = load(sys.argv[2])
        k, po, n = kappa(main, other)
        print(f"与 {sys.argv[2]} 比：{n} 条重合，一致率 {po * 100:.0f}%，kappa = {k:.2f}")
        print("  分歧：", [i for i in sorted(set(main) & set(other)) if main[i] != other[i]] or "无")