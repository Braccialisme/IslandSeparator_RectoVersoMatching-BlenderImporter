"""
maq_align_rv.py  v5  (warp fixed + unicode-safe I/O)
====================================================
Step 2b of the MAQ recto/verso pipeline.

Two-stage alignment:
  Stage 1 — ICP on contour points: finds best flip + rotation
  Stage 2 — Contour overlap minimization: finds precise translation
             by minimizing XOR area between filled contour masks

FIX (v5): the verso warp now reproduces the EXACT mask pipeline that
produced the perfect debug overlay, then crops the recto region out.
Previously it (a) crashed on RGBA in rotate_mask, (b) baked the refined
angle instead of the ICP angle that v_canvas was built with, and
(c) reversed the rotate/resize order. All three are fixed below.

PATCH (I/O): every cv2.imread / cv2.imwrite is replaced by imread_unicode /
imwrite_unicode, which round-trip through open(path,'rb')/imdecode and
imencode/open(path,'wb'). cv2's own file I/O silently fails on UNC paths
(\\\\horus\\...) and on accented folder names on Windows; the byte-buffer
approach does not. Decoding/encoding behaviour is otherwise identical.

Output stored in manifest per pair:
  flip         : 'h' | 'v' | '180' | 'none'
  rotation_deg : in-plane rotation for verso
  offset_x_px  : final translation X in recto pixel space
  offset_y_px  : final translation Y in recto pixel space
  error_icp    : mean contour distance after ICP (lower = better)
  error_overlap: fraction of non-overlapping area after translation (lower = better)
"""

import cv2
import numpy as np
import json
import argparse
from pathlib import Path
from scipy.spatial import cKDTree
from scipy.optimize import minimize

DEFAULT_MANIFEST = r"C:\Users\iconem\Desktop\MAQ_ImportTest\islands_manifest.json"

N_CONTOUR_PTS = 512
ICP_ITERATIONS = 80
SAVE_DEBUG = True
DEBUG_SUFFIX = "_align_debug.png"
DEBUG_SUBDIR = "align_debug"   # subfolder inside manifest folder

# Search radius for translation optimization (px, in recto space)
# Increase if pieces are very offset; decrease for speed
SEARCH_RADIUS = 150


# ── Unicode / UNC-safe image I/O ───────────────────────────────────────────────

def imread_unicode(path, flags=cv2.IMREAD_UNCHANGED):
    """cv2.imread replacement that handles unicode/accented + UNC paths on Windows.

    Returns None on failure (same contract as cv2.imread)."""
    try:
        with open(str(path), 'rb') as f:
            data = np.frombuffer(f.read(), dtype=np.uint8)
        return cv2.imdecode(data, flags)
    except Exception:
        return None


def imwrite_unicode(path, img) -> bool:
    """cv2.imwrite replacement that handles unicode/accented + UNC paths on Windows.

    Returns True on success, False on failure."""
    try:
        ext = Path(path).suffix.lower()
        ok, buf = cv2.imencode(ext, img)
        if not ok:
            return False
        with open(str(path), 'wb') as f:
            f.write(buf.tobytes())
        return True
    except Exception:
        return False


# ── Image loading ─────────────────────────────────────────────────────────────

