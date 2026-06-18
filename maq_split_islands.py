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

            # Unicode-safe write
            imwrite_unicode(out_path, crop)

            crop_h, crop_w = crop.shape[:2]

            x, y, w, h = island["bbox"]
            x1 = max(0, x - CROP_PADDING)
            y1 = max(0, y - CROP_PADDING)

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
                "paired_with":        None,
                "side":               None,
            })
            print(f"  → Saved {out_name}  ({crop_w}×{crop_h}px)")

    manifest_path = output_path / "islands_manifest.json"
    with open(str(manifest_path), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"\n✓ Done. {len(manifest)} islands exported.")
    print(f"  Islands folder : {output_path}")
    print(f"  Manifest       : {manifest_path}")
    print(f"\nNext step: run maq_pair_rv.py to assign recto/verso pairs,")
    print(f"then run the Blender import script.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Split détouré PNGs into individual islands")
    parser.add_argument("--input",  default=INPUT_FOLDER,  help="Folder with rectified+détouré PNGs")
    parser.add_argument("--output", default=OUTPUT_FOLDER, help="Output folder for island crops + manifest")
    args = parser.parse_args()
    process_folder(args.input, args.output)