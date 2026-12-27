"""ymir: ui.settings.themes_tab."""
import tkinter as tk

from ymir.config import DEFAULT_MINI_POS, MINI_POS_BADGES, MINI_POS_OPTIONS
from ymir.preferences import settings
from ymir.themes import THEMES
from ymir.ui.controls import ModernDropdown, ThemeCard
from ymir.ui.icons import rounded_rect
from ymir.ui.scaling import S, ScaledCanvas
from ymir.ui.theme import theme_in_season


class ThemesTab:
    """Part of SettingsWindow."""

    def build_themes(self, page):
        from ymir.ui.app import window
        from ymir.ui import navigation
        c = self.card(page, "THEME", "Pick a look - the whole app updates instantly.")
        grid = tk.Frame(c, bg=window.App.CARD)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)
        first = ["Mono", "Christmas", "Snow", "Forest", "Terminal", "Violet", "Rose", "Crimson"]
        names = [n for n in first + [n for n in THEMES if n not in first] if theme_in_season(n)]
        cards = []
        for i, name in enumerate(names):
            card = ThemeCard(grid, name, name == settings["theme"], self.on_theme_pick,
                             window.App.CARD)
            card.grid(row=i // 2, column=i % 2, padx=S(4), pady=S(4))
            cards.append(card)

        # five themes + a "More" tile; every newly opened window starts with the short list
        if not hasattr(self, "themes_open"):
            self.themes_open = False
        tile = ScaledCanvas(grid, width=ThemeCard.W, height=ThemeCard.H, bg=window.App.CARD,
                         highlightthickness=0, bd=0, cursor="hand2")

        def draw_tile(hover=False):
            tile.delete("all")
            rounded_rect(tile, 1, 1, ThemeCard.W - 1, ThemeCard.H - 1, min(window.App.R_TILE + 2, 14),
                         fill=window.App.FIELD_HOVER if hover else window.App.FIELD, outline=window.App.FIELD_EDGE)
            tile.create_text(ThemeCard.W // 2, ThemeCard.H // 2 - 10, text="More themes",
                             fill=window.App.TEXT, font=(window.App.FONT, 10, "bold"))
            tile.create_text(ThemeCard.W // 2, ThemeCard.H // 2 + 12, fill=window.App.SUB,
                             text=f"{len(names) - 5} more  \u25be", font=(window.App.FONT, 8))

        fewer = tk.Label(c, text="Show fewer  \u25b4", font=(window.App.FONT, 9, "bold"), fg=window.App.SUB,
                         bg=window.App.CARD, pady=S(6), cursor="hand2")

        def show(opened):
            self.themes_open = opened
            for extra in cards[5:]:
                extra.grid() if opened else extra.grid_remove()
            if opened:
                tile.grid_remove()
                fewer.pack(fill="x", pady=(S(4), 0))
            else:
                tile.grid(row=2, column=1, padx=S(4), pady=S(4))
                fewer.pack_forget()

        draw_tile()
        tile.bind("<Enter>", lambda _e: draw_tile(True))
        tile.bind("<Leave>", lambda _e: draw_tile(False))
        tile.bind("<Button-1>", lambda _e: show(True))
        fewer.bind("<Button-1>", lambda _e: show(False))
        show(self.themes_open)

        holder = tk.Frame(c, bg=window.App.CARD)    # stays under the "Show fewer" link
        holder.pack(side="bottom", fill="x")
        self.build_customize(holder)

        c = self.card(page, "LAYOUT", "What the window does while the macro runs.")
        self.v_compact = tk.BooleanVar(value=bool(settings.get("compact_ui", False)))
        self.check(c, "Compact mode", self.v_compact, self.on_compact_toggle)
        self.hint(c, "On (default): while the macro runs, the window is replaced by a small stats bar "
                     "at the top of the screen. Off: the main window stays open.")
        self.mini_box = tk.Frame(c, bg=window.App.CARD)    # only shown while Compact mode is on
        tk.Label(self.mini_box, text="Mini bar position", font=(window.App.FONT, 10), fg=window.App.TEXT,
                 bg=window.App.CARD, anchor="w").pack(fill="x", pady=(S(10), S(4)))
        items = [(o, o, MINI_POS_BADGES[o], None) for o in MINI_POS_OPTIONS]
        self.mini_pos_dd = ModernDropdown(self.mini_box, items,
                                          settings.get("mini_pos", DEFAULT_MINI_POS),
                                          self.on_mini_pos_pick)
        self.mini_pos_dd.pack(fill="x")
        self.hint(self.mini_box, "Where the small stats bar sits along the top of the screen.")
        if self.v_compact.get():
            self.mini_box.pack(fill="x")
        c = self.card(page, "WINDOWS", "How windows opened from Settings behave.")
        self.v_less_win = tk.BooleanVar(value=navigation.less_windows_on())
        self.check(c, "Less windows", self.v_less_win, self.on_less_windows_toggle)
        self.hint(c, "On (default): a window opened from Settings replaces it, with a Back button "
                     "and a path like settings / macros / pictures. Off: every window opens on "
                     "top of the previous one. Applies to windows opened from now on.")
        c = self.card(page, "ANIMATIONS", "How much the app moves.")
        self.v_anim = tk.BooleanVar(value=bool(settings.get("animations", False)))
        self.check(c, "GUI animations", self.v_anim, self.on_animations_toggle)
        self.hint(c, "On (default): windows glide and fade in and out, tabs slide, and collapsing a window "
                     "is animated. Off: everything appears instantly.")
        self.divider(c)
        self.v_anim_theme = tk.BooleanVar(value=bool(settings.get("animated_theme", True)))
        self.check(c, "Animated theme", self.v_anim_theme, self.on_animated_theme_toggle)
        self.hint(c, "Animated theme: the moving scenery on buttons, cards and the reel panel. "
                     "Off keeps the theme's colours and gradients, but still.")
