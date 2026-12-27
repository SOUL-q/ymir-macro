"""ymir: ui.editor.timeline."""

from ymir.ui.app.window import App


TL_COLORS = ("#fb923c", "#60a5fa", "#34d399", "#f472b6", "#fbbf24", "#a78bfa")


def draw_timeline(cv, info):
    """The lanes of a 'together' block as bars on a time line (how much they overlap)."""
    cv.delete("all")
    W = max(160, cv.winfo_width())
    lanes = info["lanes"]
    total = max(info["total"], 0.05)
    left, right = 24, W - 10
    k = (right - left) / total
    for i, (start, length, exact) in enumerate(lanes):
        y = 6 + i * 17
        cv.create_text(6, y + 6, text=str(i + 1), fill=App.SUB, font=(App.FONT, 8), anchor="w")
        cv.create_rectangle(left, y, right, y + 12, fill=App.LOGBG, outline="")
        end = start + length
        if info["mode"] == "main" and i > 0:
            end = min(end, info["total"])
        x0 = left + min(start, total) * k
        x1 = left + min(end, total) * k
        col = TL_COLORS[i % len(TL_COLORS)]
        cv.create_rectangle(x0, y, max(x0 + 3, x1), y + 12, fill=col, outline="")
        if not exact:
            cv.create_text(min(right - 4, x1 + 8), y + 6, text="?", fill=App.SUB,
                           font=(App.FONT, 8, "bold"))
    y = 6 + len(lanes) * 17
    cv.create_text(left, y + 4, text="0 s", fill=App.SUB, font=(App.FONT, 7), anchor="w")
    cv.create_text(right, y + 4, text=f"{info['total']:.1f} s", fill=App.SUB, font=(App.FONT, 7),
                   anchor="e")
    cv.configure(height=y + 14)