def load_filled_mask(img_path: Path) -> np.ndarray:
    """Load image, return uint8 filled binary mask (255 inside shape, 0 outside)."""
    img = imread_unicode(img_path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(f"Cannot read {img_path}")
    if img.ndim == 3 and img.shape[2] == 4:
        alpha = img[:, :, 3]
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        _, alpha = cv2.threshold(gray, 10, 255, cv2.THRESH_BINARY)

    _, binary = cv2.threshold(alpha, 10, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    # Fill holes so we have a solid mask
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(binary)
    if contours:
        cv2.drawContours(filled, contours, -1, 255, thickness=cv2.FILLED)
    return filled


def extract_contour(img_path: Path, n_pts: int):
    img = imread_unicode(img_path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(f"Cannot read {img_path}")
    H, W = img.shape[:2]

    if img.ndim == 3 and img.shape[2] == 4:
        alpha = img[:, :, 3]
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        _, alpha = cv2.threshold(gray, 10, 255, cv2.THRESH_BINARY)

    _, binary = cv2.threshold(alpha, 10, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        raise ValueError(f"No contour in {img_path}")

    cnt = max(contours, key=cv2.contourArea)
    pts = cnt.reshape(-1, 2).astype(float)
    idx = np.linspace(0, len(pts) - 1, n_pts, dtype=int)
    pts = pts[idx]

    M = cv2.moments(cnt)
    cx = M["m10"] / M["m00"] if M["m00"] > 0 else W / 2
    cy = M["m01"] / M["m00"] if M["m00"] > 0 else H / 2

    return pts, (W, H), (cx, cy)


# ── Flip helpers ──────────────────────────────────────────────────────────────

def apply_flip_px(pts, flip, W, H):
    p = pts.copy()
    if flip == 'h':    p[:, 0] = W - p[:, 0]
    elif flip == 'v':  p[:, 1] = H - p[:, 1]
    elif flip == '180':
        p[:, 0] = W - p[:, 0]
        p[:, 1] = H - p[:, 1]
    return p


def apply_flip_mask(mask, flip):
    if flip == 'h':    return np.fliplr(mask)
    elif flip == 'v':  return np.flipud(mask)
    elif flip == '180':return np.flipud(np.fliplr(mask))
    return mask.copy()


# ── Stage 1: ICP ─────────────────────────────────────────────────────────────

def icp_rotation(src, tgt, n_iter):
    """Rotation + scale ICP, centroid-subtracted inputs.

    v6 fixes:
      • Kabsch recentring — tgt[idx] (the matched subset) has a non-zero
        centroid in general, and Kabsch requires BOTH point sets centred on
        their matched centroids. Skipping that mixed a translation component
        into every rotation estimate and biased the recovered angle.
      • Symmetric chamfer error — src→tgt alone lets a small outline nest
        inside a bigger one with a deceptively low score; averaging both
        directions kills that failure mode. (Scale of the value is comparable,
        so existing thresholds stay valid.)
      • Early exit when the incremental rotation is negligible.
      • Scale from RMS radius, not bbox diagonal — the bbox diagonal changes
        with rotation (up to ~√2 for elongated pieces), so the old estimate
        was biased whenever the verso was rotated relative to the recto. RMS
        distance from the centroid is rotation-invariant.
    """
    src_rms = np.sqrt((src ** 2).sum(1).mean())
    tgt_rms = np.sqrt((tgt ** 2).sum(1).mean())
    scale = tgt_rms / src_rms if src_rms > 0 else 1.0
    s = src * scale
    angle = 0.0
    tree = cKDTree(tgt)          # tgt is static — build once
    for _ in range(n_iter):
        _, idx = tree.query(s)
        m  = tgt[idx]
        sc = s - s.mean(0)
        mc = m - m.mean(0)
        H = sc.T @ mc
        U, S, Vt = np.linalg.svd(H)
        R = Vt.T @ U.T
        if np.linalg.det(R) < 0:
            Vt[-1, :] *= -1
            R = Vt.T @ U.T
        step = np.degrees(np.arctan2(R[1, 0], R[0, 0]))
        s = (R @ s.T).T
        angle += step
        if abs(step) < 1e-4:
            break
    d_st, _ = tree.query(s)
    d_ts, _ = cKDTree(s).query(tgt)
    return float(angle), float(scale), float((d_st.mean() + d_ts.mean()) / 2.0)


def rotate_mask(mask, angle_deg, cx, cy):
    """Rotate a mask OR a multi-channel (RGBA) image around (cx, cy).

    FIX: use shape[:2] so this works for both 2-D masks and 3-D images.
    """
    H, W = mask.shape[:2]
    M = cv2.getRotationMatrix2D((cx, cy), -angle_deg, 1.0)
    return cv2.warpAffine(mask, M, (W, H),
                          flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=0)


# ── Stage 2: Overlap minimization ────────────────────────────────────────────

def overlap_score(tx: float, ty: float,
                  r_canvas: np.ndarray,
                  v_canvas: np.ndarray) -> float:
    """
    Translate v_canvas by (tx, ty) and compute XOR fraction vs r_canvas.
    Returns fraction of non-overlapping pixels (0 = perfect, 1 = no overlap).
    """
    H, W = r_canvas.shape
    M = np.float32([[1, 0, tx], [0, 1, ty]])
    v_shifted = cv2.warpAffine(v_canvas, M, (W, H),
                               flags=cv2.INTER_NEAREST,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    r_bin = (r_canvas > 127).astype(np.uint8)
    v_bin = (v_shifted > 127).astype(np.uint8)

    union = np.logical_or(r_bin, v_bin).sum()
    if union == 0:
        return 1.0
    xor   = np.logical_xor(r_bin, v_bin).sum()
    return float(xor) / float(union)


def overlap_score_full(tx: float, ty: float, angle: float,
                        r_canvas: np.ndarray,
                        v_canvas: np.ndarray,
                        cx: float, cy: float) -> float:
    """XOR score with rotation + translation applied to v_canvas."""
    H, W = r_canvas.shape
    # Rotate around canvas center
    M_rot = cv2.getRotationMatrix2D((cx, cy), -angle, 1.0)
    v_rot = cv2.warpAffine(v_canvas, M_rot, (W, H),
                           flags=cv2.INTER_NEAREST,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    # Translate
    M_tx = np.float32([[1, 0, tx], [0, 1, ty]])
    v_shifted = cv2.warpAffine(v_rot, M_tx, (W, H),
                               flags=cv2.INTER_NEAREST,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    r_bin = (r_canvas > 127).astype(np.uint8)
    v_bin = (v_shifted > 127).astype(np.uint8)
    union = np.logical_or(r_bin, v_bin).sum()
    if union == 0:
        return 1.0
    return float(np.logical_xor(r_bin, v_bin).sum()) / float(union)


def find_best_translation(r_canvas: np.ndarray,
                           v_canvas: np.ndarray,
                           search_radius: int,
                           init_angle: float = 0.0) -> tuple[float, float, float, float]:
    """
    Two-pass search optimizing (tx, ty, angle) jointly:
      Pass 1 - coarse grid at 1/8 resolution for translation (angle fixed from ICP)
      Pass 2 - Nelder-Mead (tx, ty, angle) at full resolution around winner
    Returns (tx, ty, final_angle, score)
    """
    DOWNSAMPLE = 8
    H, W = r_canvas.shape
    cx, cy = W / 2, H / 2
    dW, dH = max(1, W // DOWNSAMPLE), max(1, H // DOWNSAMPLE)
    r_small = cv2.resize(r_canvas, (dW, dH), interpolation=cv2.INTER_AREA)
    v_small = cv2.resize(v_canvas, (dW, dH), interpolation=cv2.INTER_AREA)
    sr_small = max(1, search_radius // DOWNSAMPLE)
    cx_s, cy_s = dW / 2, dH / 2

    best_score = float("inf")
    best_tx, best_ty = 0.0, 0.0

    for dy in range(-sr_small, sr_small + 1):
        for dx in range(-sr_small, sr_small + 1):
            score = overlap_score_full(dx, dy, init_angle, r_small, v_small, cx_s, cy_s)
            if score < best_score:
                best_score = score
                best_tx, best_ty = float(dx), float(dy)

    best_tx *= DOWNSAMPLE
    best_ty *= DOWNSAMPLE

    # Joint (tx, ty, angle) refinement at full resolution
    def obj(params):
        return overlap_score_full(params[0], params[1], params[2],
                                  r_canvas, v_canvas, cx, cy)

    result = minimize(obj, [best_tx, best_ty, init_angle],
                      method='Nelder-Mead',
                      options={'xatol': 0.2, 'fatol': 0.0003,
                               'maxiter': 500, 'adaptive': True})

    return float(result.x[0]), float(result.x[1]), float(result.x[2]), float(result.fun)


# ── Debug overlay ─────────────────────────────────────────────────────────────

def save_debug(r_canvas, v_canvas_aligned, out_path):
    H, W = r_canvas.shape
    canvas_rgb = np.zeros((H, W, 3), dtype=np.uint8)
    r = (r_canvas > 127).astype(np.uint8) * 180
    v = (v_canvas_aligned > 127).astype(np.uint8) * 180
    canvas_rgb[:, :, 0] = r           # blue  = recto
    canvas_rgb[:, :, 1] = v           # green = verso
    canvas_rgb[:, :, 2] = np.minimum(r, v)  # cyan  = overlap
    scale = min(1.0, 900 / max(H, W))
    if scale < 1.0:
        canvas_rgb = cv2.resize(canvas_rgb,
                                (int(W * scale), int(H * scale)),
                                interpolation=cv2.INTER_AREA)
    cv2.putText(canvas_rgb, "blue=recto  green=verso  cyan=overlap",
                (10, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)
    if not imwrite_unicode(out_path, canvas_rgb):
        raise IOError(f"Cannot write debug image {out_path}")


# ── Main ──────────────────────────────────────────────────────────────────────

def process_manifest(manifest_path: str, force: bool = False, flip_axis: str = "h"):
    mpath  = Path(manifest_path)
    folder = mpath.parent

    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)

    by_name   = {e["filename"]: e for e in manifest}
    processed = set()
    pairs     = []

    for entry in manifest:
        fname   = entry["filename"]
        partner = entry.get("paired_with")
        if not partner or fname in processed:
            continue
        if entry.get("side") != "recto":
            continue
        if partner not in by_name:
            continue
        pairs.append((entry, by_name[partner]))
        processed.add(fname)
        processed.add(partner)

    print(f"Found {len(pairs)} pairs.\n")

    # A physical verso is the SAME piece seen from the back = a MIRROR of the
    # recto (a reflection, determinant -1): 'h' or 'v'. 'none' and '180' are
    # rotations (determinant +1, orientation-preserving) — they can only match
    # a near-symmetric torn outline by luck, and when they win by a razor-thin
    # ICP margin the verso is baked with the wrong handedness and the face reads
    # inverted in Blender. So we NEVER offer rotations as flip candidates.
    #
    # Which mirror axis is correct is a property of the capture rig, not the
    # piece: the sheet is flipped over one consistent edge for the whole shoot.
    # Deciding it per-piece (old FLIPS=['h','none','v','180']) let a few pieces
    # pick the wrong axis and invert. Default to a single fixed axis for the
    # whole batch; use 'auto' only if the rig axis genuinely varied.
    if flip_axis == "auto":
        FLIPS = ['h', 'v']            # mirrors only, chosen per-piece by ICP
    elif flip_axis in ("h", "v"):
        FLIPS = [flip_axis]           # one fixed mirror axis for the whole batch
    else:
        raise ValueError(f"flip_axis must be 'h', 'v', or 'auto', got {flip_axis!r}")
    print(f"Flip candidates: {FLIPS}  (flip_axis={flip_axis})\n")

    n_aligned = 0
    n_skipped = 0

    for recto_entry, verso_entry in pairs:
        # ── Incremental: skip pairs already aligned (unless --force) ──────────
        # A pair is "done" when it carries an align_transform AND its aligned
        # PNG still exists on disk. This lets a second pass re-align ONLY the
        # pairs you added by hand, leaving finished work untouched.
        if not force:
            prev = recto_entry.get("verso_aligned_file")
            if recto_entry.get("align_transform") and prev and (folder / prev).exists():
                print(f"Skip (already aligned): {recto_entry['filename']}  ↔  {verso_entry['filename']}")
                n_skipped += 1
                continue
        n_aligned += 1

        recto_path = folder / recto_entry["filename"]
        verso_path = folder / verso_entry["filename"]
        print(f"Aligning: {recto_entry['filename']}")
        print(f"      ↔   {verso_entry['filename']}")

        try:
            r_pts, r_size, r_cen = extract_contour(recto_path, N_CONTOUR_PTS)
            v_pts, v_size, v_cen = extract_contour(verso_path, N_CONTOUR_PTS)
            r_mask = load_filled_mask(recto_path)
            v_mask = load_filled_mask(verso_path)
        except Exception as e:
            print(f"  ERROR: {e}\n")
            continue

        rW, rH = r_size
        vW, vH = v_size
        scale_to_recto = np.array([rW / vW, rH / vH])

        # ── Stage 1: ICP — find best flip + rotation ──────────────────────────
        best_icp_error = float("inf")
        best_flip  = FLIPS[0]
        best_angle = 0.0

        for flip in FLIPS:
            vp = apply_flip_px(v_pts, flip, vW, vH) * scale_to_recto
            r_c = np.array(r_cen)
            v_c = vp.mean(axis=0)
            try:
                angle, _, error = icp_rotation(vp - v_c, r_pts - r_c, ICP_ITERATIONS)
            except Exception as e:
                print(f"  ICP failed flip={flip}: {e}")
                continue
            print(f"  ICP flip={flip:4s}  angle={angle:+7.2f}°  error={error:.2f}")
            if error < best_icp_error:
                best_icp_error = error
                best_flip  = flip
                best_angle = angle

        print(f"  → ICP: flip={best_flip}  angle={best_angle:+.2f}°  err={best_icp_error:.2f}")

        # ── Stage 2: Overlap minimization ────────────────────────────────────
        # Build common canvas: large enough for both masks
        CANVAS = max(rW, rH, vW, vH) * 2
        HALF   = CANVAS // 2

        # Paint recto mask centered on its content centroid
        r_canvas = np.zeros((CANVAS, CANVAS), dtype=np.uint8)
        r_ox = HALF - int(r_cen[0])
        r_oy = HALF - int(r_cen[1])
        _paste_mask(r_canvas, r_mask, r_ox, r_oy)

        # Apply flip + rotation to verso mask, paint centered on its centroid
        vp_flipped = apply_flip_px(v_pts, best_flip, vW, vH)
        v_cen_flipped = vp_flipped.mean(axis=0)

        v_mask_flipped  = apply_flip_mask(v_mask, best_flip)
        v_mask_rotated  = rotate_mask(v_mask_flipped, best_angle,
                                      v_cen_flipped[0], v_cen_flipped[1])

        # Resize verso to recto pixel dimensions for fair overlap
        v_mask_scaled = cv2.resize(v_mask_rotated, (rW, rH),
                                   interpolation=cv2.INTER_NEAREST)
        # Recompute centroid of scaled verso
        vp_scaled_c = vp_flipped.mean(axis=0) * scale_to_recto

        v_canvas = np.zeros((CANVAS, CANVAS), dtype=np.uint8)
        v_ox = HALF - int(vp_scaled_c[0])
        v_oy = HALF - int(vp_scaled_c[1])
        _paste_mask(v_canvas, v_mask_scaled, v_ox, v_oy)

        # FIX (Bug 2): remember the angle that is BAKED into v_canvas.
        # best_angle gets reassigned to the refined angle below, but the warp
        # must rebuild the image with this same baked angle to match the debug.
        bake_angle = best_angle

        print(f"  Optimizing (tx, ty, angle) search ±{SEARCH_RADIUS}px...", end="", flush=True)
        try:
            tx_canvas, ty_canvas, refined_angle, overlap_err = find_best_translation(
                r_canvas, v_canvas, SEARCH_RADIUS, init_angle=best_angle
            )
            base_tx = float(r_cen[0] - vp_scaled_c[0])
            base_ty = float(r_cen[1] - vp_scaled_c[1])
            tx = base_tx + tx_canvas
            ty = base_ty + ty_canvas
            angle_delta = refined_angle - best_angle
            best_angle = refined_angle  # use refined angle going forward
            print(f" done. score={overlap_err:.4f}")
            print(f"  → Refined: tx=({tx:.1f},{ty:.1f})px  "
                  f"angle={refined_angle:+.2f}° (delta={angle_delta:+.2f}°)  "
                  f"score={overlap_err:.4f}")
        except Exception as e:
            print(f" FAILED: {e}")
            tx = float(r_cen[0] - vp_scaled_c[0])
            ty = float(r_cen[1] - vp_scaled_c[1])
            tx_canvas, ty_canvas = 0.0, 0.0
            overlap_err = 1.0

        # ── Debug overlay ─────────────────────────────────────────────────────
        if SAVE_DEBUG:
            # Apply refined rotation + translation to v_canvas for overlay
            cx_c, cy_c = CANVAS / 2, CANVAS / 2
            M_rot = cv2.getRotationMatrix2D((cx_c, cy_c), -best_angle, 1.0)
            v_rotated = cv2.warpAffine(v_canvas, M_rot, (CANVAS, CANVAS),
                                       flags=cv2.INTER_NEAREST,
                                       borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            M_shift = np.float32([[1, 0, tx_canvas], [0, 1, ty_canvas]])
            v_shifted = cv2.warpAffine(v_rotated, M_shift, (CANVAS, CANVAS),
                                       flags=cv2.INTER_NEAREST,
                                       borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            dbg_dir = folder / DEBUG_SUBDIR
            dbg_dir.mkdir(exist_ok=True)
            debug_path = dbg_dir / recto_entry["filename"].replace(".png", DEBUG_SUFFIX)
            try:
                save_debug(r_canvas, v_shifted, debug_path)
                print(f"  Debug: {debug_path.name}")
            except Exception as e:
                print(f"  Debug save failed: {e}")

        print()

        import math as _math
        transform = {
            "flip":             best_flip,
            "rotation_deg":     round(best_angle, 4),
            "recto_centroid_x": round(float(r_cen[0]), 2),
            "recto_centroid_y": round(float(r_cen[1]), 2),
            "verso_centroid_x": round(float(v_cen[0]), 2),
            "verso_centroid_y": round(float(v_cen[1]), 2),
            "delta_x_px":       round(tx, 2),
            "delta_y_px":       round(ty, 2),
            "error_icp":        round(best_icp_error, 4),
            "error_overlap":    round(overlap_err, 4),
            "recto_size":       list(r_size),
            "verso_size":       list(v_size),
        }

        recto_entry["align_transform"] = transform
        verso_entry["align_transform"] = transform

        # ── Warp verso into recto pixel space ─────────────────────────────────
        # Reproduce the EXACT pipeline that built v_canvas (and therefore the
        # perfect debug overlay), but on the real RGBA image, then crop out the
        # recto region. Because every transform matches the mask pipeline
        # pixel-for-pixel, the cropped verso lands on the recto identically to
        # the debug PNG.
        #
        # Pipeline (must mirror the mask path above):
        #   1. flip
        #   2. rotate by bake_angle around the flipped centroid in VERSO space
        #   3. resize to recto dimensions
        #   4. paste onto the shared canvas at (v_ox, v_oy)
        #   5. canvas-space rotation (best_angle, refined) + translation (tx/ty_canvas)
        #   6. crop the recto region [r_oy:r_oy+rH, r_ox:r_ox+rW]
        warped_name = verso_entry["filename"].replace(".png", "_aligned.png")
        aligned_dir = folder / "aligned"
        aligned_dir.mkdir(exist_ok=True)
        warped_path = aligned_dir / warped_name
        try:
            v_img = imread_unicode(verso_path, cv2.IMREAD_UNCHANGED)
            if v_img is None:
                raise FileNotFoundError(f"Cannot read {verso_path}")
            if v_img.ndim == 2:
                v_img = cv2.cvtColor(v_img, cv2.COLOR_GRAY2BGRA)
            elif v_img.shape[2] == 3:
                v_img = cv2.cvtColor(v_img, cv2.COLOR_BGR2BGRA)

            # 1) flip  (same as v_mask_flipped)
            v_img_f = apply_flip_mask(v_img, best_flip)
            # 2) rotate around flipped centroid in VERSO px space, by the SAME
            #    angle baked into v_canvas (FIX Bug 2: bake_angle, not best_angle).
            #    rotate_mask now handles RGBA (FIX Bug 1).
            v_img_rot = rotate_mask(v_img_f, bake_angle,
                                    v_cen_flipped[0], v_cen_flipped[1])
            # 3) resize to recto dimensions  (FIX Bug 3: rotate BEFORE resize)
            v_img_scaled = cv2.resize(v_img_rot, (rW, rH),
                                      interpolation=cv2.INTER_LINEAR)
            # 4) paste onto the shared canvas at the SAME offset as v_canvas
            v_img_canvas = np.zeros((CANVAS, CANVAS, 4), dtype=np.uint8)
            _paste_mask_rgba(v_img_canvas, v_img_scaled, v_ox, v_oy)
            # 5) apply the SAME canvas-space rotation (refined) + translation
            #    that the debug overlay used
            cx_c, cy_c = CANVAS / 2, CANVAS / 2
            M_rot2 = cv2.getRotationMatrix2D((cx_c, cy_c), -best_angle, 1.0)
            v_img_canvas = cv2.warpAffine(v_img_canvas, M_rot2, (CANVAS, CANVAS),
                                          flags=cv2.INTER_LINEAR,
                                          borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            M_shift = np.float32([[1, 0, tx_canvas], [0, 1, ty_canvas]])
            v_img_canvas = cv2.warpAffine(v_img_canvas, M_shift, (CANVAS, CANVAS),
                                          flags=cv2.INTER_LINEAR,
                                          borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            # 6) crop exactly where recto lives on the canvas (inverse of r_ox/r_oy)
            x0 = max(0, r_ox);  x1 = min(CANVAS, r_ox + rW)
            y0 = max(0, r_oy);  y1 = min(CANVAS, r_oy + rH)
            crop = v_img_canvas[y0:y1, x0:x1]
            if crop.shape[:2] != (rH, rW):
                padded = np.zeros((rH, rW, 4), dtype=np.uint8)
                py = y0 - r_oy
                px = x0 - r_ox
                padded[py:py + crop.shape[0], px:px + crop.shape[1]] = crop
                crop = padded

            if not imwrite_unicode(warped_path, crop):
                raise IOError(f"Cannot write aligned image {warped_path}")
            recto_entry["verso_aligned_file"] = str(Path("aligned") / warped_name)
            verso_entry["verso_aligned_file"] = str(Path("aligned") / warped_name)
            print(f"  Aligned verso: {warped_name}")
        except Exception as e:
            import traceback
            print(f"  Warp failed: {e}")
            traceback.print_exc()

    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"✓ Manifest updated: {mpath}")
    print(f"  Aligned {n_aligned} pair(s) this run, skipped {n_skipped} already-aligned.")
    print(f"  Check *{DEBUG_SUFFIX} — blue=recto  green=verso  cyan=overlap.")
    print(f"  Good pairs: lots of cyan, low overlap score (<0.2).")
    print(f"  Sanity check: open aligned/<name>_aligned.png on top of the recto")
    print(f"  in any image editor — they must overlap exactly like the debug PNG.")


def _paste_mask_rgba(canvas: np.ndarray, img: np.ndarray, ox: int, oy: int):
    """Paste RGBA image onto RGBA canvas at offset (ox, oy), clamped."""
    cH, cW = canvas.shape[:2]
    mH, mW = img.shape[:2]
    x0 = max(0, ox);  x1 = min(cW, ox + mW)
    y0 = max(0, oy);  y1 = min(cH, oy + mH)
    sx0 = x0 - ox;    sx1 = sx0 + (x1 - x0)
    sy0 = y0 - oy;    sy1 = sy0 + (y1 - y0)
    if x1 > x0 and y1 > y0:
        canvas[y0:y1, x0:x1] = img[sy0:sy1, sx0:sx1]


def _paste_mask(canvas: np.ndarray, mask: np.ndarray, ox: int, oy: int):
    """Paste mask onto canvas at offset (ox, oy), clamped to canvas bounds."""
    cH, cW = canvas.shape
    mH, mW = mask.shape
    x0 = max(0, ox);  x1 = min(cW, ox + mW)
    y0 = max(0, oy);  y1 = min(cH, oy + mH)
    sx0 = x0 - ox;    sx1 = sx0 + (x1 - x0)
    sy0 = y0 - oy;    sy1 = sy0 + (y1 - y0)
    if x1 > x0 and y1 > y0:
        canvas[y0:y1, x0:x1] = mask[sy0:sy1, sx0:sx1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--force", action="store_true",
                        help="re-align every pair, even ones already aligned")
    parser.add_argument("--flip-axis", choices=["h", "v", "auto"], default="h",
                        help="verso mirror axis. 'h'/'v' = one fixed axis for "
                             "the whole batch (recommended — matches the capture "
                             "rig). 'auto' = pick h or v per pair by ICP. Never "
                             "uses rotations, which invert the face.")
    args = parser.parse_args()
    process_manifest(args.manifest, force=args.force, flip_axis=args.flip_axis)