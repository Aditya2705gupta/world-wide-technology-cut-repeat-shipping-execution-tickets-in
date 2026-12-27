"""Draws report/cause_ranking.png (the README's static chart until the Tableau Public link exists) and prints the
numbers the README and report quote. Run: .venv/bin/python report/chart.py"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from helpers import engine, run  # noqa: E402

FIX_SHARE = 0.5   # assumption: a permanent fix removes half of a cause's tickets

e = engine()
r = run("cause_ranking", e)
r = r[r.queue == "All queues"].sort_values("tickets")
top5 = set(r[r.root_cause != "needs_person"].nlargest(5, "tickets").root_cause)
fig, ax = plt.subplots(figsize=(8, 4.2), dpi=160)
ax.barh(r.cause_name, r.tickets, color=["#1f5fae" if c in top5 else "#a4b0bc" for c in r.root_cause])
for y, (n, b) in enumerate(zip(r.tickets, r.breach_rate_pct)):
    ax.text(n + 8, y, f"{n:,}  ({b:.0f}% breached)", va="center", fontsize=8, color="#445564")
ax.set_xlabel("Tickets, 1 Jul to 21 Dec 2026 (synthetic)")
ax.spines[["top", "right"]].set_visible(False)
ax.set_xlim(0, r.tickets.max() * 1.35)
ax.tick_params(labelsize=8)
fig.tight_layout()
fig.savefig(ROOT / "report" / "cause_ranking.png")

w = run("weekly_top5", e)
rep = run("repeat_same_order", e).set_index("root_cause")
h = run("top5_share", e).iloc[0]
top2 = r.nlargest(2, "tickets")
weeks = len(w)
print("top5:", h.top5_share_pct, int(h.top5_tickets), int(h.all_tickets))
print("top2:", list(top2.cause_name), int(top2.tickets.sum()), round(100 * top2.tickets.sum() / h.all_tickets, 1),
      "repeats", int(rep.loc[top2.root_cause, "repeats"].sum()))
per_week = top2.tickets.sum() / h.all_tickets * w.tickets.mean()   # top-2 share of an average full week
print("weeks", weeks, "tickets/week", round(w.tickets.mean(), 1), "top2 per week", round(per_week, 1),
      "fewer per week at FIX_SHARE", round(per_week * FIX_SHARE, 1))
print("top5 repeats", int(rep.loc[list(top5), "repeats"].sum()), "of", int(rep.loc[list(top5), "tickets"].sum()))
print(run("breach_by_priority", e).to_string())
print(run("open_ageing", e).to_string())
print(run("order_flow_funnel", e).to_string())
