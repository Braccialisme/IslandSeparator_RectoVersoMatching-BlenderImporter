# MAQ — Recto/Verso Reconstruction Tools

Tooling for the **Opéra de Paris** project: 19th‑century scenographic scale models
(*maquettes de décors*). Each cardboard piece was photographed **recto** (painted
face) and **verso** (blank back) separately, rectified with ArUco markers. These
tools detect the individual pieces, pair recto with verso, align the two sides
like a real sheet of paper, and import the result into Blender as double‑sided,
foldable planes for 3D assembly and publication (Gallica / national web library).

---

## Pipeline at a glance

```
rectified PNGs
   │
   ▼  maq_split_islands.py      detect & crop each floating piece → islands_manifest.json
   │
   ▼  maq_pair_rv.py  (GUI)     assign recto/verso and pair islands by hand
   │
   ▼  maq_align_rv.py (+ GUI)   ICP + overlap minimisation → flip/rotation/offset,
   │                            debug overlays, and aligned/<name>_aligned.png
   │
   ▼  maq_blender_import.py     one double‑sided foldable plane per pair, in Blender
```

Everything is keyed off a single `islands_manifest.json` that lives next to the
images and gets enriched at each step.

---

## Install

Requires Python 3.10+. Dependencies (from `pyproject.toml`): `numpy`,
`opencv-python`, `pillow`, `pygltflib`, `scikit-image`, `scipy`. The GUIs use
the standard‑library `tkinter`.

With `uv` (recommended — reads `pyproject.toml` directly):

```bash
uv sync
```

Or with pip:

```bash
pip install numpy opencv-python pillow pygltflib scikit-image scipy
```

The Blender importer runs **inside Blender** (Blender ships its own Python), so it
doesn't need the environment above.

---

## Tools

### `maq_split_islands.py`
Detects separate pieces ("islands") in each rectified/detoured alpha PNG, crops
each one tight, and records size + filename in `islands_manifest.json`.

### `maq_pair_rv.py` — pairing GUI
Visual tool to mark each island as recto or verso and pair the two sides
(piece names are random, so pairing is manual).

```bash
python maq_pair_rv.py            # opens a file picker for the manifest
python maq_pair_rv.py --manifest path/to/islands_manifest.json
```

Click two thumbnails, press **Space** to pair, **S** to save.

### `maq_align_rv.py` — alignment engine
Two stages per pair:

1. **ICP** on the outlines finds the best flip (`h` / `v` / `180` / `none`) and
   in‑plane rotation.
2. **Overlap minimisation** (Nelder‑Mead on the XOR of the filled masks) refines
   translation and rotation together.

Outputs, per pair, into the manifest (`align_transform`): flip, rotation,
centroid‑to‑centroid offset, and two error metrics. It also writes:

- `align_debug/<recto>_align_debug.png` — overlay where **blue = recto**,
  **green = verso**, **cyan = overlap**. A good pair is mostly cyan.
- `aligned/<verso>_aligned.png` — the verso warped into recto pixel space, so it
  overlays the recto exactly. (Drop it over the recto in any image editor as a
  sanity check — the silhouettes should match like the debug PNG.)

```bash
python maq_align_rv.py --manifest path/to/islands_manifest.json
```

### `maq_align_gui.py` — alignment GUI
Front‑end for the engine above, for students who'd rather not use the terminal.
Pick a manifest, set the search radius / contour points, toggle debug overlays,
**Run Alignment**, and watch the log. The **Quality report** button lists every
pair sorted by overlap error so you can spot the bad ones fast.

```bash
python maq_align_gui.py
```

### `maq_blender_import.py` — Blender import
Run inside Blender (paste in the Text editor and **Run Script**, or use the
**MAQ** tab in the N‑panel → *Import from Manifest*). Each pair becomes **one
subdivided plane** in the `MAQ_Sheets` collection:

- Front face → recto texture, back face → aligned verso, switched in‑shader by
  *Geometry → Backfacing*. Both use the same UVs, so a point on the sheet shows
  the registered recto/verso on each side and stays aligned through folds.
- The plane is a `SUBDIVISIONS × SUBDIVISIONS` grid (default 24) so it can be
  creased and folded. Edit `SUBDIVISIONS` at the top of the file to taste.
- Tuned for **Cycles** (materials are double‑sided automatically).

### `maq_check_alignment.py`
Tiny standalone sanity check: prints the size and centroid of a recto and its
aligned verso, plus the pixel delta. Superseded by the GUI's **Quality report**,
but handy for a quick spot‑check on one pair.

---

## Notes & tips

- **Folding:** use *Simple Deform → Bend* for straight creases, or proportional
  editing on the subdivided grid for paper curl. If a folded face shows the wrong
  side, its normal is flipped — select and **Mesh → Normals → Recalculate Outside**
  (Shift+N).
- **Thickness (épaisseur):** for a web viewer you can add a thin *Solidify*
  modifier at export. Note this changes the recto/verso switch from *Backfacing*
  to a face‑normal test (the bottom surface is no longer "backfacing").
- **Image sizes:** alignment assumes recto and its aligned verso end up the same
  pixel dimensions (they're warped into recto space). Confirm on a couple of pairs
  before batching.

---

## Project layout

```
BlenderImportTools/
├── maq_split_islands.py
├── maq_pair_rv.py          # pairing GUI
├── maq_align_rv.py         # alignment engine
├── maq_align_gui.py        # alignment GUI
├── maq_blender_import.py   # Blender importer
├── maq_check_alignment.py  # quick numeric check
├── maq_theme.py            # shared GUI theme
├── main.py
├── pyproject.toml
└── README.md
```