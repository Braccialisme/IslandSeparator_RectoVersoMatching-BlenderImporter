import cv2
import numpy as np

RECTO  = r"C:\Users\iconem\Desktop\MAQ_ImportTest\20260210_0002_rectified_det_island_00.png"
VERSO  = r"C:\Users\iconem\Desktop\MAQ_ImportTest\20260210_0003_rectified_det_island_00_aligned.png"

def centroid(path):
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    alpha = img[:,:,3]
    _, binary = cv2.threshold(alpha, 10, 255, cv2.THRESH_BINARY)
    M = cv2.moments(binary)
    return M["m10"]/M["m00"], M["m01"]/M["m00"]

def size(path):
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    return img.shape[1], img.shape[0]

rc = centroid(RECTO)
vc = centroid(VERSO)
rs = size(RECTO)
vs = size(VERSO)

print(f"Recto  size:     {rs[0]} x {rs[1]}")
print(f"Verso  size:     {vs[0]} x {vs[1]}")
print(f"Recto  centroid: {rc[0]:.1f}, {rc[1]:.1f}")
print(f"Verso  centroid: {vc[0]:.1f}, {vc[1]:.1f}")
print(f"Delta:           {vc[0]-rc[0]:.1f}, {vc[1]-rc[1]:.1f} px")