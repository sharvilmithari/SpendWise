"""Accessible inline charts. Values remain readable without JavaScript."""
from html import escape

from currency import fmt


def breakdown(totals, palette):
    total = totals.sum()
    rows = []
    for index, (category, amount) in enumerate(totals.items()):
        share = 100 * amount / total if total else 0
        color = palette[index % len(palette)]
        rows.append(f'<button type="button" data-share="{share}" style="--slice:{color}"><i></i>'
                    f'<span>{escape(str(category))}</span><small>{share:.1f}%</small>'
                    f'<b>{fmt(amount)}</b></button>')
    return (f'<div class="breakdown"><div class="wheel">'
            f'<div>Total spent<strong>{fmt(total)}</strong></div></div>'
            f'<div class="legend">{"".join(rows)}</div></div>')


def spending_trend(monthly):
    peak = max(1, monthly.max())
    columns = []
    for i, (month, amount) in enumerate(monthly.items()):
        height = 100 * amount / peak
        columns.append(f'<button type="button" style="--height:{height:.3f}%;--delay:{min(i, 10)*55}ms">'
                       f'<b>{fmt(amount)}</b><i></i><span>{month.strftime("%b %y")}</span></button>')
    return (f'<div class="spending-plot"><div style="width:{120 * len(columns)}px">'
            f'{"".join(columns)}</div></div>')
