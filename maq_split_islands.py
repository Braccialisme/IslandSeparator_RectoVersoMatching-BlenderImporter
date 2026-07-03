"""
maq_split_islands.py
====================
Step 1 of the MAQ recto/verso pipeline.

Reads a folder of alpha-channel PNGs (output of the détourage pipeline),
detects distinct "islands" (separate floating pieces) via contour analysis,
crops each island tight with a small padding, and saves:
  - output folder  → individual island PNGs (RGBA)
  - islands_manifest.json → metadata for Blender import

Usage:
    python maq_split_islands.py --input "path/to/rectified_det_pngs" --output "path/to/islands_out"

Or just set INPUT_FOLDER / OUTPUT_FOLDER below and run directly.
"""

import cv2
import numpy as np
import json
import os
import argparse
from pathlib import Path

# ── CONFIG (override via CLI args or edit here) ──────────────────────────────
INPUT_FOLDER  = r"H:\France\OperaParis_MaquettesDecors\2026-02\01-Data\Images_Originals\Maquettes\Models\BMO_MAQ_404_Wagner_Crepuscule_des_dieux_1908\output_det"
OUTPUT_FOLDER = r"H:\France\OperaParis_MaquettesDecors\2026-02\01-Data\Images_Variants_JPG\Models\BMO_MAQ_404_Wagner_Crepuscule_des_dieux_1908"

# Islands smaller than this fraction of the total image area are ignored (noise)
MIN_ISLAND_AREA_RATIO = 0.001   # 0.1% of image area
# Padding around each crop (pixels)
CROP_PADDING = 20
# Auto-tag ArUco markers / ID cards (always on) and colour checkers (this flag)
# so they're skipped by autopair + Blender. Set False to keep colour charts.
DROP_CHARTS = True
# ─────────────────────────────────────────────────────────────────────────────


def imread_unicode(path, flags=cv2.IMREAD_UNCHANGED):
    """cv2.imread replacement that handles unicode/accented paths on Windows."""
    try:
        with open(str(path), 'rb') as f:
            data = np.frombuffer(f.read(), dtype=np.uint8)
        return cv2.imdecode(data, flags)
    except Exception:
        return None


def imwrite_unicode(path, img):
    """cv2.imwrite replacement that handles unicode/accented paths on Windows."""
    ext = Path(path).suffix.lower()
    _, buf = cv2.imencode(ext, img)
    with open(str(path), 'wb') as f:
        f.write(buf.tobytes())


# ── Junk classification ──────────────────────────────────────────────────────
# Maquette pieces are torn paper: irregular outline, concavities, colourful.
# ArUco markers / colour checker / ID card are clean rectangles or squares that
# are neutral (markers, card) or a colour grid on a grey card (checker). We tag
# those so autopair and the Blender import can skip them. NON-DESTRUCTIVE: the
# crop is still written; we only add "kind"/"ignore" to the manifest entry.

MARKER_COLOURFULNESS = 16.0   # below this = near-neutral (grey/black/white)


def _colourfulness(bgr, alpha):
    """Hasler–Süsstrunk colourfulness inside the alpha mask."""
    m = alpha > 10
    if m.sum() < 20:
        return 0.0
    b = bgr[:, :, 0].astype(np.float32)[m]
    g = bgr[:, :, 1].astype(np.float32)[m]
    r = bgr[:, :, 2].astype(np.float32)[m]
    rg = r - g
    yb = 0.5 * (r + g) - b
    return float(np.sqrt(rg.std()**2 + yb.std()**2) +
                0.3 * np.sqrt(rg.mean()**2 + yb.mean()**2))


def _neutral_fractions(bgr, alpha):
    """(white_frac, lowsat_frac) inside the mask."""
    m = alpha > 10
    if m.sum() < 20:
        return 0.0, 0.0
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    s = hsv[:, :, 1][m].astype(np.float32)
    v = hsv[:, :, 2][m].astype(np.float32)
    white  = float(((s < 40) & (v > 170)).mean())
    lowsat = float((s < 40).mean())
    return white, lowsat


def classify_island(crop_rgba, contour, bbox, drop_charts=True):
    """Return (kind, ignore). kind in {piece, marker, card, colorchart}."""
    x, y, w, h = bbox
    area = cv2.contourArea(contour)
    extent = area / max(1, w * h)
    hull_area = cv2.contourArea(cv2.convexHull(contour))
    solidity = area / hull_area if hull_area > 0 else 0.0
    peri = cv2.arcLength(contour, True)
    n_corners = len(cv2.approxPolyDP(contour, 0.02 * peri, True)) if peri > 0 else 99
    ar = (w / h) if h else 0.0
    ar = max(ar, 1.0 / ar) if ar > 0 else 99.0     # normalise to >= 1

    bgr, alpha = crop_rgba[:, :, :3], crop_rgba[:, :, 3]
    col = _colourfulness(bgr, alpha)
    white, lowsat = _neutral_fractions(bgr, alpha)

    # A clean rectangle/quad: fills its bbox, convex, ~4 corners.
    rectangular = extent > 0.78 and solidity > 0.88 and n_corners <= 6

    if rectangular and 0.80 <= ar <= 1.25 and col < MARKER_COLOURFULNESS:
        return "marker", True                       # square + neutral = ArUco
    if rectangular and white > 0.55 and col < MARKER_COLOURFULNESS:
        return "card", True                         # rectangle + mostly white = label
    if drop_charts and rectangular and 1.15 <= ar <= 2.3 \
            and col >= MARKER_COLOURFULNESS and lowsat > 0.30:
        return "colorchart", True                   # colour grid + grey card
    return "piece", False


