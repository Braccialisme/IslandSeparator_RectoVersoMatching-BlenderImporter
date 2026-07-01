"""
maq_extract_contours.py
=======================
Adds a simplified vector contour (external outline + interior holes) to each
RECTO entry in the manifest, so the Blender contour importer can build a mesh
that fits the island shape. Blender has no OpenCV, so we precompute here.

Run in the same environment as the other tools:
    uv run maq_extract_contours.py --manifest path/to/islands_manifest.json

Adds one field per recto entry:  "contour_px": {"size":[W,H], "external":[[x,y]…], "holes":[[[x,y]…]…]}
It only ADDS a field — nothing else in the manifest is changed.
"""

import cv2
import json
import argparse
from pathlib import Path

DEFAULT_MANIFEST = r"C:\Users\iconem\Desktop\MAQ_ImportTest\islands_manifest.json"

EPSILON_PX        = 1.5     # contour simplification tolerance (higher = simpler outline)
MIN_HOLE_AREA_FRAC = 0.002  # ignore holes smaller than this fraction of the piece area


def extract_contour_px(img_path: Path, epsilon_px: float, min_hole_frac: float):
    img = cv2.imread(str(img_path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(img_path)
    H, W = img.shape[:2]

    if img.ndim == 3 and img.shape[2] == 4:
        alpha = img[:, :, 3]
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        _, alpha = cv2.threshold(gray, 10, 255, cv2.THRESH_BINARY)

    _, binary = cv2.threshold(alpha, 10, 255, cv2.THRESH_BINARY)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, k)

    # RETR_CCOMP: top-level = outer boundaries, second level = holes
    contours, hierarchy = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise ValueError("no contour found")
    hierarchy = hierarchy[0]

    # Largest top-level contour is the piece outline
    ext_idx = max((i for i in range(len(contours)) if hierarchy[i][3] == -1),
                  key=lambda i: cv2.contourArea(contours[i]))
    ext_area = cv2.contourArea(contours[ext_idx])

    def simp(c):
        return cv2.approxPolyDP(c, epsilon_px, True).reshape(-1, 2)

    external = simp(contours[ext_idx])
    holes = []
    for i in range(len(contours)):
        if hierarchy[i][3] == ext_idx and cv2.contourArea(contours[i]) >= min_hole_frac * ext_area:
            holes.append(simp(contours[i]))

    return {
        "size": [int(W), int(H)],
        "external": [[int(x), int(y)] for x, y in external],
        "holes": [[[int(x), int(y)] for x, y in h] for h in holes],
    }


def run(manifest_path, epsilon_px, min_hole_frac):
    mpath = Path(manifest_path)
    folder = mpath.parent
    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)

    rectos = [e for e in manifest if e.get("side") == "recto" and e.get("paired_with")]
    if not rectos:
        print("No paired recto entries found — pair the islands first.")
        return

    print(f"Extracting contours for {len(rectos)} recto pieces…")
    done = 0
    for e in rectos:
        try:
            e["contour_px"] = extract_contour_px(folder / e["filename"], epsilon_px, min_hole_frac)
            nh = len(e["contour_px"]["holes"])
            ne = len(e["contour_px"]["external"])
            print(f"  ✓ {e['filename']}  ({ne} pts, {nh} hole(s))")
            done += 1
        except Exception as ex:
            print(f"  ✗ {e['filename']}: {ex}")

    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"\n✓ Added contour_px to {done} entries in {mpath.name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--epsilon", type=float, default=EPSILON_PX,
                    help="outline simplification in px (higher = simpler)")
    ap.add_argument("--min-hole", type=float, default=MIN_HOLE_AREA_FRAC,
                    help="ignore holes below this fraction of piece area")
    args = ap.parse_args()
    run(args.manifest, args.epsilon, args.min_hole)
