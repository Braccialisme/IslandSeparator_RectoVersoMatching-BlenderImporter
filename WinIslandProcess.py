import tkinter as tk
from tkinter import filedialog, scrolledtext
import threading
import subprocess
import sys
import os

# =============================
# CONFIG
# =============================
BASE_ORIGINALS = r"\\horus\JOBS\France\OperaParis_MaquettesDecors\2026-02\01-Data\Images_Originals\Maquettes\Models"
BASE_VARIANTS  = r"\\horus\JOBS\France\OperaParis_MaquettesDecors\2026-02\01-Data\Images_Variants_JPG\Models"
SCRIPT_DIR     = os.path.dirname(os.path.abspath(__file__))

SPLIT_SCRIPT   = os.path.join(SCRIPT_DIR, "maq_split_islands.py")
PAIR_SCRIPT    = os.path.join(SCRIPT_DIR, "Maq-autopair.py")
ALIGN_SCRIPT   = os.path.join(SCRIPT_DIR, "maq_align_rv.py")
PAIR_GUI_SCRIPT = os.path.join(SCRIPT_DIR, "maq_pair_rv.py")

# Fixed sub-folder names used throughout the pipeline
DET_DIRNAME       = "output_det"
ISLANDS_DIRNAME   = "output_islands"
MANIFEST_NAME     = "islands_manifest.json"
AUTOPAIRED_NAME   = "islands_manifest_autopaired.json"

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


# =============================
# PATH RESOLUTION
# =============================
def _strip_trailing_sep(p: str) -> str:
    """Remove trailing separators WITHOUT eating a UNC root (\\\\host\\share)."""
    if not p:
        return p
    # Keep UNC prefix intact; normpath already collapses redundant separators.
    return p.rstrip("\\/") or p


