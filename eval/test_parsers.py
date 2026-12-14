"""入参解析的单元测试：同行人数 `_pax`、预算/天数 `_num`、单值 `_f`。

被测代码不是副本：直接从 workflows/travel/travel-planner.workflow.yaml 里
「生成 cards_json」节点截出 `_CN` 到 `_f` 这一段，再拿真实出现过的写法断言。
运行：python3 eval/test_parsers.py（需要 pyyaml）
"""
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DSL = ROOT / "workflows/travel/travel-planner.workflow.yaml"


def load_parsers():
    data = yaml.safe_load(DSL.read_text(encoding="utf-8"))
    code = None
    for node in data["workflow"]["graph"]["nodes"]:
        if node.get("data", {}).get("title") == "生成 cards_json":
            code = node["data"]["code"]
            break
    if not code:
        raise SystemExit("DSL 里没找到「生成 cards_json」节点")
    start = code.index("    _CN = {")
    end = code.index("    SUS = (")
    block = code[start:end]
    ns = {}
    exec("import re\n" + "\n".join(line[4:] for line in block.splitlines()), ns)
    return ns


PAX_CASES = [
    ("4人（含2位65岁以上老人）", 4),   # T08：括号里的「2位」不得覆盖总数
    ("3人（2大1小，5岁）", 3),         # T09
    ("4人（大学生）", 4),              # T11
    ("3人（含父母）", 3),              # T15
    ("3人（1位轮椅老人）", 3),         # T25
    ("2人（素食）", 2),                # T26
    ("大学生4人(不吃辣)", 4),          # 括号在后
    ("亲子(一家三口,孩子5岁)", 3),     # 中文数字 + 孩子年龄干扰
    ("两个人", 2),                     # 中文数字 + 量词
    ("两位老人", 2),
    ("情侣", 2),                       # 词表
    ("独自", 1),
    ("朋友2人", 2),
]

PAX_UNKNOWN = ["家人", "一家老小", ""]   # 必须返回 None，不能静默补 2

NUM_CASES = [
    ("3000", 3000),
    ("3000 元以内", 3000),
    ("每人 1500 元", 1500),
    ("1500/人", 1500),
    ("2 万", 20000),
    ("1.5万", 15000),
    ("3000-4000", 4000),     # 区间取上限
    ("5,000", 5000),
]

NUM_UNKNOWN = ["两千", "看着办", ""]      # 必须返回 None，由核算段显式声明


def main():
    ns = load_parsers()
    pax, num = ns["_pax"], ns["_num"]
    bad = 0
    for text, want in PAX_CASES:
        got, ok = pax(text)
        flag = "ok " if (got == want and ok) else "FAIL"
        bad += flag == "FAIL"
        print("%s  pax %-26r -> %s" % (flag, text, got))
    for text in PAX_UNKNOWN:
        got, ok = pax(text)
        flag = "ok " if (got is None and not ok) else "FAIL"
        bad += flag == "FAIL"
        print("%s  pax %-26r -> %s（应为未识别）" % (flag, text, got))
    for text, want in NUM_CASES:
        got, note = num(text)
        flag = "ok " if got == want else "FAIL"
        bad += flag == "FAIL"
        print("%s  num %-26r -> %s  %s" % (flag, text, got, note))
    for text in NUM_UNKNOWN:
        got, _ = num(text)
        flag = "ok " if got is None else "FAIL"
        bad += flag == "FAIL"
        print("%s  num %-26r -> %s（应为未识别）" % (flag, text, got))
    total = len(PAX_CASES) + len(PAX_UNKNOWN) + len(NUM_CASES) + len(NUM_UNKNOWN)
    print("\n%d/%d 通过" % (total - bad, total))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())