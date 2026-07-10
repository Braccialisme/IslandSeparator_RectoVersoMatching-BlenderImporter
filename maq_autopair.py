"""
maq_autopair.py
===============
Auto-propose recto/verso pairings by shape, so you don't have to pair every
island by hand. NON-DESTRUCTIVE: by default it writes proposals to a NEW file
(<manifest>_autopaired.json) and never touches your original.

How it works:
  1. Each island's outline is a fingerprint. A true recto/verso pair is the
     SAME torn piece, mirrored — so their outlines match almost exactly.
  2. Cheap pre-filter: a real pair has nearly equal area (drops most non-pairs).
  3. For surviving candidates, reuse maq_align_rv's ICP to score outline
     distance over MIRROR flips only (a verso is a reflection of its recto —
     rotation matches are different pieces), with a penalty on any size gap.
  4. Solve a global one-to-one assignment (Hungarian) and keep only mutual,
     below-threshold matches. Noise / single-sided islands stay unpaired.
     Pairs whose runner-up scored nearly as well are flagged AMBIG (series of
     look-alike pieces) and must be confirmed by hand in the GUI.
  5. Within each pair, the more colourful side is labelled recto (painted),
     the plainer one verso. (Shape can't tell sides apart; colour can.)

Then open the result in the pairing GUI to confirm:
    python maq_pair_rv.py --manifest <manifest>_autopaired.json

Needs maq_align_rv.py in the same folder (it reuses the contour/ICP helpers
AND its unicode/UNC-safe image loader, M.imread_unicode).
"""

import json
import argparse
from pathlib import Path

import numpy as np
import cv2
from scipy.optimize import linear_sum_assignment

try:
    import maq_align_rv as M
except ImportError:
    raise SystemExit("Put maq_autopair.py next to maq_align_rv.py (it reuses its helpers).")

# ── Tunables ──────────────────────────────────────────────────────────────────
MATCH_N_PTS     = 256     # outline points for matching (fewer = faster)
MATCH_ICP_ITERS = 40      # ICP iterations per flip
AREA_RATIO_MIN  = 0.75    # pre-filter: smaller_area / larger_area must exceed this
MATCH_THRESHOLD = 0.06    # normalised outline distance below which a pair is accepted
CHECK_BAND      = 1.6     # matches between THRESHOLD and THRESHOLD*this are flagged "check"
# A verso is the BACK of the same piece = a MIRROR of the recto (reflection,
# det -1). 'none'/'180' are rotations (det +1): they can only match two
# DIFFERENT pieces that happen to share an outline — exactly the false pairs
# that showed up inverted/mismatched in Blender. Mirrors only. Two axes are
# kept (not one) because ICP is local: 'v' = 'h' + 180° and ICP won't reliably
# climb to a 180° rotation from a 0° start.
FLIPS           = ("h", "v")
SCALE_W         = 0.25    # penalty weight on |log(ICP scale)| — true pairs are
                          # ~same size after ArUco rectification, so a size gap
                          # is evidence AGAINST a match (kills same-shape,
                          # different-size series pieces pairing up)
AMBIG_RATIO     = 1.25    # runner-up / best must exceed this or the pair is
                          # flagged AMBIG (several near-identical candidates —
                          # typical for series pieces — make the best match a
                          # coin flip; a human must confirm those in the GUI)
BIG             = 1e6


