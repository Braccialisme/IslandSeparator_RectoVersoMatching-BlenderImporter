"""
maq_pair_rv.py  v3
==================
Visual R/V pairing tool for MAQ islands — restyled to match the MAQ Process GUI.

Workflow:
  1. Click a thumbnail  → gold border (first selection)
  2. Click another      → blue border (second selection)
  3. Press SPACE / PAIR → they snap together, get a green ✓ tick
  4. Paired islands stay visible but dimmed — you keep spatial context
  5. SAVE when done

Keys:
  SPACE  → pair selected two      R → mark active recto      V → mark active verso
  ESC    → clear selection        S → save

Needs maq_theme.py in the same folder.
"""

import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
from PIL import Image, ImageTk, ImageDraw
import json
import argparse

import maq_theme as T

# ── CONFIG ────────────────────────────────────────────────────────────────────
DEFAULT_MANIFEST = r"C:\Users\iconem\Desktop\MAQ_ImportTest\islands_manifest.json"
THUMB  = 180
COLS   = 5
PAD    = 8
GAP    = 6

# Theme-derived colors
BG       = T.BG
BG_CELL  = T.FIELD_BG
C_NONE   = T.BORDER
C_SEL1   = "#c8a96e"   # gold  — first pick
C_SEL2   = "#5a9fd4"   # blue  — second pick
C_RECTO  = "#5a7fd0"
C_VERSO  = "#4fb07e"
C_PAIRED = "#33333d"
C_TICK   = T.OK
TEXT     = T.TEXT
DIM      = T.DIM
FONT     = T.FONT_SM
FONT_B   = T.FONT_B
# ─────────────────────────────────────────────────────────────────────────────


