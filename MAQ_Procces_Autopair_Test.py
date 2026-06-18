import tkinter as tk
from tkinter import filedialog, scrolledtext
import threading
import subprocess
import sys
import os

# =============================
# CONFIG
# =============================
BASE_PATH      = r"\\horus\jobs\France\OperaParis_MaquettesDecors\2026-02\01-Data\Images_Variants_JPG\Models"
SCRIPT_DIR     = os.path.dirname(os.path.abspath(__file__))
AUTOPAIR_SCRIPT = os.path.join(SCRIPT_DIR, "maq_autopair.py")

# =============================
# THEME
# =============================
BG       = "#0e0e10"
CARD     = "#17171a"
CARD2    = "#1f1f24"
BORDER   = "#2a2a30"
ACCENT   = "#7b6fff"
ACCENT_H = "#9d94ff"
SUCCESS  = "#5dbf8f"
ERROR    = "#e06060"
WARN     = "#d4a040"
TEXT     = "#eeeaf8"
DIM      = "#55525e"
TAG_BG   = "#25233a"

F_TITLE  = ("Segoe UI", 13, "bold")
F_LABEL  = ("Segoe UI", 8, "bold")
F_BODY   = ("Segoe UI", 10)
F_SMALL  = ("Segoe UI", 9)
F_MONO   = ("Consolas", 9)
F_BTN    = ("Segoe UI", 10, "bold")


def pill(parent, text, fg=None, bg=None):
    fg = fg or ACCENT
    bg = bg or TAG_BG
    lbl = tk.Label(parent, text=text, font=F_LABEL,
                   bg=bg, fg=fg, padx=8, pady=3)
    lbl.config(relief="flat")
    return lbl


