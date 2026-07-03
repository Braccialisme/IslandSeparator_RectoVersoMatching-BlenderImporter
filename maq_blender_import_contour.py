"""
maq_blender_import_contour.py  v1 — contour-fitted foldable mesh
================================================================
Like maq_blender_import.py, but each pair is a mesh that FITS the island
outline (with holes) instead of a rectangle. Real torn edges = clean
selection, edge-to-edge assembly, and faithful thickness if you Solidify.

Requires contours precomputed by maq_extract_contours.py (Blender has no
OpenCV). Run that first, then run this inside Blender.

  • Front face → recto, back face → registered verso, via Geometry > Backfacing
  • Same double-sided material as the quad importer
  • Mesh is triangulated from the outline, then subdivided for fold density

Collection: MAQ_Sheets_Contour
"""

import bpy
import bmesh
import json
from pathlib import Path
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

MANIFEST_PATH = r"C:\Users\iconem\Desktop\MAQ_ImportTest\islands_manifest.json"

SCALE_FACTOR = 1.0
GRID_COLS    = 4
GRID_SPACING = 0.25
SUBDIVISIONS = 2          # bmesh subdivision passes for fold density (0 = boundary only)

COLL = "MAQ_Sheets_Contour"


def get_or_create_collection(name):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def build_contour_mesh(name, contour, px_per_unit, subdiv):
    """Triangulated mesh fitting the outline (with holes), UVs from pixel coords."""
    W, H = contour["size"]
    loops_px = [contour["external"]] + contour.get("holes", [])
    if len(contour["external"]) < 3:
        raise ValueError("degenerate outline")

    # tessellate_polygon indexes into the loops concatenated in order
    vec_loops = [[Vector((float(x), float(y))) for x, y in loop] for loop in loops_px]
    tris = tessellate_polygon(vec_loops)
    if not tris:
        raise ValueError("tessellation produced no faces")

    flat = [pt for loop in loops_px for pt in loop]
    verts, uvs = [], []
    for (x, y) in flat:
        wx = (x - W / 2.0) / px_per_unit
        wy = -(y - H / 2.0) / px_per_unit       # flip image-Y (down) to Blender-Y (up)
        verts.append((wx, wy, 0.0))
        uvs.append((x / W, 1.0 - y / H))
    faces = [tuple(t) for t in tris]

    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    uvlayer = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        uvlayer.data[loop.index].uv = uvs[loop.vertex_index]

    # Normals + fold density via bmesh
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if sum(f.normal.z for f in bm.faces) < 0:        # make the front face +Z (recto side)
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    if subdiv > 0:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=subdiv, use_grid_fill=True)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return obj


