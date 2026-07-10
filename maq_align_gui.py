"""
maq_align_gui.py — GUI front-end for maq_align_rv.py
====================================================
Pick a manifest, set the options, run the two-stage recto/verso alignment,
and watch the log. Built for students — no terminal required.

Keep this file next to maq_align_rv.py and maq_theme.py, then:
    python maq_align_gui.py
"""
import tkinter as tk
from tkinter import filedialog
from pathlib import Path
from contextlib import redirect_stdout
import threading, queue, io, sys, os, json, subprocess

import maq_theme as T
import maq_align_rv as align

DEFAULT_MANIFEST = align.DEFAULT_MANIFEST


class _Stream(io.TextIOBase):
    """stdout proxy that pushes printed text onto a queue for the GUI thread."""
    def __init__(self, q):
        self.q = q
    def write(self, s):
        if s:
            self.q.put(s)
        return len(s)
    def flush(self):
        pass


class AlignGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MAQ Align — Opéra Paris")
        self.configure(bg=T.BG)
        self.geometry("980x860")
        self.minsize(820, 700)

        self.q = queue.Queue()
        self.worker = None

        self._build()
        self.after(60, self._drain)

    # ── layout ────────────────────────────────────────────────────────────────
    def _build(self):
        root = tk.Frame(self, bg=T.BG, padx=18, pady=16)
        root.pack(fill="both", expand=True)

        T.header(root, "MAQ ALIGN", "Opéra Paris — Maquettes Décors"
                 ).pack(fill="x", pady=(0, 14))

        # Manifest
        o, p = T.panel(root); o.pack(fill="x", pady=(0, 12))
        T.badge(p, "Manifest").pack(anchor="w")
        row = tk.Frame(p, bg=T.PANEL); row.pack(fill="x", pady=(10, 0))
        self.manifest_var = tk.StringVar(
            value=DEFAULT_MANIFEST if Path(DEFAULT_MANIFEST).exists() else "")
        T.entry(row, self.manifest_var).pack(side="left", fill="x",
                                             expand=True, ipady=6, padx=(0, 8))
        T.button(row, "Browse", self._browse).pack(side="right")

        # Options
        o, p = T.panel(root); o.pack(fill="x", pady=(0, 12))
        T.badge(p, "Alignment Options").pack(anchor="w")
        opt = tk.Frame(p, bg=T.PANEL); opt.pack(fill="x", pady=(12, 0))

        self.search_var  = tk.StringVar(value=str(align.SEARCH_RADIUS))
        self.contour_var = tk.StringVar(value=str(align.N_CONTOUR_PTS))
        self.debug_var   = tk.BooleanVar(value=align.SAVE_DEBUG)
        self.flip_var    = tk.StringVar(value="h")

        self._field(opt, "Search radius (px)", self.search_var, 0,
                    "How far to look for the verso offset. Bigger = slower.")
        self._field(opt, "Contour points", self.contour_var, 1,
                    "Outline points used for matching. 512 is plenty.")
        chk = tk.Checkbutton(
            opt, variable=self.debug_var, onvalue=True, offvalue=False,
            text="Save debug overlays   (blue = recto · green = verso · cyan = overlap)",
            font=T.FONT, bg=T.PANEL, fg=T.TEXT, selectcolor=T.FIELD_BG,
            activebackground=T.PANEL, activeforeground=T.TEXT,
            highlightthickness=0, borderwidth=0, anchor="w")
        chk.grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 0))

        # Verso mirror axis. A real back-of-sheet is a mirror, never a rotation,
        # so only h/v are offered. Axis is a property of the capture rig, so one
        # fixed value for the whole batch is correct; 'auto' picks per-pair.
        tk.Label(opt, text="Flip axis", font=T.FONT_B, bg=T.PANEL, fg=T.TEXT
                 ).grid(row=3, column=0, sticky="w", pady=(10, 0))
        flip_menu = tk.OptionMenu(opt, self.flip_var, "h", "v", "auto")
        flip_menu.config(bg=T.FIELD_BG, fg=T.TEXT, font=T.FONT,
                         activebackground=T.ACCENT, activeforeground="white",
                         highlightthickness=0, borderwidth=0)
        flip_menu["menu"].config(bg=T.FIELD_BG, fg=T.TEXT)
        flip_menu.grid(row=3, column=1, sticky="w", padx=(14, 0), pady=(10, 0))
        tk.Label(opt, text="h = flip left-right, v = up-down (matches the rig).",
                 font=T.FONT_SM, bg=T.PANEL, fg=T.DIM
                 ).grid(row=3, column=2, sticky="w", padx=(14, 0), pady=(10, 0))

        # Actions
        act = tk.Frame(root, bg=T.BG); act.pack(fill="x", pady=(0, 12))
        self.run_btn = T.primary_button(act, "Run Alignment", self._run)
        self.run_btn.pack(side="left")
        T.button(act, "Quality report", self._report).pack(side="left", padx=(8, 0))
        T.button(act, "Open debug folder", self._open_debug).pack(side="left", padx=(8, 0))
        T.button(act, "Clear log", self._clear).pack(side="left", padx=(8, 0))

        # Output
        o, p = T.panel(root); o.pack(fill="both", expand=True)
        T.badge(p, "Output").pack(anchor="w")
        wrap = tk.Frame(p, bg=T.PANEL); wrap.pack(fill="both", expand=True, pady=(10, 0))
        self.out = tk.Text(wrap, bg=T.FIELD_BG, fg=T.TEXT, font=T.FONT_MONO,
                           relief="flat", wrap="word", borderwidth=0, padx=10, pady=8)
        sb = tk.Scrollbar(wrap, command=self.out.yview)
        self.out.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.out.pack(side="left", fill="both", expand=True)
        for tag, col in (("ok", T.OK), ("warn", T.WARN), ("err", T.ERR), ("dim", T.DIM)):
            self.out.tag_config(tag, foreground=col)
        self._log("MAQ Align ready.\n", "dim")

    def _field(self, parent, label, var, row, hint=""):
        tk.Label(parent, text=label, font=T.FONT_B, bg=T.PANEL, fg=T.TEXT
                 ).grid(row=row, column=0, sticky="w", pady=4)
        e = T.entry(parent, var)
        e.config(width=10)
        e.grid(row=row, column=1, sticky="w", padx=(14, 0), ipady=3)
        if hint:
            tk.Label(parent, text=hint, font=T.FONT_SM, bg=T.PANEL, fg=T.DIM
                     ).grid(row=row, column=2, sticky="w", padx=(14, 0))

    # ── helpers ────────────────────────────────────────────────────────────────
    def _browse(self):
        p = filedialog.askopenfilename(title="Open islands_manifest.json",
                                       filetypes=[("JSON", "*.json")])
        if p:
            self.manifest_var.set(p)

    def _log(self, text, tag=None):
        self.out.insert("end", text, (tag,) if tag else ())
        self.out.see("end")

    def _clear(self):
        self.out.delete("1.0", "end")

    def _open_debug(self):
        mp = self.manifest_var.get().strip()
        if not mp:
            return
        dbg = Path(mp).parent / align.DEBUG_SUBDIR
        if not dbg.exists():
            self._log(f"No debug folder yet: {dbg}\n", "warn")
            return
        try:
            if os.name == "nt":
                os.startfile(str(dbg))
            elif sys.platform == "darwin":
                subprocess.run(["open", str(dbg)])
            else:
                subprocess.run(["xdg-open", str(dbg)])
        except Exception as ex:
            self._log(f"Could not open folder: {ex}\n", "err")

    def _report(self):
        mp = self.manifest_var.get().strip()
        if not mp or not Path(mp).exists():
            self._log("Pick a valid manifest first.\n", "warn")
            return
        with open(mp, encoding="utf-8") as f:
            man = json.load(f)
        rows, seen = [], set()
        for e in man:
            if e.get("side") != "recto":
                continue
            t = e.get("align_transform")
            fn = e["filename"]
            if not t or fn in seen:
                continue
            seen.add(fn)
            rows.append((t.get("error_overlap", 1.0), fn, t))
        if not rows:
            self._log("No alignment results yet — run alignment first.\n", "warn")
            return
        rows.sort()
        self._log(f"\nQuality report — {len(rows)} pairs "
                  f"(overlap error, lower = better):\n", "ok")
        for err, fn, t in rows:
            tag = "ok" if err < 0.15 else ("warn" if err < 0.30 else "err")
            self._log(f"  {err:5.3f}  flip={t.get('flip','?'):4s} "
                      f"rot={t.get('rotation_deg',0):+6.2f}°  {fn}\n", tag)
        self._log("\n")

    # ── run ─────────────────────────────────────────────────────────────────────
    def _run(self):
        if self.worker and self.worker.is_alive():
            self._log("Already running…\n", "warn")
            return
        mp = self.manifest_var.get().strip()
        if not mp or not Path(mp).exists():
            self._log("Pick a valid manifest first.\n", "warn")
            return
        try:
            align.SEARCH_RADIUS = int(self.search_var.get())
            align.N_CONTOUR_PTS = int(self.contour_var.get())
            align.SAVE_DEBUG    = bool(self.debug_var.get())
        except ValueError:
            self._log("Search radius and contour points must be numbers.\n", "err")
            return

        self.run_btn.config(state="disabled", text="Running…")
        self._log(f"\n▶ Aligning from {mp}\n", "ok")

        def job():
            stream = _Stream(self.q)
            try:
                with redirect_stdout(stream):
                    align.process_manifest(mp, flip_axis=self.flip_var.get())
                self.q.put(("__done__", True))
            except Exception:
                import traceback
                self.q.put(traceback.format_exc())
                self.q.put(("__done__", False))

        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()

    def _drain(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple) and item and item[0] == "__done__":
                    ok = item[1]
                    self.run_btn.config(state="normal", text="Run Alignment")
                    self._log("✓ Done.\n" if ok else "✗ Failed (see above).\n",
                              "ok" if ok else "err")
                else:
                    self._log(item)
        except queue.Empty:
            pass
        self.after(60, self._drain)


if __name__ == "__main__":
    AlignGUI().mainloop()
