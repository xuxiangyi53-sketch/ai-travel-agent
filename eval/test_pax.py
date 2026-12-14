"""同行人数解析的单元测试。

被测代码不是副本：直接从 workflows/travel/travel-planner.workflow.yaml 里
「生成 cards_json」节点截出 `_pax`，再拿真实出现过的 companions 写法断言。
运行：python3 eval/test_pax.py（需要 pyyaml）
"""
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DSL = ROOT / "workflows/travel/travel-planner.workflow.yaml"

CASES = [
    ("4人（含2位65岁以上老人）", 4),   # T08：括号里的「2位」不得覆盖总数
    ("2人（素食）", 2),                # T26
    ("大学生4人(不吃辣)", 4),          # T11
    ("亲子(一家三口,孩子5岁)", 3),     # 中文数字 + 孩子年龄干扰
    ("情侣", 2),                       # 无数字，靠词表
    ("独自", 1),
    ("", None),                        # 空值必须识别为「未识别」，不能静默给 2
    ("家人", None),
]

UNKNOWN = [("", None), ("家人", None)]  # 识别不出即视为未识别


def load_pax():
    doc = yaml.safe_load(DSL.read_text(encoding="utf-8"))
    for node in doc["workflow"]["graph"]["nodes"]:
        data = node.get("data", {})
        if data.get("type") == "code" and "cards_json" in data.get("title", ""):
            code = data["code"]
            start = code.index("    _CN =")
            end = code.index("return None, False") + len("return None, False")
            snippet = code[start:end]
            ns = {"re": re}
            exec("def _wrap():\n" + snippet + "\n    return _pax\n", ns)  # 缩进还原成函数体
            return ns["_wrap"]()
    raise SystemExit("没找到「生成 cards_json」节点")


def main():
    pax = load_pax()
    failed = 0
    for text, expect in CASES:
        got, ok = pax(text)
        want_ok = expect is not None
        if got != expect or ok != want_ok:
            print("FAIL %r -> %r ok=%s，期望 %r ok=%s" % (text, got, ok, expect, want_ok))
            failed += 1
        else:
            print("ok   %r -> %r" % (text, got))
    print("\n%d/%d 通过" % (len(CASES) - failed, len(CASES)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())