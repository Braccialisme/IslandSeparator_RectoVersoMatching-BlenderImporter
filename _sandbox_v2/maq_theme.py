"""
maq_theme.py — shared dark/purple theme for the MAQ tkinter tools.
Matches the "MAQ Process — Opéra Paris" GUI.

Keep this file in the same folder as the GUI scripts and `import maq_theme as T`.
"""
import tkinter as tk

# ── Palette ─────────────────────────────────────────────────────────────────
BG        = "#15151b"   # window background
PANEL     = "#1b1b22"   # panel fill
BORDER    = "#2b2b35"   # 1px panel border
BADGE_BG  = "#4b3fa7"   # purple section pill
BADGE_FG  = "#d7cfff"
ACCENT    = "#7c6cf5"   # bright purple primary button
ACCENT_HI = "#8e80ff"
ACCENT_FG = "#101018"
BTN_BG    = "#26262e"
BTN_HI    = "#33333d"
BTN_FG    = "#d6d2dc"
FIELD_BG  = "#101015"
TEXT      = "#d8d4dc"
DIM       = "#73737e"
OK        = "#5adf7a"
WARN      = "#e0b34a"
ERR       = "#e06a6a"

# ── Fonts ───────────────────────────────────────────────────────────────────
FONT       = ("Segoe UI", 10)
FONT_B     = ("Segoe UI Semibold", 10)
FONT_SM    = ("Segoe UI", 9)
FONT_TITLE = ("Segoe UI", 16, "bold")
FONT_SUB   = ("Segoe UI", 10)
FONT_BADGE = ("Segoe UI Semibold", 9)
FONT_MONO  = ("Consolas", 9)


# ── Widget factories ──────────────────────────────────────────────────────────

def header(parent, title, subtitle=""):
    """Title + muted subtitle, like 'MAQ PROCESS  Opéra Paris — …'."""
    bar = tk.Frame(parent, bg=BG)
    tk.Label(bar, text=title, font=FONT_TITLE, bg=BG, fg=TEXT).pack(side="left")
    if subtitle:
        tk.Label(bar, text="   " + subtitle, font=FONT_SUB, bg=BG, fg=DIM
                 ).pack(side="left", pady=(6, 0))
    return bar


def badge(parent, text):
    """Purple uppercase section pill."""
    return tk.Label(parent, text=text.upper(), font=FONT_BADGE,
                    bg=BADGE_BG, fg=BADGE_FG, padx=9, pady=3)


def panel(parent):
    """Bordered panel. Returns (outer, inner); pack/grid the outer, fill the inner."""
    outer = tk.Frame(parent, bg=BORDER)
    inner = tk.Frame(outer, bg=PANEL, padx=16, pady=14)
    inner.pack(fill="both", expand=True, padx=1, pady=1)
    return outer, inner


def _hover(btn, normal, hi):
    btn.bind("<Enter>", lambda e: btn.config(bg=hi))
    btn.bind("<Leave>", lambda e: btn.config(bg=normal))


def primary_button(parent, text, cmd):
    b = tk.Button(parent, text=text, command=cmd, font=FONT_B,
                  bg=ACCENT, fg=ACCENT_FG, relief="flat", borderwidth=0,
                  padx=18, pady=8, cursor="hand2",
                  activebackground=ACCENT_HI, activeforeground=ACCENT_FG)
    _hover(b, ACCENT, ACCENT_HI)
    return b


def button(parent, text, cmd, fg=BTN_FG, bg=BTN_BG):
    b = tk.Button(parent, text=text, command=cmd, font=FONT_B,
                  bg=bg, fg=fg, relief="flat", borderwidth=0,
                  padx=12, pady=7, cursor="hand2",
                  activebackground=BTN_HI, activeforeground=fg)
    _hover(b, bg, BTN_HI)
    return b


def entry(parent, textvariable=None):
    return tk.Entry(parent, textvariable=textvariable, font=FONT,
                    bg=FIELD_BG, fg=TEXT, insertbackground=TEXT,
                    relief="flat", highlightthickness=1,
                    highlightbackground=BORDER, highlightcolor=ACCENT)