class Card:
    def __init__(self, entry: dict, folder: Path):
        self.entry  = entry
        self.folder = folder
        self.thumb_base = None
        self.thumb_dim  = None
        self.thumb_tick = None
        self._load()

    def _load(self):
        path = self.folder / self.entry["filename"]
        try:
            img = Image.open(path).convert("RGBA")
            img.thumbnail((THUMB, THUMB), Image.LANCZOS)
            bg = Image.new("RGBA", (THUMB, THUMB), (24, 24, 30, 255))
            off = ((THUMB - img.width)//2, (THUMB - img.height)//2)
            bg.paste(img, off, img)
            base = bg.convert("RGB")
            self.thumb_base = ImageTk.PhotoImage(base)

            dim = base.point(lambda p: int(p * 0.35))
            tick = dim.copy()
            d = ImageDraw.Draw(tick)
            cx, cy, r = THUMB//2, THUMB//2, THUMB//4
            d.ellipse([cx-r, cy-r, cx+r, cy+r], fill=(40, 180, 80, 200))
            d.text((cx-8, cy-10), "✓", fill=(255, 255, 255))
            self.thumb_dim  = ImageTk.PhotoImage(dim)
            self.thumb_tick = ImageTk.PhotoImage(tick)
        except Exception:
            blank = Image.new("RGB", (THUMB, THUMB), (60, 30, 30))
            self.thumb_base = self.thumb_dim = self.thumb_tick = ImageTk.PhotoImage(blank)

    @property
    def paired(self):
        return bool(self.entry.get("paired_with"))

    @property
    def side(self):
        return self.entry.get("side") or ""


class PairingApp(tk.Tk):
    def __init__(self, manifest_path: str):
        super().__init__()
        self.title("MAQ Pair R/V — Opéra Paris")
        self.configure(bg=BG)
        self.geometry("1180x840")

        self.mpath  = Path(manifest_path)
        self.folder = self.mpath.parent

        with open(self.mpath, encoding="utf-8") as f:
            self.manifest = json.load(f)

        self.cards = [Card(e, self.folder) for e in self.manifest]
        self.sel = []

        self._borders, self._side_labels, self._img_labels = [], [], []

        self._build()
        self._render_grid()
        self._bind_keys()

    # ── BUILD ─────────────────────────────────────────────────────────────────
    def _build(self):
        top = tk.Frame(self, bg=BG, pady=12, padx=16)
        top.pack(fill="x")

        T.header(top, "MAQ PAIR R/V", "Opéra Paris — Maquettes Décors").pack(side="left")

        self.status = tk.StringVar(value="Click an island to select it")
        tk.Label(top, textvariable=self.status, font=FONT, bg=BG, fg=DIM
                 ).pack(side="left", padx=16)

        T.primary_button(top, "Save  [S]", self._save).pack(side="right", padx=4)
        T.primary_button(top, "Pair  [SPACE]", self._pair).pack(side="right", padx=4)
        T.button(top, "Unpair", self._unpair).pack(side="right", padx=4)
        T.button(top, "Verso [V]", lambda: self._mark("verso")).pack(side="right", padx=4)
        T.button(top, "Recto [R]", lambda: self._mark("recto")).pack(side="right", padx=4)
        T.button(top, "Clear [ESC]", self._clear_sel).pack(side="right", padx=4)

        leg = tk.Frame(self, bg=BG, padx=16)
        leg.pack(fill="x", pady=(0, 6))
        for color, label in [(C_SEL1, "1st pick"), (C_SEL2, "2nd pick"),
                             (C_RECTO, "Recto"), (C_VERSO, "Verso"), (C_PAIRED, "Paired ✓")]:
            tk.Label(leg, text="■ " + label, font=FONT, bg=BG, fg=color).pack(side="left", padx=8)
        self.stats_var = tk.StringVar()
        tk.Label(leg, textvariable=self.stats_var, font=FONT, bg=BG, fg=DIM
                 ).pack(side="right", padx=8)

        tk.Frame(self, bg=C_NONE, height=1).pack(fill="x")

        container = tk.Frame(self, bg=BG)
        container.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(container, bg=BG, highlightthickness=0)
        vsb = tk.Scrollbar(container, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.grid_frame = tk.Frame(self.canvas, bg=BG)
        self._win_id = self.canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")
        self.grid_frame.bind("<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
            lambda e: self.canvas.itemconfig(self._win_id, width=e.width))
        self.canvas.bind("<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-1*(e.delta//120), "units"))
        self.canvas.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
        self.canvas.bind("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))
        self.grid_frame.bind("<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-1*(e.delta//120), "units"))

    def _bind_keys(self):
        self.bind("<space>",  lambda e: self._pair())
        self.bind("<r>", lambda e: self._mark("recto")); self.bind("<R>", lambda e: self._mark("recto"))
        self.bind("<v>", lambda e: self._mark("verso")); self.bind("<V>", lambda e: self._mark("verso"))
        self.bind("<Escape>", lambda e: self._clear_sel())
        self.bind("<s>", lambda e: self._save()); self.bind("<S>", lambda e: self._save())

    # ── GRID ────────────────────────────────────────────────────────────────────
    def _render_grid(self):
        self._borders.clear(); self._side_labels.clear(); self._img_labels.clear()

        for i, card in enumerate(self.cards):
            col, row = i % COLS, i // COLS
            cell = tk.Frame(self.grid_frame, bg=BG, padx=GAP//2, pady=GAP//2)
            cell.grid(row=row, column=col, padx=GAP//2, pady=GAP//2, sticky="n")

            border = tk.Frame(cell, bg=C_NONE, padx=2, pady=2)
            border.pack()
            self._borders.append(border)

            img_lbl = tk.Label(border, image=card.thumb_base, bg=BG_CELL, cursor="hand2")
            img_lbl.pack()
            self._img_labels.append(img_lbl)

            name = card.entry["filename"]
            short = name if len(name) <= 26 else "…" + name[-23:]
            tk.Label(cell, text=short, font=("Consolas", 7),
                     bg=BG, fg=DIM, wraplength=THUMB+PAD).pack()

            side_lbl = tk.Label(cell, text="—", font=FONT_B, bg=BG, fg=DIM)
            side_lbl.pack()
            self._side_labels.append(side_lbl)

            for w in (cell, border, img_lbl):
                w.bind("<Button-1>", lambda e, idx=i: self._on_click(idx))
                w.bind("<MouseWheel>",
                    lambda e: self.canvas.yview_scroll(-1*(e.delta//120), "units"))

        self._refresh_all()

    # ── VISUAL UPDATES ──────────────────────────────────────────────────────────
    def _refresh_card(self, i):
        card, border = self.cards[i], self._borders[i]
        slbl, ilbl = self._side_labels[i], self._img_labels[i]

        if len(self.sel) > 0 and self.sel[0] == i:
            border.config(bg=C_SEL1)
        elif len(self.sel) > 1 and self.sel[1] == i:
            border.config(bg=C_SEL2)
        elif card.paired:
            border.config(bg=C_PAIRED)
        elif card.side == "recto":
            border.config(bg=C_RECTO)
        elif card.side == "verso":
            border.config(bg=C_VERSO)
        else:
            border.config(bg=C_NONE)

        ilbl.config(image=card.thumb_tick if card.paired else card.thumb_base)

        side = card.side
        if card.paired:
            slbl.config(text=f"✓ {side or '?'}", fg=C_TICK)
        elif side == "recto":
            slbl.config(text="RECTO", fg=C_RECTO)
        elif side == "verso":
            slbl.config(text="VERSO", fg=C_VERSO)
        else:
            slbl.config(text="—", fg=DIM)

    def _refresh_all(self):
        for i in range(len(self.cards)):
            self._refresh_card(i)
        paired = sum(1 for c in self.cards if c.paired) // 2
        total = len(self.cards)
        self.stats_var.set(f"{paired} pairs done · {total - paired*2} unpaired")

    # ── INTERACTIONS ──────────────────────────────────────────────────────────
    def _on_click(self, idx):
        prev_sel = list(self.sel)
        if idx in self.sel:
            self.sel.remove(idx)
        else:
            if len(self.sel) >= 2:
                removed = self.sel.pop(0)
                self._refresh_card(removed)
            self.sel.append(idx)
        for i in set(prev_sel) | set(self.sel):
            self._refresh_card(i)

        if len(self.sel) == 0:
            self.status.set("Click an island to select it")
        elif len(self.sel) == 1:
            name = self.cards[self.sel[0]].entry["filename"]
            self.status.set(f"① {name[:40]}  — click a second island")
        else:
            a = self.cards[self.sel[0]].entry["filename"]
            b = self.cards[self.sel[1]].entry["filename"]
            self.status.set(f"① {a[:30]}  ② {b[:30]}  — SPACE to pair")

    def _clear_sel(self):
        prev = list(self.sel)
        self.sel.clear()
        for i in prev:
            self._refresh_card(i)
        self.status.set("Selection cleared")

    def _mark(self, side):
        if not self.sel:
            self.status.set("Select an island first")
            return
        for i in self.sel:
            self.cards[i].entry["side"] = side
            self._refresh_card(i)
        self.status.set(f"Marked {len(self.sel)} island(s) as {side.upper()}")
        self._refresh_all()

    def _pair(self):
        if len(self.sel) != 2:
            self.status.set("Select exactly 2 islands first")
            return
        i, j = self.sel
        ca, cb = self.cards[i], self.cards[j]
        sa, sb = ca.side, cb.side
        if not sa and not sb:
            ca.entry["side"], cb.entry["side"] = "recto", "verso"
        elif not sa:
            ca.entry["side"] = "verso" if sb == "recto" else "recto"
        elif not sb:
            cb.entry["side"] = "verso" if sa == "recto" else "recto"
        ca.entry["paired_with"] = cb.entry["filename"]
        cb.entry["paired_with"] = ca.entry["filename"]
        self.status.set(f"Paired ✓  {ca.entry['filename'][:30]}  ⇄  {cb.entry['filename'][:30]}")
        self.sel.clear()
        self._refresh_card(i); self._refresh_card(j); self._refresh_all()

    def _unpair(self):
        if not self.sel:
            self.status.set("Select island(s) to unpair")
            return
        for i in self.sel:
            card = self.cards[i]
            partner_name = card.entry.get("paired_with")
            if partner_name:
                for j, other in enumerate(self.cards):
                    if other.entry["filename"] == partner_name:
                        other.entry["paired_with"] = None
                        self._refresh_card(j)
            card.entry["paired_with"] = None
            self._refresh_card(i)
        self.status.set(f"Unpaired {len(self.sel)} island(s)")
        self.sel.clear()
        self._refresh_all()

    def _save(self):
        with open(self.mpath, "w", encoding="utf-8") as f:
            json.dump(self.manifest, f, indent=2, ensure_ascii=False)
        self.status.set(f"Saved ✓  {self.mpath.name}")
        messagebox.showinfo("Saved", "Manifest saved.\n\nNow run the alignment (maq_align_gui.py).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    args = parser.parse_args()

    path = args.manifest
    if not Path(path).exists():
        root = tk.Tk(); root.withdraw()
        path = filedialog.askopenfilename(title="Open islands_manifest.json",
                                          filetypes=[("JSON", "*.json")])
        root.destroy()
        if not path:
            exit()

    PairingApp(path).mainloop()
