"""
maq_blender_import.py  v8 — single double-sided foldable plane
==============================================================
ONE mesh per pair (not two stacked planes), so it folds like real paper.

  • Front face  -> recto texture
  • Back face   -> aligned verso texture (registered to recto)
  • Switched in-shader by Geometry > Backfacing, so a point P on the sheet
    shows recto(P) from the front and verso(P) from the back.
  • Plane is built as a subdivided grid so you can crease / bend it.

Because the verso PNG was warped to overlap the recto, both textures use the
SAME UVs. Cycles' natural backface mirroring reproduces "flip the sheet over",
so the verso reads correctly from behind and stays registered through folds.

Cycles: materials are double-sided automatically, no backface culling to worry
about. The blend_method / alpha_threshold lines are EEVEE-only and omitted.

Collection: MAQ_Sheets — one object per pair, named after the recto.
"""

import bpy
import json
from pathlib import Path

MANIFEST_PATH = r"C:\Users\iconem\Desktop\MAQ_ImportTest\islands_manifest.json"

SCALE_FACTOR = 1.0
GRID_COLS    = 4
GRID_SPACING = 0.25

# Mesh subdivisions per sheet. 0 = single flat quad (not foldable).
# Bump this up so you can crease/bend the paper (e.g. 24 -> 24x24 grid).
SUBDIVISIONS = 24

COLL_SHEETS = "MAQ_Sheets"


def get_or_create_collection(name, parent=None):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    c = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(c)
    return c


def make_grid_plane(name, w, h, z, nx, ny):
    """Build a flat (w x h) grid centered at origin, nx*ny quads, with UVs.

    nx/ny are subdivisions per axis (number of quads along each axis).
    A single quad is nx=ny=1.
    """
    nx = max(1, nx)
    ny = max(1, ny)
    hw, hh = w / 2.0, h / 2.0

    verts = []
    for j in range(ny + 1):
        for i in range(nx + 1):
            x = -hw + (i / nx) * w
            y = -hh + (j / ny) * h
            verts.append((x, y, 0.0))

    def vid(i, j):
        return j * (nx + 1) + i

    faces = []
    for j in range(ny):
        for i in range(nx):
            faces.append((vid(i, j), vid(i + 1, j),
                          vid(i + 1, j + 1), vid(i, j + 1)))

    mesh = bpy.data.meshes.new(name)
    obj  = bpy.data.objects.new(name, mesh)
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    uv = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        vx, vy, _ = mesh.vertices[loop.vertex_index].co
        u = (vx + hw) / w
        v = (vy + hh) / h
        uv.data[loop.index].uv = (u, v)

    obj.location.z = z
    return obj