def card(parent, **kw):
    return tk.Frame(parent, bg=CARD,
                    highlightthickness=1, highlightbackground=BORDER,
                    **kw)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Auto-Pair — MAQ Islands")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.minsize(760, 620)
        self.geometry("900x720")

        self._manifest_path = tk.StringVar()
        self._threshold     = tk.DoubleVar(value=0.06)
        self._report_only   = tk.BooleanVar(value=False)
        self._inplace       = tk.BooleanVar(value=False)
        self._running       = False

        self._build_ui()
        self._log("Auto-Pair ready", "dim")
        self._log(f"Script  {AUTOPAIR_SCRIPT}", "dim")

    # ================================================================= UI ==
    def _build_ui(self):
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=16)

        # ── Header
        hdr = tk.Frame(outer, bg=BG)
        hdr.pack(fill="x", pady=(0, 16))
        tk.Label(hdr, text="AUTO-PAIR", font=F_TITLE,
                 bg=BG, fg=TEXT).pack(side="left")
        tk.Label(hdr, text="  Recto / Verso island matching",
                 font=F_SMALL, bg=BG, fg=DIM).pack(side="left", pady=(3, 0))

        # ── Card: manifest path
        c1 = card(outer, pady=14, padx=16)
        c1.pack(fill="x", pady=(0, 10))
        pill(c1, "MANIFEST").pack(anchor="w", pady=(0, 10))

        row = tk.Frame(c1, bg=CARD)
        row.pack(fill="x")

        self._path_entry = tk.Entry(
            row, textvariable=self._manifest_path,
            font=F_MONO, bg=CARD2, fg=TEXT,
            insertbackground=ACCENT, relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT
        )
        self._path_entry.pack(side="left", fill="x", expand=True, ipady=7, ipadx=10)

        self._mkbtn(row, "Browse", self._browse, small=True).pack(
            side="left", padx=(8, 0))

        tk.Label(c1, text="Point to islands_manifest.json or _autopaired.json",
                 font=F_SMALL, bg=CARD, fg=DIM).pack(anchor="w", pady=(6, 0))

        # ── Card: options
        c2 = card(outer, pady=14, padx=16)
        c2.pack(fill="x", pady=(0, 10))
        pill(c2, "OPTIONS").pack(anchor="w", pady=(0, 12))

        # Threshold slider
        thr_row = tk.Frame(c2, bg=CARD)
        thr_row.pack(fill="x", pady=(0, 12))

        tk.Label(thr_row, text="THRESHOLD", font=F_LABEL,
                 bg=CARD, fg=DIM, width=10, anchor="w").pack(side="left")

        self._thr_lbl = tk.Label(thr_row, text=f"{self._threshold.get():.3f}",
                                  font=F_MONO, bg=CARD, fg=ACCENT, width=5)
        self._thr_lbl.pack(side="left", padx=(0, 10))

        tk.Scale(
            thr_row, variable=self._threshold,
            from_=0.01, to=0.20, resolution=0.005,
            orient="horizontal", length=220,
            bg=CARD, fg=TEXT, troughcolor=CARD2,
            highlightthickness=0, bd=0,
            activebackground=ACCENT, sliderrelief="flat",
            showvalue=False,
            command=lambda v: self._thr_lbl.config(text=f"{float(v):.3f}")
        ).pack(side="left")

        tk.Label(thr_row, text="lower = stricter matching",
                 font=F_SMALL, bg=CARD, fg=DIM).pack(side="left", padx=(12, 0))

        # Checkboxes
        chk_row = tk.Frame(c2, bg=CARD)
        chk_row.pack(fill="x")

        self._toggle(chk_row, "Report only  (don't write anything)", self._report_only).pack(
            side="left", padx=(0, 24))
        self._toggle(chk_row, "Overwrite in place  (no backup copy)", self._inplace).pack(
            side="left")

        # ── Run row
        run_row = tk.Frame(outer, bg=BG)
        run_row.pack(fill="x", pady=(4, 10))

        self._btn_run = self._mkbtn(run_row, "Run Auto-Pair", self._run, accent=True)
        self._btn_run.pack(side="left")

        self._mkbtn(run_row, "Clear", self._clear_log, small=True).pack(
            side="left", padx=(10, 0))

        self._status_lbl = tk.Label(run_row, text="", font=F_SMALL,
                                    bg=BG, fg=DIM)
        self._status_lbl.pack(side="left", padx=14)

        # ── Card: log
        c3 = card(outer, pady=14, padx=16)
        c3.pack(fill="both", expand=True)
        pill(c3, "OUTPUT").pack(anchor="w", pady=(0, 10))

        self._log_box = scrolledtext.ScrolledText(
            c3, font=F_MONO, bg=CARD2, fg=TEXT,
            insertbackground=ACCENT, relief="flat",
            highlightthickness=0,
            state="disabled", wrap="word", pady=6, padx=8
        )
        self._log_box.pack(fill="both", expand=True)

        self._log_box.tag_config("dim",     foreground=DIM)
        self._log_box.tag_config("accent",  foreground=WARN)
        self._log_box.tag_config("success", foreground=SUCCESS)
        self._log_box.tag_config("error",   foreground=ERROR)
        self._log_box.tag_config("normal",  foreground=TEXT)

    # ── Helpers
    def _mkbtn(self, parent, text, cmd, accent=False, small=False):
        return tk.Button(
            parent, text=text,
            font=F_BTN if accent else F_SMALL,
            bg=ACCENT if accent else CARD2,
            fg=BG if accent else TEXT,
            activebackground=ACCENT_H if accent else BORDER,
            activeforeground=BG if accent else TEXT,
            relief="flat", bd=0, cursor="hand2",
            padx=20 if accent else 14,
            pady=9 if accent else 6,
            command=cmd
        )

    def _toggle(self, parent, label, var):
        return tk.Checkbutton(
            parent, text=label, variable=var,
            font=F_BODY, bg=CARD, fg=TEXT,
            selectcolor=CARD2, activebackground=CARD,
            activeforeground=ACCENT, highlightthickness=0
        )

    # ============================================================= Actions ==
    def _browse(self):
        path = filedialog.askopenfilename(
            initialdir=BASE_PATH,
            title="Select islands_manifest.json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")]
        )
        if path:
            self._manifest_path.set(os.path.normpath(path))

    def _clear_log(self):
        self._log_box.config(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.config(state="disabled")

    def _run(self):
        if self._running:
            return
        manifest = self._manifest_path.get().strip()
        if not manifest:
            self._log("No manifest file selected.", "error"); return
        if not os.path.exists(manifest):
            self._log(f"File not found: {manifest}", "error"); return

        self._running = True
        self._btn_run.config(state="disabled", text="Running...")
        self._set_status("")
        threading.Thread(target=self._execute, args=(manifest,), daemon=True).start()

    def _execute(self, manifest):
        self._log("─" * 52, "dim")
        self._log(f"Manifest  {os.path.basename(manifest)}", "accent")
        self._log(f"Threshold {self._threshold.get():.3f}", "dim")
        self._log("─" * 52, "dim")

        args = ["--manifest", manifest, "--threshold", f"{self._threshold.get():.3f}"]
        if self._report_only.get():
            args.append("--report-only")
        if self._inplace.get():
            args.append("--inplace")

        env = os.environ.copy()
        env["PYTHONUTF8"]       = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        cmd = [sys.executable, AUTOPAIR_SCRIPT] + args
        self._log("$ " + os.path.basename(AUTOPAIR_SCRIPT) + " " +
                  " ".join(args), "dim")

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                env=env, cwd=SCRIPT_DIR
            )
            for raw in proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                lo = line.lower()
                if any(x in lo for x in ["wrote", "done", "✓", "pair"]):
                    tag = "success"
                elif any(x in lo for x in ["error", "failed", "not found", "skip"]):
                    tag = "error"
                elif any(x in lo for x in ["check", "unmatched"]):
                    tag = "accent"
                elif line.startswith("  ") or line.startswith("$"):
                    tag = "dim"
                else:
                    tag = "normal"
                self._log(line, tag)

            proc.wait()
            ok = proc.returncode == 0
        except Exception as e:
            self._log(f"Exception: {e}", "error")
            ok = False

        if ok:
            self._log("\nAuto-pair complete", "success")
            self._set_status("Done")
        else:
            self._set_status("Failed — check output")

        self._running = False
        self.after(0, lambda: self._btn_run.config(
            state="normal", text="Run Auto-Pair"))

    # ================================================================= Log ==
    def _log(self, msg, tag="normal", dim=False):
        if dim:
            tag = "dim"
        def _w():
            self._log_box.config(state="normal")
            self._log_box.insert("end", msg + "\n", tag)
            self._log_box.see("end")
            self._log_box.config(state="disabled")
        self.after(0, _w)

    def _set_status(self, msg):
        self.after(0, lambda: self._status_lbl.config(text=msg))


if __name__ == "__main__":
    app = App()
    app.mainloop()