def find_islands(alpha: np.ndarray, min_area: int) -> list:
    """
    Given an alpha channel (H×W uint8), find distinct connected regions.
    Returns list of dicts: {contour, bbox: (x,y,w,h), area}
    """
    # Threshold: anything with alpha > 10 is content
    _, binary = cv2.threshold(alpha, 10, 255, cv2.THRESH_BINARY)

    # Morphological close to bridge tiny gaps within one piece
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    islands = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < min_area:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        islands.append({"contour": cnt, "bbox": (x, y, w, h), "area": float(area)})

    # Sort largest first
    islands.sort(key=lambda i: i["area"], reverse=True)
    return islands


def crop_island(img_rgba: np.ndarray, bbox: tuple, padding: int, img_shape: tuple) -> np.ndarray:
    """Crop a tight region from RGBA image with padding, clamped to image bounds."""
    H, W = img_shape[:2]
    x, y, w, h = bbox
    x1 = max(0, x - padding)
    y1 = max(0, y - padding)
    x2 = min(W, x + w + padding)
    y2 = min(H, y + h + padding)
    return img_rgba[y1:y2, x1:x2].copy()


def process_folder(input_folder: str, output_folder: str):
    input_path  = Path(input_folder)
    output_path = Path(output_folder)
    output_path.mkdir(parents=True, exist_ok=True)

    extensions = {".png", ".PNG"}
    source_files = sorted([f for f in input_path.iterdir() if f.suffix in extensions])

    if not source_files:
        print(f"No PNG files found in {input_folder}")
        return

    manifest = []

    for src_file in source_files:
        print(f"\nProcessing: {src_file.name}")

        img = imread_unicode(src_file, cv2.IMREAD_UNCHANGED)

        if img is None:
            print(f"  !! Could not read {src_file.name}, skipping")
            continue

        # Ensure RGBA
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
            alpha = np.ones((img.shape[0], img.shape[1]), dtype=np.uint8) * 255
        elif img.shape[2] == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
            alpha = np.ones((img.shape[0], img.shape[1]), dtype=np.uint8) * 255
            print(f"  No alpha channel — treating as single island")
        else:
            alpha = img[:, :, 3]

        H, W = img.shape[:2]
        total_area = H * W
        min_area = total_area * MIN_ISLAND_AREA_RATIO

        islands = find_islands(alpha, min_area)
        print(f"  Found {len(islands)} island(s)")

        for idx, island in enumerate(islands):
            crop = crop_island(img, island["bbox"], CROP_PADDING, img.shape)

            out_name = f"{src_file.stem}_island_{idx:02d}.png"
            out_path = output_path / out_name

            # Unicode-safe write (crop is always saved — tagging is non-destructive)
            imwrite_unicode(out_path, crop)

            crop_h, crop_w = crop.shape[:2]

            x, y, w, h = island["bbox"]
            x1 = max(0, x - CROP_PADDING)
            y1 = max(0, y - CROP_PADDING)

            kind, ignore = classify_island(crop, island["contour"], island["bbox"],
                                           drop_charts=DROP_CHARTS)

            manifest.append({
                "filename":           out_name,
                "source_file":        src_file.name,
                "island_index":       idx,
                "width_px":           crop_w,
                "height_px":          crop_h,
                "crop_x":             x1,
                "crop_y":             y1,
                "source_width_px":    W,
                "source_height_px":   H,
                "plane_w":            crop_w / max(crop_w, crop_h),
                "plane_h":            crop_h / max(crop_w, crop_h),
                "aspect_ratio":       crop_w / crop_h,
                "kind":               kind,      # piece | marker | card | colorchart
                "ignore":             ignore,    # True = skip in autopair & Blender
                "paired_with":        None,
                "side":               None,
            })
            flag = "" if kind == "piece" else f"  ⟂ {kind} (ignored)"
            print(f"  → Saved {out_name}  ({crop_w}×{crop_h}px){flag}")

    manifest_path = output_path / "islands_manifest.json"
    with open(str(manifest_path), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    pieces  = [e for e in manifest if not e.get("ignore")]
    ignored = [e for e in manifest if e.get("ignore")]
    print(f"\n✓ Done. {len(manifest)} islands exported "
          f"({len(pieces)} pieces, {len(ignored)} tagged as junk).")
    if ignored:
        from collections import Counter
        counts = Counter(e["kind"] for e in ignored)
        print("  Tagged junk (skipped by autopair + Blender, files still on disk):")
        for k, n in counts.items():
            print(f"    {n:2d} × {k}")
        print("  → wrong call? re-run with --keep-all (or --keep-charts) to keep them.")
    print(f"  Islands folder : {output_path}")
    print(f"  Manifest       : {manifest_path}")
    print(f"\nNext step: run maq_pair_rv.py to assign recto/verso pairs,")
    print(f"then run the Blender import script.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Split détouré PNGs into individual islands")
    parser.add_argument("--input",  default=INPUT_FOLDER,  help="Folder with rectified+détouré PNGs")
    parser.add_argument("--output", default=OUTPUT_FOLDER, help="Output folder for island crops + manifest")
    parser.add_argument("--keep-all", action="store_true",
                        help="Don't tag any island as junk (markers/cards/charts all kept)")
    parser.add_argument("--keep-charts", action="store_true",
                        help="Keep colour checkers (still tags markers + ID cards)")
    args = parser.parse_args()
    if args.keep_all:
        # monkey-tag nothing: force classifier to return piece for everything
        classify_island = lambda *a, **k: ("piece", False)  # noqa: E731
        globals()["classify_island"] = classify_island
    DROP_CHARTS = not args.keep_charts
    process_folder(args.input, args.output)