def colourfulness(path: Path) -> float:
    """Hasler–Süsstrunk colourfulness inside the alpha mask. Painted recto > plain verso.

    Uses M.imread_unicode so accented + UNC paths don't silently read as None
    (which would return 0.0 and randomly mislabel recto/verso)."""
    img = M.imread_unicode(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        return 0.0
    if img.ndim == 2:
        return 0.0
    if img.shape[2] == 4:
        alpha, bgr = img[:, :, 3], img[:, :, :3]
    else:
        bgr = img
        alpha = np.full(img.shape[:2], 255, np.uint8)
    mask = alpha > 10
    if mask.sum() < 10:
        return 0.0
    b = bgr[:, :, 0].astype(np.float32)[mask]
    g = bgr[:, :, 1].astype(np.float32)[mask]
    r = bgr[:, :, 2].astype(np.float32)[mask]
    rg = r - g
    yb = 0.5 * (r + g) - b
    return float(np.sqrt(rg.std()**2 + yb.std()**2) +
                 0.3 * np.sqrt(rg.mean()**2 + yb.mean()**2))


def load_island(folder: Path, entry: dict):
    """Centroid-subtracted outline + area + colour. Returns None if no contour."""
    path = folder / entry["filename"]
    try:
        pts, size, cen = M.extract_contour(path, MATCH_N_PTS)
        mask = M.load_filled_mask(path)
    except Exception as e:
        print(f"  skip {entry['filename']}: {e}")
        return None
    p = pts - np.array(cen, dtype=float)
    diag = float(np.linalg.norm(p.max(0) - p.min(0))) or 1.0
    return {
        "entry": entry,
        "name":  entry["filename"],
        "pts":   p,
        "area":  int((mask > 127).sum()),
        "diag":  diag,
        "colour": colourfulness(path),
    }


def shape_distance(a: dict, b: dict) -> float:
    """Best (min) normalised ICP residual aligning b's MIRRORED outline onto a's.

    Mirrors only (see FLIPS above) — a rotation match is a different piece, not
    a verso. The ICP residual is already symmetric chamfer (maq_align_rv v6).
    A scale-gap penalty is added: icp_rotation silently rescales b to a's diag,
    so without it two same-shape pieces of different sizes scored as twins."""
    tgt = a["pts"]
    tgt_diag = a["diag"]
    best = BIG
    for flip in FLIPS:
        c = b["pts"].copy()
        if flip == "h":
            c[:, 0] = -c[:, 0]
        else:  # "v"
            c[:, 1] = -c[:, 1]
        try:
            _, scale, err = M.icp_rotation(c, tgt, MATCH_ICP_ITERS)
        except Exception:
            continue
        d = err / tgt_diag + SCALE_W * abs(np.log(max(scale, 1e-9)))
        best = min(best, d)
    return best


def autopair(manifest_path: str, out_path: str | None, inplace: bool, report_only: bool,
             threshold: float):
    mpath = Path(manifest_path)
    folder = mpath.parent
    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)

    print(f"Loading {len(manifest)} islands…")
    kept = [e for e in manifest if not e.get("ignore")]
    skipped = len(manifest) - len(kept)
    if skipped:
        print(f"  ({skipped} tagged junk skipped — markers/cards/charts)")
    islands = [isl for e in kept if (isl := load_island(folder, e)) is not None]
    N = len(islands)
    print(f"{N} islands with valid outlines.\n")
    if N < 2:
        print("Not enough islands to pair.")
        return

    # ── Distance matrix (symmetric, area pre-filtered) ───────────────────────
    D = np.full((N, N), BIG)
    for i in range(N):
        for j in range(i + 1, N):
            ai, aj = islands[i]["area"], islands[j]["area"]
            if min(ai, aj) / max(ai, aj) < AREA_RATIO_MIN:
                continue
            d = shape_distance(islands[i], islands[j])
            D[i, j] = D[j, i] = d

    # ── Global assignment, keep mutual matches under threshold ───────────────
    row, col = linear_sum_assignment(D)
    perm = {r: c for r, c in zip(row, col)}

    def runner_up(i, j):
        """Best score i has with anyone OTHER than j (BIG if no other candidate)."""
        m = np.ones(N, bool); m[i] = m[j] = False
        row = D[i][m]
        return float(row.min()) if row.size else BIG

    pairs, used = [], set()
    for i in range(N):
        j = perm.get(i)
        if j is None or perm.get(j) != i:        # must be mutual (2-cycle)
            continue
        if i in used or j in used or D[i, j] >= threshold:
            continue
        used.add(i); used.add(j)
        # Lowe-style ratio test: if either side has a runner-up nearly as good
        # as the chosen match, the pair is a coin flip between look-alike
        # pieces (series décors!) — keep it, but flag it for human review.
        d = float(D[i, j])
        margin = min(runner_up(i, j), runner_up(j, i)) / max(d, 1e-9)
        ambiguous = margin < AMBIG_RATIO
        # recto = more colourful (painted) side
        ri, vi = (i, j) if islands[i]["colour"] >= islands[j]["colour"] else (j, i)
        pairs.append((ri, vi, d, ambiguous))

    # ── Report ────────────────────────────────────────────────────────────────
    n_ambig = sum(1 for *_, amb in pairs if amb)
    print(f"Proposed {len(pairs)} pairs (threshold {threshold:.3f}, "
          f"{n_ambig} ambiguous):\n")
    for ri, vi, d, amb in sorted(pairs, key=lambda x: x[2]):
        flag = "  AMBIG " if amb else ("        " if d < threshold / CHECK_BAND else "  CHECK ")
        print(f"{flag}{d:6.4f}  RECTO {islands[ri]['name']}")
        print(f"                 VERSO {islands[vi]['name']}")
    if n_ambig:
        print(f"\n⚠ {n_ambig} AMBIG pair(s): a runner-up scored nearly as well — "
              f"look-alike series pieces. Verify these in the pairing GUI first.")
    unmatched = [islands[i]["name"] for i in range(N) if i not in used]
    if unmatched:
        print(f"\nUnmatched ({len(unmatched)}) — noise or single-sided:")
        for n in unmatched:
            print(f"    {n}")
    print()

    if report_only:
        print("Report only — nothing written.")
        return

    # ── Write proposals into a COPY of the manifest ──────────────────────────
    for e in manifest:
        e["paired_with"] = None
        e.setdefault("side", e.get("side"))
    by_name = {e["filename"]: e for e in manifest}
    for ri, vi, d, amb in pairs:
        re_, ve = islands[ri]["entry"], islands[vi]["entry"]
        for k, side in ((re_["filename"], "recto"), (ve["filename"], "verso")):
            by_name[k]["paired_with"]    = ve["filename"] if side == "recto" else re_["filename"]
            by_name[k]["side"]           = side
            by_name[k]["pair_score"]     = round(d, 4)   # lower = better match
            by_name[k]["pair_ambiguous"] = amb           # runner-up almost as good — confirm by hand

    target = mpath if inplace else Path(out_path or mpath.with_name(mpath.stem + "_autopaired.json"))
    with open(target, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"✓ Wrote proposals to: {target}")
    if not inplace:
        print(f"  Your original {mpath.name} is untouched.")
    print(f"  Confirm in the GUI:  python maq_pair_rv.py --manifest \"{target}\"")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Auto-propose recto/verso pairs by shape.")
    ap.add_argument("--manifest", default=M.DEFAULT_MANIFEST)
    ap.add_argument("--out", default=None, help="output manifest (default: <name>_autopaired.json)")
    ap.add_argument("--inplace", action="store_true", help="overwrite the input manifest instead")
    ap.add_argument("--report-only", action="store_true", help="print proposals, write nothing")
    ap.add_argument("--threshold", type=float, default=MATCH_THRESHOLD,
                    help="max outline distance to accept a pair (lower = stricter)")
    args = ap.parse_args()
    autopair(args.manifest, args.out, args.inplace, args.report_only, args.threshold)