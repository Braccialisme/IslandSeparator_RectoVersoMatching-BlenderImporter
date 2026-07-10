# IslandSeparator · Recto/Verso Matching · Blender Importer

Tooling for the **Opéra de Paris** project: 19th-century scenographic scale
models (*maquettes de décors*). Each cardboard piece was photographed **recto**
(painted face) and **verso** (blank back) separately, cross-polarized and
rectified with ArUco markers. These tools detect the individual pieces, pair
recto with verso, align the two sides like a real sheet of paper, and import the
result into Blender as double-sided, foldable meshes for 3D assembly and
publication (Gallica / national web library).

---

## Pipeline at a glance

```
rectified + cut-out PNGs
   │
   ▼  maq_split_islands.py       detect & crop each floating piece → islands_manifest.json
   │
   ▼  maq_autopair.py            propose recto/verso pairs by shape (optional, non-destructive)
   │
   ▼  maq_pair_rv.py  (GUI)      confirm / fix pairing and sides by hand
   │
   ▼  maq_align_rv.py (+ GUI)    ICP + overlap minimisation → flip/rotation/offset,
   │                             debug overlays, and aligned/<name>_aligned.png
   │
   ▼  maq_extract_contours.py    add each outline (+holes) to the manifest (for contour import)
   │
   ▼  maq_blender_import*.py      one double-sided foldable mesh per pair, in Blender
```

Everything is keyed off a single `islands_manifest.json` that lives next to the
images and is enriched at each step.

---

## Install

Requires Python 3.10+. Dependencies (from `pyproject.toml`): `numpy`,
`opencv-python`, `pillow`, `pygltflib`, `scikit-image`, `scipy`. The GUIs use the
standard-library `tkinter`.

With `uv` (recommended — reads `pyproject.toml` directly):

```bash
uv sync
```

Or with pip:

```bash
pip install numpy opencv-python pillow pygltflib scikit-image scipy
```

Run every tool with **`uv run <script>.py`** so it uses the project environment.
The Blender importers run **inside Blender** (Blender ships its own Python) and
don't need this environment.

---

## Tools

### `maq_split_islands.py`
Detects separate pieces ("islands") in each rectified/cut-out alpha PNG, crops
each one tight, and records size + filename in `islands_manifest.json`.

### `maq_autopair.py` — automatic pairing (proposal)
Proposes recto/verso pairs from outline shape (a torn piece and its back match
almost exactly). Area pre-filter → ICP outline distance over **mirror flips
only** (a verso is a reflection of its recto — rotation matches are different
pieces) with a penalty on size mismatch → global Hungarian assignment, keeping
only mutual matches under a threshold. Pairs whose runner-up scored nearly as
well are flagged **AMBIG** in the report and in the manifest
(`pair_ambiguous: true`) — typical for series of look-alike pieces; confirm
those in the GUI first (`pair_score` sorts them). Within each pair the more
colourful side is guessed as recto. **Non-destructive:** writes a new
`<manifest>_autopaired.json` by default.

```bash
uv run maq_autopair.py --manifest path/to/islands_manifest.json --report-only   # print only
uv run maq_autopair.py --manifest path/to/islands_manifest.json                 # write proposals
```

Tune `--threshold` from the report (lower = stricter). Then confirm in the GUI.

### `maq_pair_rv.py` — pairing GUI
Visual tool to mark each island recto/verso and pair the two sides. Click two
thumbnails, **Space** to pair, **R/V** to set the side, **S** to save.

```bash
uv run maq_pair_rv.py --manifest path/to/islands_manifest.json
```

### `maq_align_rv.py` — alignment engine
Two stages per pair:

1. **ICP** on the outlines finds the rotation for the configured mirror flip
   (`--flip-axis h|v|auto` — see below).
2. **Overlap minimisation** (Nelder-Mead on the XOR of the filled masks) refines
   translation and rotation together.

Outputs per pair into the manifest (`align_transform`), plus:
`align_debug/<recto>_align_debug.png` (blue = recto, green = verso, cyan =
overlap) and `aligned/<verso>_aligned.png` (verso warped into recto space).

```bash
uv run maq_align_rv.py --manifest path/to/islands_manifest.json
uv run maq_align_rv.py --manifest path/to/islands_manifest.json --force            # re-align every pair
uv run maq_align_rv.py --manifest path/to/islands_manifest.json --flip-axis v      # verso flipped top-bottom
```

