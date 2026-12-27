"""ymir: ui.settings.credits_tab."""
import tkinter as tk
import webbrowser

from ymir.docs import credits_text
from ymir.ui.scaling import S


class CreditsTab:
    """Part of SettingsWindow."""

    # ----- themes tab -----
    def build_credits(self, page):
        """One card per "## " part of credit.md; lines that are web links can be clicked."""
        from ymir.ui.app import window
        c = None
        for line in credits_text().splitlines():
            line = line.strip().replace("**", "")
            if line.startswith("## "):
                c = self.card(page, line[3:].upper())
            elif not line or line.startswith("# "):
                continue
            else:
                if c is None:
                    c = self.card(page, "CREDITS")
                if line.startswith(("https://", "http://")):
                    self.credit_link(c, line)
                elif line.startswith("- "):
                    row = tk.Frame(c, bg=window.App.CARD)
                    row.pack(fill="x", pady=(S(4), 0))
                    tk.Label(row, text="\u2022", font=(window.App.FONT, 9), fg=window.App.SUB,
                             bg=window.App.CARD).pack(side="left", anchor="n")
                    tk.Label(row, text=line[2:], font=(window.App.FONT, 9), fg=window.App.TEXT, bg=window.App.CARD,
                             anchor="w", justify="left", wraplength=self.wrap_w - S(18)
                             ).pack(side="left", fill="x", padx=(S(6), 0))
                else:
                    self.hint(c, line)

    def credit_link(self, parent, url):
        """A blue link (without the https://) that is underlined while the mouse is on it."""
        # lighter blue on dark cards, darker blue on light themes, so it stays readable
        from ymir.ui.app import window
        dark = sum(self.winfo_rgb(window.App.CARD)) < 3 * 0x8000
        blue, hover = ("#4ea1ff", "#86c1ff") if dark else ("#0b5ed7", "#0a46a0")
        plain, under = (window.App.FONT, 9), (window.App.FONT, 9, "underline")
        text = url.split("://", 1)[1]
        if text.startswith("www."):
            text = text[4:]
        link = tk.Label(parent, text=text, font=plain, fg=blue, bg=window.App.CARD, cursor="hand2",
                        anchor="w", justify="left", wraplength=self.wrap_w)
        link.pack(anchor="w", pady=(S(6), 0))
        link.bind("<Enter>", lambda _e: link.configure(font=under, fg=hover))
        link.bind("<Leave>", lambda _e: link.configure(font=plain, fg=blue))
        link.bind("<Button-1>", lambda _e: webbrowser.open(url))
