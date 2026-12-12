"""生成 docs/screenshots/badcase-summary.png：通过率前后对比 + 归因分布。"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt

FONT = "/Library/Fonts/Arial Unicode.ttf"
fm.fontManager.addfont(FONT)
NAME = fm.FontProperties(fname=FONT).get_name()
plt.rcParams["font.family"] = NAME
plt.rcParams["axes.unicode_minus"] = False

INK = "#1f2430"
MUTED = "#7a8494"
BEFORE = "#c9ccd4"
AFTER = "#5b7cae"
ACCENT = "#c2703f"

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.6, 4.6), gridspec_kw={"width_ratios": [1, 1.3]})
fig.patch.set_facecolor("white")

# ---------- 左：改前 vs 改后 严格通过率 ----------
bars = ax1.bar(["改前", "改后"], [0, 62.5], width=0.46, color=[BEFORE, AFTER])
ax1.set_ylim(0, 100)
ax1.set_yticks([0, 25, 50, 75, 100])
ax1.set_ylabel("严格通过率（%）", color=MUTED, fontsize=10, labelpad=8)
ax1.set_title("同一套 8 条回归用例：0% → 62.5%", fontsize=12.5, color=INK, pad=16)
ax1.text(0, 4, "0.0%", ha="center", va="bottom", fontsize=14, color=INK)
ax1.text(0, 12.5, "0 / 8", ha="center", va="bottom", fontsize=9.5, color=MUTED)
ax1.text(1, 66, "62.5%", ha="center", va="bottom", fontsize=15, color=INK)
ax1.text(1, 57.5, "5 / 8", ha="center", va="bottom", fontsize=9.5, color="white")
for s in ("top", "right"):
    ax1.spines[s].set_visible(False)
for s in ("left", "bottom"):
    ax1.spines[s].set_color("#e3e6ec")
ax1.tick_params(colors=MUTED, labelsize=10.5, length=0)
ax1.grid(axis="y", color="#eef0f4", linewidth=1)
ax1.set_axisbelow(True)


# ---------- 右：归因分布 ----------
labels = ["工作流编排\n与数据裁剪", "服务端与\n可观测性", "架构迁移\n（去本地 CLI）", "配置与密钥", "Prompt 与\n模型参数"]
counts = [3, 2, 1, 1, 1]
colors = [AFTER, "#7f9ac4", ACCENT, "#a9b0bd", "#d9dce3"]
y = range(len(labels))
ax2.barh(list(y), counts, height=0.52, color=colors)
ax2.set_yticks(list(y))
ax2.set_yticklabels(labels, fontsize=9.6, color=INK)
ax2.invert_yaxis()
ax2.set_xlim(0, 3.8)
ax2.set_xticks([0, 1, 2, 3])
ax2.set_xlabel("用例数", color=MUTED, fontsize=10, labelpad=6)
ax2.set_title("归因分布：8 条问题都落在哪个环节", fontsize=12.5, color=INK, pad=16)
for i, c in enumerate(counts):
    ax2.text(c + 0.09, i, str(c), va="center", fontsize=11, color=INK)
for s in ("top", "right", "left"):
    ax2.spines[s].set_visible(False)
ax2.spines["bottom"].set_color("#e3e6ec")
ax2.tick_params(colors=MUTED, labelsize=9, length=0)
ax2.grid(axis="x", color="#eef0f4", linewidth=1)
ax2.set_axisbelow(True)

plt.tight_layout()
out = Path(__file__).resolve().parent / "screenshots" / "badcase-summary.png"
out.parent.mkdir(parents=True, exist_ok=True)
plt.savefig(out, dpi=200, facecolor="white")
print(out)