**Flip axis (`--flip-axis h|v|auto`, default `h`).** A verso is the *back* of the
sheet, so aligning it to the recto is always a **mirror** (`h` = left-right,
`v` = up-down), never a rotation. Which mirror axis is correct is fixed by the
capture rig — the sheet is flipped over one consistent edge for the whole shoot —
so pick `h` or `v` once for the batch and leave it. The old behaviour also tried
rotations (`none`/`180`) and chose per-piece; on near-symmetric torn outlines a
rotation would occasionally win by a hair and bake the verso with the wrong
handedness, **inverting the face** in Blender. That's gone. Use `auto` (tries
`h` and `v` per pair) only if a shoot genuinely mixed both flip directions.

By default it **skips pairs already aligned** (transform present *and* the
aligned PNG still on disk), so a second pass only processes newly-added pairs;
`--force` re-aligns everything. File I/O is unicode/UNC-safe (works on
`\\horus\…` network paths and accented folder names on Windows).

### `maq_align_gui.py` — alignment GUI
Front-end for the engine, for students who'd rather not use the terminal. Pick a
manifest, set search radius / contour points, toggle debug overlays, **Run
Alignment**, watch the log. The **Quality report** button lists every pair sorted
by overlap error (green < 0.15, amber < 0.30, red above).

```bash
uv run maq_align_gui.py
```

### `maq_check_alignment.py`
Tiny standalone check: prints size + centroid of a recto and its aligned verso,
and the pixel delta. Superseded by the GUI's Quality report, but handy for a
one-off spot-check.

### `maq_extract_contours.py`
Adds each recto's simplified outline (+ interior holes) to the manifest so the
contour importer can build a shape-fitted mesh (Blender has no OpenCV, so this is
precomputed here). Run before the contour importer.

```bash
uv run maq_extract_contours.py --manifest path/to/islands_manifest.json
```

### `maq_blender_import.py` — Blender import (rectangular)
Run inside Blender (Text editor → Run, or the **MAQ** N-panel tab). Each pair
becomes one subdivided **rectangular** plane in `MAQ_Sheets`: front face = recto,
back face = aligned verso, switched by *Geometry → Backfacing*, both on the same
UVs so they stay registered through folds. Grid is `SUBDIVISIONS × SUBDIVISIONS`
so it can be creased. Tuned for **Cycles**.

### `maq_blender_import_contour.py` — Blender import (contour-fitted)
Same idea, but each pair is a mesh cut to the island outline (with holes) instead
of a rectangle — better for edge-to-edge assembly and faithful thickness. Needs
`maq_extract_contours.py` first. Objects land in `MAQ_Sheets_Contour`.

### `maq_theme.py`
Shared dark/purple tkinter theme used by the GUIs (matches the MAQ Process app).

---

## Notes & tips

- **Folding:** *Simple Deform → Bend* for straight creases, or proportional
  editing on the subdivided mesh for paper curl. Wrong-side face after a fold =
  flipped normal → **Mesh → Normals → Recalculate Outside** (Shift+N).
- **Thickness (épaisseur):** add a thin *Solidify* modifier at export for the web
  viewer. Note this changes the recto/verso switch from *Backfacing* to a
  face-normal test — not yet wired into the shader.
- **Edge fidelity:** the torn outline is the fingerprint used by pairing and
  alignment. Aggressive background removal that nibbles the edges hurts both;
  prefer chroma-key over aggressive rembg where possible.
- **Image sizes:** alignment warps the verso into recto pixel space, so a recto
  and its aligned verso end up the same dimensions. Confirm on a couple of pairs
  before batching.

---

## Project layout

```
.
├── maq_split_islands.py          # island detection → manifest
├── maq_autopair.py               # shape-based pairing proposal
├── maq_pair_rv.py                # pairing GUI
├── maq_align_rv.py               # alignment engine
├── maq_align_gui.py              # alignment GUI
├── maq_extract_contours.py       # outline extraction into manifest
├── maq_blender_import.py         # Blender importer (rectangular)
├── maq_blender_import_contour.py # Blender importer (contour-fitted)
├── maq_check_alignment.py        # quick numeric check
├── maq_theme.py                  # shared GUI theme
├── main.py                       # TODO: describe (entry point?)
├── WinIslandProcess.py           # TODO: describe (processing GUI: unwrap + détourage?)
├── MAQ_Procces_AllInThree_V1.py  # TODO: describe / or remove if superseded
├── MAQ_Procces_Autopair_Test.py  # TODO: describe / or remove if a scratch test
├── assets/                       # TODO: describe
├── pyproject.toml
└── README.md
```

> The four **TODO** entries are files I couldn't document precisely — fill in a
> one-line description or delete the ones that were scratch/experiments.