def make_double_sided_material(name, img_recto, img_verso):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    mat.use_backface_culling = False
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial"); out.location = (700, 0)
    geo = nodes.new("ShaderNodeNewGeometry");    geo.location = (-700, 250)
    tex_r = nodes.new("ShaderNodeTexImage"); tex_r.location = (-450, 150); tex_r.image = img_recto
    tex_v = nodes.new("ShaderNodeTexImage"); tex_v.location = (-450, -250); tex_v.image = img_verso
    bsdf_r = nodes.new("ShaderNodeBsdfPrincipled"); bsdf_r.location = (0, 150)
    bsdf_v = nodes.new("ShaderNodeBsdfPrincipled"); bsdf_v.location = (0, -250)
    for b in (bsdf_r, bsdf_v):
        try:
            b.inputs["Roughness"].default_value = 1.0
            b.inputs["Specular IOR Level"].default_value = 0.0
        except Exception:
            pass
    mix = nodes.new("ShaderNodeMixShader"); mix.location = (450, 0)

    links.new(tex_r.outputs["Color"], bsdf_r.inputs["Base Color"])
    links.new(tex_r.outputs["Alpha"], bsdf_r.inputs["Alpha"])
    links.new(tex_v.outputs["Color"], bsdf_v.inputs["Base Color"])
    links.new(tex_v.outputs["Alpha"], bsdf_v.inputs["Alpha"])
    links.new(geo.outputs["Backfacing"], mix.inputs["Fac"])
    links.new(bsdf_r.outputs["BSDF"], mix.inputs[1])
    links.new(bsdf_v.outputs["BSDF"], mix.inputs[2])
    links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def import_islands(manifest_path):
    mpath = Path(manifest_path)
    folder = mpath.parent
    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)
    by_name = {e["filename"]: e for e in manifest}

    max_px = max((max(e["width_px"], e["height_px"]) for e in manifest if e.get("paired_with")),
                 default=1000)
    px_per_unit = max_px / SCALE_FACTOR

    coll = get_or_create_collection(COLL)
    processed, pair_idx = set(), 0

    for entry in manifest:
        fname = entry["filename"]
        partner = entry.get("paired_with")
        if entry.get("ignore"):          # ArUco / colour chart / ID card
            continue
        if not partner or fname in processed or entry.get("side") != "recto":
            continue
        verso_entry = by_name.get(partner)
        if not verso_entry:
            continue

        contour = entry.get("contour_px")
        if not contour:
            print(f"  SKIP {fname}: no contour_px — run maq_extract_contours.py first")
            continue

        recto_path = folder / fname
        warped = entry.get("verso_aligned_file", "")
        warped_path = folder / warped if warped else None
        if not recto_path.exists() or not warped_path or not warped_path.exists():
            print(f"  SKIP {fname}: missing recto or aligned verso image")
            continue

        img_r = bpy.data.images.load(str(recto_path)); img_r.alpha_mode = "STRAIGHT"
        img_v = bpy.data.images.load(str(warped_path)); img_v.alpha_mode = "STRAIGHT"

        name = "C_" + fname.replace(".png", "")
        try:
            obj = build_contour_mesh(name, contour, px_per_unit, SUBDIVISIONS)
        except Exception as ex:
            print(f"  SKIP {fname}: mesh build failed ({ex})")
            continue

        col, row = pair_idx % GRID_COLS, pair_idx // GRID_COLS
        obj.location.x = col * (SCALE_FACTOR + GRID_SPACING)
        obj.location.y = -row * (SCALE_FACTOR + GRID_SPACING)
        obj.data.materials.append(make_double_sided_material(name, img_r, img_v))

        coll.objects.link(obj)
        if obj.name in bpy.context.scene.collection.objects:
            bpy.context.scene.collection.objects.unlink(obj)

        processed.add(fname); processed.add(partner); pair_idx += 1
        print(f"  ✓ {pair_idx:03d}  {name}")

    print(f"\n✓ {pair_idx} contour sheets imported into '{COLL}'.")
    print("  Front = recto, back = verso. Solidify for faithful (torn-edge) thickness.")


class MAQ_OT_ImportContour(bpy.types.Operator):
    bl_idname = "maq.import_contour"; bl_label = "Import Contour Meshes"
    bl_options = {"REGISTER", "UNDO"}
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}
    def execute(self, context):
        import_islands(self.filepath)
        return {"FINISHED"}


class MAQ_PT_ContourPanel(bpy.types.Panel):
    bl_label = "MAQ Contour"; bl_idname = "MAQ_PT_contour_panel"
    bl_space_type = "VIEW_3D"; bl_region_type = "UI"; bl_category = "MAQ"
    def draw(self, context):
        self.layout.operator("maq.import_contour", icon="MESH_DATA")
        self.layout.label(text=f"Subdivisions: {SUBDIVISIONS} (edit script)")


classes = [MAQ_OT_ImportContour, MAQ_PT_ContourPanel]

def register():
    for c in classes: bpy.utils.register_class(c)

def unregister():
    for c in reversed(classes): bpy.utils.unregister_class(c)

if __name__ == "__main__":
    register()
    import_islands(MANIFEST_PATH)