def resolve_paths(orig_raw: str, var_raw: str) -> dict:
    """
    Build one canonical set of paths from whatever the user selected/typed.

    Tolerates the two ways paths usually get doubled or mangled:
      * Originals points at the shoot folder        -> det = shoot/output_det
      * Originals points at the output_det folder   -> shoot = parent, det = it
      * Variants points at the shoot folder         -> islands = shoot/output_islands
      * Variants points at the output_islands folder-> base   = parent

    Everything downstream is derived from these, so output_det/output_det and
    a lost shoot-folder name can no longer happen.
    """
    orig_norm = os.path.normpath(_strip_trailing_sep(orig_raw)) if orig_raw else ""
    var_norm  = os.path.normpath(_strip_trailing_sep(var_raw))  if var_raw  else ""

    # --- Originals -> shoot folder + output_det ---
    if os.path.basename(orig_norm).lower() == DET_DIRNAME:
        shoot_folder = os.path.dirname(orig_norm)
        input_det    = orig_norm
    else:
        shoot_folder = orig_norm
        input_det    = os.path.join(shoot_folder, DET_DIRNAME)

    shoot_name = os.path.basename(shoot_folder)

    # --- Variants -> base shoot folder in the variants tree ---
    if os.path.basename(var_norm).lower() == ISLANDS_DIRNAME:
        var_base = os.path.dirname(var_norm)
    else:
        var_base = var_norm

    output_islands = os.path.join(var_base, ISLANDS_DIRNAME)
    manifest       = os.path.join(output_islands, MANIFEST_NAME)
    autopaired     = os.path.join(output_islands, AUTOPAIRED_NAME)

    return {
        "shoot_name":     shoot_name,
        "shoot_folder":   shoot_folder,
        "input_det":      input_det,
        "var_base":       var_base,
        "output_islands": output_islands,
        "manifest":       manifest,
        "autopaired":     autopaired,
    }


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Island Process — MAQ")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.minsize(800, 720)
        self.geometry("960x820")

        self._orig_path  = tk.StringVar()
        self._var_path   = tk.StringVar()
        self._run_split  = tk.BooleanVar(value=True)
        self._run_pair   = tk.BooleanVar(value=True)
        self._run_align  = tk.BooleanVar(value=True)
        self._threshold  = tk.DoubleVar(value=0.06)
        self._report_only = tk.BooleanVar(value=False)
        self._manual_pair = tk.BooleanVar(value=False)
        self._running    = False

        self._build_ui()
        self._log("Island Process ready", "dim")
        self._log(f"Scripts  {SCRIPT_DIR}", "dim")

    # ================================================================= UI ==
    def _build_ui(self):
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=16)

        # ── Header
        hdr = tk.Frame(outer, bg=BG)
        hdr.pack(fill="x", pady=(0, 16))
        tk.Label(hdr, text="ISLAND PROCESS", font=F_TITLE,
                 bg=BG, fg=TEXT).pack(side="left")
        tk.Label(hdr, text="  Split · Auto-pair · Align",
                 font=F_SMALL, bg=BG, fg=DIM).pack(side="left", pady=(3, 0))

        # ── Card: paths
        c1 = card(outer, pady=14, padx=16)
        c1.pack(fill="x", pady=(0, 10))
        pill(c1, "SHOOT FOLDERS").pack(anchor="w", pady=(0, 10))

        # Originals row
        tk.Label(c1, text="ORIGINALS", font=F_LABEL,
                 bg=CARD, fg=DIM).pack(anchor="w")
        row1 = tk.Frame(c1, bg=CARD)
        row1.pack(fill="x", pady=(4, 8))
        tk.Entry(row1, textvariable=self._orig_path,
                 font=F_MONO, bg=CARD2, fg=TEXT,
                 insertbackground=ACCENT, relief="flat",
                 highlightthickness=1, highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(
            side="left", fill="x", expand=True, ipady=7, ipadx=10)
        self._mkbtn(row1, "Browse", self._browse_orig, small=True).pack(
            side="left", padx=(8, 0))

        # Variants row
        tk.Label(c1, text="VARIANTS  (output destination)", font=F_LABEL,
                 bg=CARD, fg=DIM).pack(anchor="w")
        row2 = tk.Frame(c1, bg=CARD)
        row2.pack(fill="x", pady=(4, 0))
        tk.Entry(row2, textvariable=self._var_path,
                 font=F_MONO, bg=CARD2, fg=TEXT,
                 insertbackground=ACCENT, relief="flat",
                 highlightthickness=1, highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(
            side="left", fill="x", expand=True, ipady=7, ipadx=10)
        self._mkbtn(row2, "Browse", self._browse_var, small=True).pack(
            side="left", padx=(8, 0))

        tk.Label(c1,
                 text="Tip: point both at the MAQ*** shoot folder in their respective tree "
                      "(output_det / output_islands are added automatically)",
                 font=F_SMALL, bg=CARD, fg=DIM).pack(anchor="w", pady=(6, 0))

        # ── Card: pipeline steps
        c2 = card(outer, pady=14, padx=16)
        c2.pack(fill="x", pady=(0, 10))
        pill(c2, "PIPELINE").pack(anchor="w", pady=(0, 12))

        steps = tk.Frame(c2, bg=CARD)
        steps.pack(fill="x")
        self._toggle(steps, "01  Split Islands", self._run_split).pack(
            side="left", padx=(0, 24))
        self._toggle(steps, "02  Auto-pair", self._run_pair).pack(
            side="left", padx=(0, 24))
        self._toggle(steps, "03  Align", self._run_align).pack(
            side="left")

        # ── Card: autopair options
        c3 = card(outer, pady=14, padx=16)
        c3.pack(fill="x", pady=(0, 10))
        pill(c3, "AUTO-PAIR OPTIONS").pack(anchor="w", pady=(0, 12))

        opt_row = tk.Frame(c3, bg=CARD)
        opt_row.pack(fill="x")

        tk.Label(opt_row, text="THRESHOLD", font=F_LABEL,
                 bg=CARD, fg=DIM, width=10, anchor="w").pack(side="left")

        self._thr_lbl = tk.Label(opt_row,
                                  text=f"{self._threshold.get():.3f}",
                                  font=F_MONO, bg=CARD, fg=ACCENT, width=5)
        self._thr_lbl.pack(side="left", padx=(0, 10))

        tk.Scale(
            opt_row, variable=self._threshold,
            from_=0.01, to=0.20, resolution=0.005,
            orient="horizontal", length=200,
            bg=CARD, fg=TEXT, troughcolor=CARD2,
            highlightthickness=0, bd=0,
            activebackground=ACCENT, sliderrelief="flat",
            showvalue=False,
            command=lambda v: self._thr_lbl.config(text=f"{float(v):.3f}")
        ).pack(side="left")

        tk.Label(opt_row, text="lower = stricter",
                 font=F_SMALL, bg=CARD, fg=DIM).pack(side="left", padx=(12, 0))

        self._toggle(c3, "Report only  (propose pairs, write nothing)",
                     self._report_only).pack(anchor="w", pady=(10, 0))

        self._toggle(c3, "Manual pairing  (pause to fix leftovers before Align)",
                     self._manual_pair).pack(anchor="w", pady=(6, 0))

        # ── Run row
        run_row = tk.Frame(outer, bg=BG)
        run_row.pack(fill="x", pady=(4, 10))

        self._btn_run = self._mkbtn(run_row, "Run Pipeline", self._run, accent=True)
        self._btn_run.pack(side="left")

        self._mkbtn(run_row, "Clear", self._clear_log, small=True).pack(
            side="left", padx=(10, 0))

        self._status_lbl = tk.Label(run_row, text="", font=F_SMALL,
                                    bg=BG, fg=DIM)
        self._status_lbl.pack(side="left", padx=14)

        # ── Card: log
        c4 = card(outer, pady=14, padx=16)
        c4.pack(fill="both", expand=True)
        pill(c4, "OUTPUT").pack(anchor="w", pady=(0, 10))

        self._log_box = scrolledtext.ScrolledText(
            c4, font=F_MONO, bg=CARD2, fg=TEXT,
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

    # ── Widget helpers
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
    def _browse_orig(self):
        path = filedialog.askdirectory(initialdir=BASE_ORIGINALS,
                                       title="Select MAQ shoot folder (Originals)")
        if not path:
            return
        # Resolve to the shoot folder (handles picking output_det by mistake)
        p = resolve_paths(path, "")
        self._orig_path.set(p["shoot_folder"])
        # Auto-fill variants with the SAME shoot-folder name in the variants tree
        var = os.path.normpath(os.path.join(BASE_VARIANTS, p["shoot_name"]))
        self._var_path.set(var)

    def _browse_var(self):
        path = filedialog.askdirectory(initialdir=BASE_VARIANTS,
                                       title="Select MAQ shoot folder (Variants)")
        if not path:
            return
        p = resolve_paths("", path)
        self._var_path.set(p["var_base"])

    def _clear_log(self):
        self._log_box.config(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.config(state="disabled")

    def _run(self):
        if self._running:
            return
        orig = self._orig_path.get().strip()
        var  = self._var_path.get().strip()

        if not orig:
            self._log("No Originals folder selected.", "error"); return
        if not var:
            self._log("No Variants folder selected.", "error"); return

        paths = resolve_paths(orig, var)

        if not os.path.exists(paths["shoot_folder"]):
            self._log(f"Originals path does not exist: {paths['shoot_folder']}", "error"); return
        if not any([self._run_split.get(), self._run_pair.get(), self._run_align.get()]):
            self._log("Select at least one pipeline step.", "error"); return

        # Reflect the resolved paths back into the fields so the user sees exactly
        # what will be used (no doubling, correct shoot name).
        self._orig_path.set(paths["shoot_folder"])
        self._var_path.set(paths["var_base"])

        self._running = True
        self._btn_run.config(state="disabled", text="Running...")
        self._set_status("")
        threading.Thread(target=self._pipeline, args=(paths,), daemon=True).start()

    def _pipeline(self, paths):
        shoot_name     = paths["shoot_name"]
        input_det      = paths["input_det"]
        output_islands = paths["output_islands"]
        manifest_path  = paths["manifest"]
        autopaired     = paths["autopaired"]

        total = sum([self._run_split.get(), self._run_pair.get(),
                     self._manual_pair.get(), self._run_align.get()])
        step  = [0]

        def next_step(label):
            step[0] += 1
            self._log(f"\n[ {step[0]} / {total} ]  {label}", "accent")

        sep = "─" * 52
        self._log(sep, "dim")
        self._log(f"Shoot     {shoot_name}", "accent")
        self._log(f"Det in    {input_det}", "dim")
        self._log(f"Islands   {output_islands}", "dim")
        self._log(sep, "dim")

        ok = True

        # ── Step 1: Split Islands
        if self._run_split.get():
            next_step("Split Islands")
            self._log(f"Input  : {input_det}", "dim")
            self._log(f"Output : {output_islands}", "dim")

            if not os.path.exists(input_det):
                self._log(f"output_det folder not found: {input_det}", "error")
                self._log("Run WinMAQProcess first to generate détouré PNGs.", "dim")
                ok = False
            else:
                ok = self._run_script(SPLIT_SCRIPT, [
                    "--input",  input_det,
                    "--output", output_islands,
                ])
                if not ok:
                    self._log("Split Islands failed — stopping.", "error")

        # ── Step 2: Auto-pair
        if ok and self._run_pair.get():
            next_step("Auto-pair")
            if not os.path.exists(manifest_path):
                self._log(f"{MANIFEST_NAME} not found — run Split Islands first.", "error")
                self._log(f"Expected: {manifest_path}", "dim")
                ok = False
            else:
                args = ["--manifest", manifest_path,
                        "--threshold", f"{self._threshold.get():.3f}"]
                if self._report_only.get():
                    args.append("--report-only")
                ok = self._run_script(PAIR_SCRIPT, args)
                if not ok:
                    self._log("Auto-pair failed.", "error")

        # ── Step 2.5: Manual pairing (fix the leftovers) ──────────────────────
        # Opens maq_pair_rv.py on the autopaired manifest and BLOCKS until you
        # close the window. It edits in place and preserves align_transform, so
        # re-running Align afterwards only touches the pairs you just added.
        if ok and self._manual_pair.get():
            next_step("Manual pairing")
            fix_manifest = autopaired if os.path.exists(autopaired) else manifest_path
            if not os.path.exists(fix_manifest):
                self._log("No manifest to pair — run Split / Auto-pair first.", "error")
                self._log(f"Expected: {fix_manifest}", "dim")
                ok = False
            else:
                self._log(f"Opening pairing GUI on {os.path.basename(fix_manifest)}.", "accent")
                self._log("Fix the leftover pairs, press SAVE, then CLOSE the window to continue.", "accent")
                ok = self._run_script(PAIR_GUI_SCRIPT, ["--manifest", fix_manifest])
                if not ok:
                    self._log("Pairing GUI exited with an error.", "error")

        # ── Step 3: Align
        if ok and self._run_align.get():
            next_step("Align")
            # After autopair, prefer the _autopaired.json, else fall back to original
            align_manifest = autopaired if os.path.exists(autopaired) else manifest_path
            self._log(f"Using manifest: {os.path.basename(align_manifest)}", "dim")
            self._log(f"  {align_manifest}", "dim")

            if not os.path.exists(align_manifest):
                self._log(f"No manifest to align: {align_manifest}", "error")
                ok = False
            else:
                ok = self._run_script(ALIGN_SCRIPT, ["--manifest", align_manifest])
                if not ok:
                    self._log("Align failed.", "error")

        if ok:
            self._log(f"\nPipeline complete  {shoot_name}", "success")
            self._set_status(f"Done — {shoot_name}")
        else:
            self._set_status("Failed — check output")

        self._running = False
        self.after(0, lambda: self._btn_run.config(
            state="normal", text="Run Pipeline"))

    def _run_script(self, script, args):
        if not os.path.exists(script):
            self._log(f"Script not found: {script}", "error")
            return False

        env = os.environ.copy()
        env["PYTHONUTF8"]       = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        cmd = [sys.executable, script] + args
        self._log("$ " + os.path.basename(script) + " " + " ".join(
            a if len(a) < 80 else f"...{a[-40:]}" for a in args), "dim")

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
                if any(x in lo for x in ["done", "✓", "saved", "complete",
                                          "aligned", "wrote"]):
                    tag = "success"
                elif any(x in lo for x in ["error", "failed", "not found",
                                            "cannot", "skip"]):
                    tag = "error"
                elif any(x in lo for x in ["check", "unmatched", "warn",
                                            "icp", "score"]):
                    tag = "accent"
                elif line.startswith("  ") or line.startswith("$"):
                    tag = "dim"
                else:
                    tag = "normal"
                self._log(line, tag)

            proc.wait()
            return proc.returncode == 0
        except Exception as e:
            self._log(f"Exception: {e}", "error")
            return False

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