def make_double_sided_material(name, img_recto, img_verso):
    """Recto on front faces, verso on back faces, switched by Backfacing."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    mat.use_backface_culling = False  # show both sides in viewport solid mode

    nt    = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial"); out.location = (700, 0)

    geo = nodes.new("ShaderNodeNewGeometry");    geo.location = (-700, 250)

    tex_r = nodes.new("ShaderNodeTexImage"); tex_r.location = (-450,  150)
    tex_r.image = img_recto
    tex_v = nodes.new("ShaderNodeTexImage"); tex_v.location = (-450, -250)
    tex_v.image = img_verso

    bsdf_r = nodes.new("ShaderNodeBsdfPrincipled"); bsdf_r.location = (0,  150)
    bsdf_v = nodes.new("ShaderNodeBsdfPrincipled"); bsdf_v.location = (0, -250)
    for b in (bsdf_r, bsdf_v):
        try:
            b.inputs["Roughness"].default_value = 1.0
            b.inputs["Specular IOR Level"].default_value = 0.0
        except Exception:
            pass

    mix = nodes.new("ShaderNodeMixShader"); mix.location = (450, 0)

    # tex -> bsdf (color + alpha)
    links.new(tex_r.outputs["Color"], bsdf_r.inputs["Base Color"])
    links.new(tex_r.outputs["Alpha"], bsdf_r.inputs["Alpha"])
    links.new(tex_v.outputs["Color"], bsdf_v.inputs["Base Color"])
    links.new(tex_v.outputs["Alpha"], bsdf_v.inputs["Alpha"])

    # Backfacing = 0 on front (-> recto), 1 on back (-> verso)
    links.new(geo.outputs["Backfacing"], mix.inputs["Fac"])
    links.new(bsdf_r.outputs["BSDF"], mix.inputs[1])  # Fac=0
    links.new(bsdf_v.outputs["BSDF"], mix.inputs[2])  # Fac=1
    links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def link_to(obj, coll):
    if obj.name not in coll.objects:
        coll.objects.link(obj)
    if obj.name in bpy.context.scene.collection.objects:
        bpy.context.scene.collection.objects.unlink(obj)


def import_islands(manifest_path):
    mpath  = Path(manifest_path)
    folder = mpath.parent

    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)

    by_name = {e["filename"]: e for e in manifest}

    max_px = max(
        (max(e["width_px"], e["height_px"]) for e in manifest if e.get("paired_with")),
        default=1000
    )
    px_per_unit = max_px / SCALE_FACTOR

    coll = get_or_create_collection(COLL_SHEETS)

    processed = set()
    pair_idx  = 0

    for entry in manifest:
        fname   = entry["filename"]
        partner = entry.get("paired_with")
        if entry.get("ignore"):          # ArUco / colour chart / ID card
            continue
        if not partner or fname in processed:
            continue
        if entry.get("side") != "recto":
            continue

        verso_entry = by_name.get(partner)
        if not verso_entry:
            continue

        recto_path  = folder / fname
        warped_name = entry.get("verso_aligned_file", "")
        warped_path = folder / warped_name if warped_name else None

        if not recto_path.exists():
            print(f"  SKIP missing recto: {fname}")
            continue
        if not warped_path or not warped_path.exists():
            print(f"  SKIP missing aligned verso: {warped_name}")
            continue

        img_r = bpy.data.images.load(str(recto_path))
        img_r.alpha_mode = "STRAIGHT"
        img_v = bpy.data.images.load(str(warped_path))
        img_v.alpha_mode = "STRAIGHT"

        # Plane size from recto dimensions (verso is registered to it)
        pw = entry["width_px"]  / px_per_unit
        ph = entry["height_px"] / px_per_unit

        col = pair_idx % GRID_COLS
        row = pair_idx // GRID_COLS
        gx  = col * (SCALE_FACTOR + GRID_SPACING)
        gy  = -row * (SCALE_FACTOR + GRID_SPACING)

        name = "S_" + fname.replace(".png", "")
        obj  = make_grid_plane(name, pw, ph, 0.0, SUBDIVISIONS, SUBDIVISIONS)
        obj.location.x = gx
        obj.location.y = gy
        obj.data.materials.append(
            make_double_sided_material(name, img_r, img_v)
        )
        link_to(obj, coll)

        processed.add(fname)
        processed.add(partner)
        pair_idx += 1
        print(f"  ✓ {pair_idx:03d}  {name}")

    print(f"\n✓ {pair_idx} double-sided sheets imported into '{COLL_SHEETS}'.")
    print(f"  Front = recto, back = verso (rotate view 180° to check the back).")
    print(f"  Grid is {SUBDIVISIONS}x{SUBDIVISIONS} — ready to crease and fold.")

    import mathutils
    for area in bpy.context.screen.areas:
        if area.type != "VIEW_3D": continue
        for space in area.spaces:
            if space.type != "VIEW_3D": continue
            space.region_3d.view_perspective = "ORTHO"
            space.region_3d.view_rotation = mathutils.Quaternion(
                (0.7071068, 0.7071068, 0.0, 0.0))
            space.shading.type = "MATERIAL"
            break
        break


# ── N-Panel ───────────────────────────────────────────────────────────────────

class MAQ_OT_Import(bpy.types.Operator):
    bl_idname = "maq.import"; bl_label = "Import from Manifest"
    bl_options = {"REGISTER", "UNDO"}
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}
    def execute(self, context):
        import_islands(self.filepath)
        return {"FINISHED"}


class MAQ_PT_Panel(bpy.types.Panel):
    bl_label = "MAQ Tools"; bl_idname = "MAQ_PT_panel"
    bl_space_type = "VIEW_3D"; bl_region_type = "UI"; bl_category = "MAQ"

    def draw(self, context):
        layout = self.layout
        layout.operator("maq.import", icon="FILE_FOLDER")
        layout.label(text=f"Subdivisions: {SUBDIVISIONS} (edit script)")


classes = [MAQ_OT_Import, MAQ_PT_Panel]

def register():
    for cls in classes: bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes): bpy.utils.unregister_class(cls)

if __name__ == "__main__":
    register()
    import_islands(MANIFEST_PATH)