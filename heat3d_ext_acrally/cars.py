"""
Assetto Corsa Rally cars, from the user's own install: a car file for the
3DHeat viewer with every car in its own shape at its true size.

A car is a Blueprint (`Data/Vehicles/<Folder>/BC_<Car>`) whose components
draw it: the deformable body panels as skeletal meshes
(`Vehicles/<Group>/<Car>/Deformable/SK_Body`, `SK_Door_FL`, `SK_Hood`, ...),
the outer windows as static meshes (`Static/SM_ExtWindow_*`), and per wheel a
tyre, a rim and a brake disc shared between cars (`VehiclesShared/Tires/...`,
`Rims/...`, `Discs/...`), hung on the sockets of the suspension's skeletal
mesh (`Animated/SK_Suspension`: bones `EXT_FL_Tire` ... or, without them,
`Bone_FL_Bearing` ...). The panels share the car's own space - centimetres,
Z up, the car's nose along +Y and its left side along +X - so they are drawn
where they are; the wheels go where the suspension's reference pose puts
those bones, the right-hand ones turned round.

Only the finest level of detail of a skeletal mesh is stored with it (the
coarser ones are made at run time), so a car is one level. A panel's
buffers are found by their shape (GameFiles' `scan_lods`), one section each,
so a part has one material, its kind from the part (paint, glass, a lamp,
tyre, rim). The car is written in the viewer's car axes: x right, y up from
the road, z forward, metres, about the middle of the four wheels.

The car file is made on the machine the game is on, for that machine's
viewer: the shapes are the game's, and the file is never shared.
"""

from __future__ import annotations

import gzip
import json
import re
import struct
from dataclasses import dataclass, field

import numpy as np

from . import __version__

MAGIC = b"H3DCARS2"
FORMAT_VERSION = 2
#: With textures (the default): images, UVs and the materials' maps (see `pack`).
MAGIC_V3 = b"H3DCARS3"
FORMAT_V3 = 3
WHEELS = ("FL", "FR", "RL", "RR")
#: Most vertices in one piece of a part: its triangles index them in 16 bits.
MAX_PIECE = 65_000

DEFAULT_COLOUR = {
    "paint": (0.8, 0.8, 0.8), "glass": (0.08, 0.09, 0.11), "light": (0.95, 0.93, 0.85), "taillight": (0.55, 0.05, 0.05),
    "tyre": (0.12, 0.12, 0.13), "rim": (0.7, 0.71, 0.74), "chrome": (0.78, 0.79, 0.82), "trim": (0.1, 0.1, 0.11),
}


def part_kind(name: str) -> str:
    """A car part's material kind, from its mesh's folder and name."""
    folder = name.lower()
    for word, kind in (("/tires/", "tyre"), ("/tyres/", "tyre"), ("/rims/", "rim"), ("/discs/", "chrome")):
        if word in folder:
            return kind
    n = folder.rsplit("/", 1)[-1]
    if "window" in n or "glass" in n:
        return "glass"
    if re.search(r"lights?_r", n) or "taillight" in n:
        return "taillight"
    if "light" in n:
        return "light"
    if "tire" in n or "tyre" in n:
        return "tyre"
    if "rim" in n:
        return "rim"
    if "disc" in n:
        return "chrome"
    return "paint"


@dataclass
class Meshes:
    """What a car's Blueprint draws it with, as `/Game/...` package names."""

    body: list[str]
    glass: list[str]
    collider: str | None
    suspension: str | None
    tyre: str | None
    rim: str | None
    disc: str | None


def blueprint_path(store_files, folder: str) -> str | None:
    """A car's Blueprint (`data/vehicles/<folder>/bc_*.uasset`), not a shared or a replay one."""
    key = f"/content/data/vehicles/{folder.lower()}/"
    found = sorted(p for p in store_files if key in p and re.search(r"/bc_[^/]+\.uasset$", p) and "/" not in p.split(key, 1)[1])
    own = [p for p in found if folder.lower()[:8] in p.rsplit("/", 1)[-1]]
    return (own or found or [None])[0]


def meshes_of(imports: list[str]) -> Meshes:
    """A Blueprint's meshes, from the packages it imports."""

    def first(pattern: str) -> str | None:
        return next((p for p in sorted(imports) if re.search(pattern, p, re.I)), None)

    # Auxiliary lamp pods are fitted for night stages only (and hang at the car's origin without their mount).
    body = sorted(p for p in imports if re.search(r"/Deformable/SK_[^/]+$", p, re.I) and "auxlight" not in p.lower())
    glass = sorted(p for p in imports if re.search(r"/Static/S[KM]_ExtWindow[^/]*$", p, re.I) and "particles" not in p.lower())
    return Meshes(
        body=body,
        glass=glass,
        collider=first(r"/DeformableCollider/SK_[^/]+$"),
        suspension=first(r"/SK_Suspension[^/]*$"),
        tyre=first(r"/VehiclesShared/Tires/[^/]+/SM_[^/]+$"),
        rim=first(r"/VehiclesShared/Rims/[^/]+/SM_(?![^/]*Coverage)[^/]+$"),
        disc=first(r"/VehiclesShared/Discs/[^/]+/SM_[^/]+$"),
    )


# ------------------------------------------------------------------ skeletons


def reference_pose(data: bytes, names: list[str]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """
    A skeletal mesh's bones in its reference pose, each bone's rotation (a quaternion, x y z w) and
    position in the mesh's space (cm): the
    reference skeleton is an array of bones `{FName, parent}` (each parent before its child) and then one
    of transforms `{rotation (4 float64, x y z w), translation (3), scale (3)}`, each relative to its parent.
    """
    for at in range(0, len(data) - 16):
        (n,) = struct.unpack_from("<i", data, at)
        if not 1 <= n <= 2000 or at + 8 + 12 * n + 80 * n > len(data):
            continue
        bones = []
        for k in range(n):
            index, number, parent = struct.unpack_from("<iIi", data, at + 4 + 12 * k)
            if not (0 <= index < len(names) and number < 1000 and -1 <= parent < k) or (k == 0) != (parent == -1):
                break
            bones.append((names[index] if number == 0 else f"{names[index]}_{number - 1}", parent))
        else:
            t = at + 4 + 12 * n
            if struct.unpack_from("<i", data, t)[0] != n:
                continue
            # A lone bone (a lamp's or a mirror's skeleton) is taken only by its name: `Root...`.
            if n == 1 and not bones[0][0].startswith("Root"):
                continue
            tr = np.frombuffer(data, "<f8", count=10 * n, offset=t + 4).reshape(n, 10)
            if not np.isfinite(tr).all():
                continue
            rot: list[np.ndarray] = []
            pos: list[np.ndarray] = []
            out: dict[str, tuple[np.ndarray, np.ndarray]] = {}
            for k, (name, parent) in enumerate(bones):
                q, x = tr[k, :4], tr[k, 4:7]
                if parent >= 0:
                    x = pos[parent] + _rotate(rot[parent], x)
                    q = _compose(rot[parent], q)
                rot.append(q)
                pos.append(x)
                out[name] = (q, x)
            return out
    return {}


def _rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    u, w = q[:3], q[3]
    t = 2 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def _compose(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The rotation `b` then `a` (as Unreal's `a * b`)."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ])


def rotation_matrix(q: np.ndarray) -> np.ndarray:
    """A quaternion (x y z w) as a matrix for row vectors: `v @ M` turns `v`."""
    x, y, z, w = q / (np.linalg.norm(q) or 1.0)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
        [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
        [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)],
    ])


def place_panel(positions: np.ndarray, own: dict, frame_bones: dict, *, directions: bool = False) -> np.ndarray:
    """
    A panel's vertices in the car's space. A panel's mesh is drawn about its own root bone (its
    skeleton's first, `Root_Hood`, say); the car's collision skin has a bone of that name where the
    panel sits on the car. Without one, the panel is already in the car's space.
    """
    if not own:
        return positions
    root = next(iter(own))
    if root not in frame_bones:
        return positions
    q0, x0 = own[root]
    q1, x1 = frame_bones[root]
    if directions:  # normals turn, and do not move
        return positions @ rotation_matrix(q0).T @ rotation_matrix(q1)
    local = (positions - x0) @ rotation_matrix(q0).T  # undo the panel's own root
    return local @ rotation_matrix(q1) + x1


def wheel_centres(bones: dict[str, tuple[np.ndarray, np.ndarray]]) -> np.ndarray | None:
    """FL, FR, RL, RR wheel centres (cm, the car's space) from the suspension's bones."""
    lower = {k.lower(): v[1] for k, v in bones.items()}
    out = []
    for w in WHEELS:
        for name in (f"ext_{w}_tire", f"ext_{w}_tyre", f"bone_{w}_bearing", f"bone_{w}_susp_axle_hub"):
            if name.lower() in lower:
                out.append(lower[name.lower()])
                break
        else:
            return None
    return np.array(out, dtype=np.float64)


# ------------------------------------------------------------------ shapes


@dataclass
class Frame:
    """The viewer's car axes in the car's space: x right, y up from the road, z forward, metres."""

    origin: np.ndarray  # cm
    right: np.ndarray  # unit, the car's space
    forward: np.ndarray

    def local(self, p: np.ndarray) -> np.ndarray:
        d = (np.asarray(p, dtype=np.float64) - self.origin) / 100.0
        return np.c_[d @ self.right, d[:, 2], d @ self.forward]

    def turn(self, n: np.ndarray) -> np.ndarray:
        """Directions (normals) the way `local` turns positions."""
        n = np.asarray(n, dtype=np.float64)
        return np.c_[n @ self.right, n[:, 2], n @ self.forward]


def frame_of(centres: np.ndarray, radii: list[float]) -> Frame | None:
    forward = (centres[0] + centres[1]) / 2 - (centres[2] + centres[3]) / 2
    left = (centres[0] + centres[2]) / 2 - (centres[1] + centres[3]) / 2
    forward[2] = left[2] = 0
    if np.linalg.norm(forward) < 50 or np.linalg.norm(left) < 50:
        return None
    ground = float(np.mean(centres[:, 2] - np.array(radii)))
    mid = (centres.max(axis=0) + centres.min(axis=0)) / 2
    return Frame(np.array([mid[0], mid[1], ground]), -left / np.linalg.norm(left), forward / np.linalg.norm(forward))


@dataclass
class Piece:
    positions: np.ndarray  # (n, 3) metres, car axes
    faces: np.ndarray  # (m, 3) into this piece
    groups: list[tuple[int, int]]  # (material, face count)
    uvs: np.ndarray | None = None  # (n, 2), glTF v (0 at the image's top)
    normals: np.ndarray | None = None  # (n, 3) unit, car axes
    livery_uvs: np.ndarray | None = None  # (n, 2), the channel the livery map is drawn with


@dataclass
class MeshIn:
    """
    One mesh of a car as read: its package name, positions (cm, the car's space), faces, and where known its
    UVs, normals and materials (`slots`: material instance per slot, `slot_of`: each face's slot).
    """

    name: str
    positions: np.ndarray
    faces: np.ndarray
    uvs: np.ndarray | None = None
    normals: np.ndarray | None = None
    slots: list = field(default_factory=list)
    slot_of: np.ndarray | None = None
    masters: dict = field(default_factory=dict)  # material instance -> its master material
    livery_uvs: np.ndarray | None = None  # the UV channel the livery map is drawn with (`carlooks.LIVERY_UV`)


def _mesh_in(m) -> MeshIn:
    return m if isinstance(m, MeshIn) else MeshIn(m[0], m[1], m[2])


@dataclass
class Part:
    name: str
    role: str  # body | wheel
    pivot: list[float]
    pieces: list[Piece]
    wheel: int | None = None

    @property
    def faces(self) -> int:
        return sum(len(p.faces) for p in self.pieces)


@dataclass
class Shape:
    parts: list[Part]
    materials: list[dict]
    wheels: list[list[float]]  # x, y, z, radius: FL, FR, RL, RR
    lights: list[list[float]]
    height: float
    length: float
    width: float


def pieces(pos: np.ndarray, tri: np.ndarray, mat: np.ndarray, uv: np.ndarray | None = None,
           nrm: np.ndarray | None = None, uv2: np.ndarray | None = None) -> list[Piece]:
    """A part's triangles, sorted by material, cut into pieces of at most `MAX_PIECE` vertices each."""
    order = np.argsort(mat, kind="stable")
    tri, mat = tri[order], mat[order]
    out: list[Piece] = []
    start = 0
    while start < len(tri):
        end = len(tri)
        if len(np.unique(tri[start:end])) > MAX_PIECE:
            lo, hi = start + 1, end
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if len(np.unique(tri[start:mid])) <= MAX_PIECE:
                    lo = mid
                else:
                    hi = mid
            end = lo if len(np.unique(tri[start:hi])) > MAX_PIECE else hi
        used, local = np.unique(tri[start:end], return_inverse=True)
        m = mat[start:end]
        runs = np.split(m, np.flatnonzero(np.diff(m)) + 1)
        out.append(Piece(pos[used], local.reshape(-1, 3).astype(np.uint32), [(int(r[0]), len(r)) for r in runs],
                         None if uv is None else uv[used], None if nrm is None else nrm[used],
                         None if uv2 is None else uv2[used]))
        start = end
    return out


def material_kind(part: str, master: str, params=None) -> str:
    """
    A face's kind from its material: the master material's family (car paint, decals, glass, lamps,
    metal ...) and, for the wheels' and lamps' meshes, the part it is on (`part_kind`).
    """
    by_part = part_kind(part)
    if by_part in ("tyre", "rim") or "/discs/" in part.lower():
        return by_part
    m = master.rsplit("/", 1)[-1].lower()
    cockpit = bool(params is not None and params.scalars.get("IsCockpit", 0.0) > 0)
    if "glass" in m:
        return "glass"
    if "lightbulb" in m or "light" in m:
        return "taillight" if by_part == "taillight" else "light"
    if "tire" in m or "tyre" in m:
        return "tyre"
    if "carpaint" in m:
        return "interior" if cockpit else "paint"
    if "decal" in m:
        return "interior" if cockpit else "decal"
    if cockpit or any(w in m for w in ("leather", "fabric", "foam", "suede", "vinyl")):
        return "interior"
    if "metal" in m and "grid" not in m:
        return "chrome"
    if any(w in m for w in ("plastic", "rubber", "grid", "radiator", "cardetails", "carbon")):
        return "trim"
    return by_part


class _Materials:
    def __init__(self, looks=None) -> None:
        self.entries: list[dict] = []
        self.index: dict = {}
        self.looks = looks

    def of(self, kind: str) -> int:
        if kind not in self.index:
            self.index[kind] = len(self.entries)
            entry = {"name": kind, "kind": kind, "colour": list(DEFAULT_COLOUR.get(kind, (0.5, 0.5, 0.52)))}
            if kind == "glass":
                entry["alpha"] = 0.45
            self.entries.append(entry)
        return self.index[kind]

    def of_instance(self, part: str, instance: str | None, master: str | None) -> int:
        """The material of faces drawn with a material instance (None: the part's kind alone)."""
        if not instance:
            return self.of(part_kind(part))
        params = self.looks.params(instance) if self.looks is not None else None
        kind = material_kind(part, master or (params.parent if params is not None else "") or "", params)
        key = (instance, kind)
        if key not in self.index:
            self.index[key] = len(self.entries)
            entry = {"name": instance.rsplit("/", 1)[-1], "kind": kind, "colour": list(DEFAULT_COLOUR.get(kind, (0.5, 0.5, 0.52))),
                     "_mi": instance, "_master": (master or (params.parent if params is not None else "") or "")}
            if kind == "glass":
                entry["alpha"] = 0.45
            self.entries.append(entry)
        return self.index[key]

    def faces_of(self, mesh: MeshIn) -> np.ndarray:
        """Each face's material index."""
        n = len(mesh.faces)
        if mesh.slots and mesh.slot_of is not None and len(mesh.slot_of) == n:
            table = np.array([self.of_instance(mesh.name, s, mesh.masters.get(s)) for s in mesh.slots] + [self.of(part_kind(mesh.name))], dtype=np.int32)
            slot = np.where((mesh.slot_of >= 0) & (mesh.slot_of < len(mesh.slots)), mesh.slot_of, len(mesh.slots))
            return table[slot]
        if mesh.slots:
            return np.full(n, self.of_instance(mesh.name, mesh.slots[0], mesh.masters.get(mesh.slots[0])), dtype=np.int32)
        return np.full(n, self.of(part_kind(mesh.name)), dtype=np.int32)


def build_shape(body: list, wheel_meshes: list, centres: np.ndarray, radius: float, *, looks=None) -> Shape | None:
    """
    A car from its body meshes (`MeshIn`, or (name, positions in the car's space, faces)) and its wheel
    meshes (each about its own centre, the axle along X, as the left wheels wear it), the four wheel
    centres and the tyre's radius (cm). With `looks` (`carlooks.Looks`), faces take their material
    instances' materials; without, each mesh is one material of its part's kind.
    """
    frame = frame_of(centres, [radius] * 4)
    if frame is None or not body:
        return None
    body = [_mesh_in(m) for m in body]
    wheel_meshes = [_mesh_in(m) for m in wheel_meshes]
    mats = _Materials(looks)

    def gather(meshes: list[MeshIn], place) -> tuple:
        pos, tri, mat, uv, nrm, uv2, base = [], [], [], [], [], [], 0
        with_uv = all(m.uvs is not None for m in meshes)
        with_uv2 = any(m.livery_uvs is not None for m in meshes)
        with_nrm = looks is not None or all(m.normals is not None for m in meshes)
        for m in meshes:
            p, n = place(m)
            local = frame.local(p)
            # Faces keep the game's winding, as in every car file: the car's axes (x right, y up, z forward)
            # are left-handed, like the game's, so front faces stay clockwise in them.
            faces = np.asarray(m.faces)
            pos.append(local)
            tri.append(faces + base)
            mat.append(mats.faces_of(m) if looks is not None else np.full(len(m.faces), mats.of(part_kind(m.name)), dtype=np.int32))
            if with_uv:
                uv.append(np.asarray(m.uvs, dtype=np.float32))
            if with_uv2:
                # A mesh without a livery channel lends its first one.
                own = m.livery_uvs if m.livery_uvs is not None else m.uvs
                uv2.append(np.asarray(own, dtype=np.float32) if own is not None else np.zeros((len(m.positions), 2), np.float32))
            if with_nrm:
                nrm.append((frame.turn(n) if n is not None else _face_normals(local, faces[:, ::-1])).astype(np.float32))
            base += len(m.positions)
        return (np.concatenate(pos), np.concatenate(tri), np.concatenate(mat),
                np.concatenate(uv) if with_uv else None, np.concatenate(nrm) if with_nrm else None,
                np.concatenate(uv2) if with_uv2 else None)

    parts = [Part("body", "body", [0.0, 0.0, 0.0], pieces(*gather(body, lambda m: (m.positions, m.normals))))]
    # The right-hand wheels are the left-hand ones turned half round about the vertical.
    turn = np.diag([-1.0, -1.0, 1.0])
    for k, w in enumerate(WHEELS):
        if not wheel_meshes:
            break
        right_side = (centres[k] - frame.origin) @ frame.right > 0

        def place(m: MeshIn, right_side=right_side, k=k):
            p = m.positions @ turn if right_side else m.positions
            n = None if m.normals is None else (m.normals @ turn if right_side else m.normals)
            return p + centres[k], n

        pivot = [round(float(v), 4) for v in frame.local(centres[k : k + 1])[0]]
        parts.append(Part(f"wheel_{w.lower()}", "wheel", pivot, pieces(*gather(wheel_meshes, place)), k))
    wheels = [[*(round(float(v), 4) for v in frame.local(centres[k : k + 1])[0]), round(radius / 100.0, 4)] for k in range(4)]
    every = np.concatenate([p.positions for part in parts for p in part.pieces])
    shape = Shape(parts, mats.entries, wheels, [], float(every[:, 1].max()), float(np.ptp(every[:, 2])), float(np.ptp(every[:, 0])))
    shape.lights = tail_lights(shape)
    return shape


def tail_lights(s: Shape) -> list[list[float]]:
    pts = []
    for part in s.parts:
        for p in part.pieces:
            at = 0
            for m, n in p.groups:
                if s.materials[m]["kind"] == "taillight":
                    pts.append(p.positions[p.faces[at : at + n].reshape(-1)])
                at += n
    if not pts:
        return []
    p = np.concatenate(pts)
    return [[round(float(v), 4) for v in side.mean(axis=0)] for side in (p[p[:, 0] < 0], p[p[:, 0] >= 0]) if len(side)]


# ------------------------------------------------------------------ reading


#: A position buffer's head: stride 12, the vertex count, element size 12, the count again.
_POSITION_HEAD = struct.Struct("<IIii")


@dataclass
class Buffers:
    positions: np.ndarray  # (n, 3) float32, cm
    faces: np.ndarray  # (m, 3)


def scan_lods(data: bytes) -> list[Buffers]:
    """
    A skeletal mesh's levels of detail, found by the shape of their buffers (as 3DHeat GameFiles does for
    Unreal 4): a position buffer is `[stride 12][n][element size 12][n]` and `12 n` bytes, and its index
    buffer is the index container ending right where it starts - `[u8 width][i32 width][i32 count]` and
    `width * count` bytes, width 2 or 4, every index inside the `n` vertices.
    """
    out: list[Buffers] = []
    at = last_end = 0
    stride = struct.pack("<I", 12)
    while True:
        at = data.find(stride, at)
        if at < 0 or at + 16 > len(data):
            return out
        s, n, size, count = _POSITION_HEAD.unpack_from(data, at)
        end = at + 16 + 12 * n
        if s == 12 and size == 12 and 3 <= n == count and end <= len(data):
            positions = np.frombuffer(data, "<f4", count=3 * n, offset=at + 16).reshape(-1, 3)
            if np.isfinite(positions).all() and float(np.abs(positions).max()) < 1e8:
                faces = _indices_before(data, last_end, at, n)
                if faces is not None:
                    out.append(Buffers(positions.astype(np.float32), faces))
                    last_end = at = end
                    continue
        at += 1


def _indices_before(data: bytes, lo: int, hi: int, vertices: int) -> np.ndarray | None:
    for width in (2, 4):
        pat = struct.pack("<i", width)
        at = hi
        while True:
            at = data.rfind(pat, lo, at)
            if at < 0:
                break
            count = struct.unpack_from("<i", data, at + 4)[0] if at + 8 <= hi else -1
            if count > 0 and count % 3 == 0 and at + 8 + width * count == hi:
                idx = np.frombuffer(data, "<u2" if width == 2 else "<u4", count=count, offset=at + 8)
                if int(idx.max()) == vertices - 1:
                    return idx.astype(np.int64).reshape(-1, 3)
    return None


def _skeletal(packages, name: str):
    path = packages.file_of(name)
    package = packages.open(path) if path else None
    if package is None:
        return None, None
    export = next((e for e in package.exports if package.class_name(e).endswith(".SkeletalMesh")), None)
    if export is None:
        return None, None
    data = package.export_data(export)
    lods = scan_lods(data)
    return (lods[0] if lods else None), (package, data)


def _static(packages, shelf, name: str):
    path = packages.file_of(name)
    mesh = shelf.get(path) if path else None
    return mesh.lods[0] if mesh is not None and mesh.lods else None


def _face_normals(positions: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Smooth vertex normals, area-weighted, for meshes that keep none the reader finds."""
    n = np.zeros(positions.shape, dtype=np.float64)
    c = positions[faces]
    f = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
    for k in range(3):
        np.add.at(n, faces[:, k], f)
    length = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(length > 1e-12, n / np.maximum(length, 1e-12), [0.0, 0.0, 1.0])


def _skeletal_look(lod, held, looks) -> tuple:
    """A skeletal panel's UVs, normals, material slots and each face's slot (see `carlooks`)."""
    from . import carlooks

    package, data = held
    n = len(lod.positions)
    at = data.find(struct.pack("<IIii", 12, n, 12, n))
    if at < 0:
        return None, None, [], None
    attrs = carlooks.skeletal_attributes(data, at + 16 + 12 * n, n)
    slots = carlooks.material_slots(package, data) if looks is not None else []
    slot_of = None
    if slots:
        count = 3 * len(lod.faces)
        starts = [data.rfind(struct.pack("<bii", w, w, count), 0, at) for w in (2, 4)]
        start = max(starts)
        sections = carlooks.skeletal_sections(data, len(lod.faces), start, len(slots)) if start > 0 else []
        if sections:
            slot_of = np.full(len(lod.faces), -1, dtype=np.int32)
            for sec in sections:
                slot_of[sec.first_face : sec.first_face + sec.faces] = sec.slot
        elif len(slots) == 1:
            slot_of = np.zeros(len(lod.faces), dtype=np.int32)
    return attrs.uvs, attrs.normals, slots, slot_of, attrs.livery


def _livery_channel(lod) -> np.ndarray | None:
    from .carlooks import LIVERY_UV

    table = getattr(lod, "channels", None)
    return table[:, LIVERY_UV, :].astype(np.float32) if table is not None and table.shape[1] > LIVERY_UV else None


def _static_look(packages, lod, name: str, looks) -> tuple:
    from . import carlooks

    slots, slot_of = [], None
    if looks is not None:
        path = packages.file_of(name)
        package = packages.open(path) if path else None
        export = next((e for e in package.exports if package.class_name(e).endswith(".StaticMesh")), None) if package else None
        if export is not None:
            slots = carlooks.material_slots(package, package.export_data(export))
        if slots and lod.sections:
            slot_of = np.full(len(lod.faces), -1, dtype=np.int32)
            for sec in lod.sections:
                start = sec.first_index // 3
                slot_of[start : start + sec.triangles] = sec.material
    return slots, slot_of


def read_car(packages, shelf, folder: str, *, looks=None) -> tuple[Shape | None, str]:
    """A car's shape from its Blueprint, or None and why not; with `looks`, its materials and UVs too."""
    bp = blueprint_path(packages.store.files, folder)
    package = packages.open(bp) if bp else None
    if package is None:
        return None, "no Blueprint"
    found = meshes_of(list(package.imported_packages))
    # Where each panel sits: the collision skin's bones, one per panel's root.
    _, held = _skeletal(packages, found.collider) if found.collider else (None, None)
    seats = reference_pose(held[1], held[0].names) if held else {}
    body: list[MeshIn] = []
    for name in found.body + found.glass:
        if "/SK_" in name:
            lod, held = _skeletal(packages, name)
            own = reference_pose(held[1], held[0].names) if held else {}
            if lod is not None:
                uvs, normals, slots, slot_of, livery = _skeletal_look(lod, held, looks) if held else (None, None, [], None, None)
                positions = place_panel(lod.positions.astype(np.float64), own, seats)
                if normals is not None:
                    normals = place_panel(normals.astype(np.float64), own, seats, directions=True)
                body.append(MeshIn(name, positions, lod.faces, uvs, normals, slots, slot_of, livery_uvs=livery))
        else:
            lod = _static(packages, shelf, name)
            if lod is not None:
                p = lod.positions.astype(np.float64)
                slots, slot_of = _static_look(packages, lod, name, looks)
                body.append(MeshIn(name, p, lod.faces, lod.uvs, None, slots, slot_of, livery_uvs=_livery_channel(lod)))
    if not body:
        return None, "no body mesh could be read"
    if found.suspension is None:
        return None, "no suspension mesh (the wheels' places)"
    _, held = _skeletal(packages, found.suspension)
    centres = wheel_centres(reference_pose(held[1], held[0].names)) if held else None
    if centres is None:
        return None, "the suspension names no wheel bones"
    wheel: list[MeshIn] = []
    radius = float(np.mean(centres[:, 2]))
    for name in (found.tyre, found.rim, found.disc):
        lod = _static(packages, shelf, name) if name else None
        if lod is None:
            continue
        p = lod.positions.astype(np.float64)
        slots, slot_of = _static_look(packages, lod, name, looks)
        wheel.append(MeshIn(name, p, lod.faces, lod.uvs, None, slots, slot_of, livery_uvs=_livery_channel(lod)))
        if name == found.tyre:
            radius = float(np.abs(p[:, 1:]).max())
    if looks is None:
        body = [MeshIn(m.name, m.positions, m.faces) for m in body]
        wheel = [MeshIn(m.name, m.positions, m.faces) for m in wheel]
    shape = build_shape(body, wheel, centres, radius, looks=looks)
    return shape, "" if shape is not None else "the wheels do not make a car's axes"


# ------------------------------------------------------------------ the file


def car_blob(s: Shape, *, textured: bool = False, second: set[int] = frozenset()) -> tuple[bytes, list[dict]]:
    """
    A car's buffers and its level as the header describes it: int16 millimetre vertices, int8 normals,
    16-bit faces and - `textured` - float32 UVs (4-aligned, `uvAt`; -1 where a piece has none) and,
    where a piece has faces of a material in `second` (drawn with `uvSet` 1), the livery's UVs
    (`uv2At`, the same layout; -1 elsewhere).
    """
    data = bytearray()

    def put(raw: bytes, align: int = 2) -> int:
        while len(data) % align:
            data.append(0)
        at = len(data)
        data.extend(raw)
        return at

    parts = []
    for part in s.parts:
        pcs = []
        for p in part.pieces:
            vertex_at = put(np.clip(np.round(p.positions * 1000), -32767, 32767).astype("<i2").tobytes())
            normal_at = -1
            if p.normals is not None and np.any(p.normals):
                normal_at = put(np.clip(np.round(p.normals * 127), -127, 127).astype("i1").tobytes())
            face_at = put(p.faces.astype("<u2").tobytes())
            piece = {"vertexAt": vertex_at, "vertices": int(len(p.positions)), "normalAt": normal_at,
                     "faceAt": face_at, "faces": int(len(p.faces)), "groups": [list(g) for g in p.groups]}
            if textured:
                ok = p.uvs is not None and np.isfinite(p.uvs).all()
                piece["uvAt"] = put(np.ascontiguousarray(p.uvs, dtype="<f4").tobytes(), 4) if ok else -1
                own = p.livery_uvs if p.livery_uvs is not None else p.uvs
                needed = any(g[0] in second for g in p.groups) and own is not None and np.isfinite(own).all()
                piece["uv2At"] = put(np.ascontiguousarray(own, dtype="<f4").tobytes(), 4) if needed else -1
            pcs.append(piece)
        entry = {"name": part.name, "role": part.role, "pivot": part.pivot, "pieces": pcs}
        if part.wheel is not None:
            entry["wheel"] = part.wheel
        parts.append(entry)
    return bytes(data), [{"parts": parts}]


def dressed_materials(s: Shape, looks) -> tuple[list[dict], list[tuple[bytes, str, int, int]]]:
    """The car's materials as written, with their maps (`carlooks.dress`), and the car's images."""
    from . import carlooks

    dressing = carlooks.dress(s.materials, looks)
    out = []
    for m, extra, colour in zip(s.materials, dressing.fields, dressing.colours):
        entry = {k: v for k, v in m.items() if not k.startswith("_")}
        if colour is not None:
            entry["colour"] = [round(float(c), 3) for c in colour]
        entry.update(extra)
        if entry["kind"] == "glass":
            entry.setdefault("alphaMode", "BLEND")
            entry["doubleSided"] = True
        elif entry["kind"] == "decal":
            entry["doubleSided"] = True  # thin layers over the paint, some wound either way
        out.append(entry)
    return out, dressing.images


def pack(cars: list[tuple[dict, Shape]], path, *, source: str = "acrally", looks=None) -> int:
    """
    The viewer's car file (`.h3dcars`). Version 2 (no `looks`): `H3DCARS2`, a u32 header length, the JSON
    header, spaces to a multiple of 4, then each car's buffers as one gzip member (int16 millimetre
    vertices, int8 normals, 16-bit faces).

    Version 3 (with `looks`, `carlooks.Looks`): `H3DCARS3`, the same header (`version: 3`), then the images
    - each 4-aligned, written once however many cars use it - and then the cars' gzip members, whose
    pieces add `uvAt` (float32 u, v per vertex). A car lists its images (`images: [{at, bytes, mime,
    width, height}]`, `at` from the file's start, outside any gzip); its materials name them by index:
    `texture` (base colour; on paint the car's livery as the game stores it), `normalTexture` (tangent
    space, green up), `mrTexture` (G roughness, B metal), with `alphaMode`, `alphaCutoff`,
    `doubleSided`, `roughness`, `metallic`. A material with `uvSet: 1` (the livery) is drawn with the
    pieces' second UVs (`uv2At`).
    """
    import hashlib
    from pathlib import Path

    textured = looks is not None
    blobs, entries, car_images = [], [], []
    for card, s in cars:
        materials, images = dressed_materials(s, looks) if textured else ([{k: v for k, v in m.items() if not k.startswith("_")} for m in s.materials], [])
        second = {k for k, m in enumerate(materials) if m.get("uvSet") == 1}
        raw, lods = car_blob(s, textured=textured, second=second)
        blob = gzip.compress(raw, compresslevel=6)
        blobs.append(blob)
        aliases = sorted({a for a in (card.get("row"), card.get("name")) if a and a != card["id"]})
        if textured:
            looks.forget()
        car_images.append(images)
        entries.append({
            "key": card["id"], "aliases": aliases, "ordinals": [], "make": card.get("make") or "",
            "model": card.get("model") or card["id"], "year": card.get("year"),
            "height": round(s.height, 3), "length": round(s.length, 3), "width": round(s.width, 3),
            "wheels": s.wheels, "lights": s.lights, "materials": materials, "lods": lods,
            "dataAt": 0, "dataBytes": len(blob), "rawBytes": len(raw),
        })
        if textured:
            entries[-1]["images"] = [{"at": 0, "bytes": len(b), "mime": mime, "width": w, "height": h} for b, mime, w, h in images]
    # Every distinct image once, in the order first used.
    unique: dict[str, int] = {}
    stored: list[bytes] = []
    refs: list[list[int]] = []
    for images in car_images:
        row = []
        for b, *_ in images:
            digest = hashlib.sha1(b).hexdigest()
            if digest not in unique:
                unique[digest] = len(stored)
                stored.append(b)
            row.append(unique[digest])
        refs.append(row)
    magic, version = (MAGIC_V3, FORMAT_V3) if textured else (MAGIC, FORMAT_VERSION)

    def header() -> bytes:
        return json.dumps({"format": "heat3d-cars", "version": version, "game": "assetto-corsa-rally",
                           "source": f"{source} {__version__}", "cars": entries}, separators=(",", ":")).encode()

    for _ in range(6):
        start = 12 + len(header())
        start += -start & 3
        at = start
        offsets = []
        for b in stored:
            offsets.append(at)
            at += len(b)
            at += -at & 3
        for e, row in zip(entries, refs):
            for img, k in zip(e.get("images", []), row):
                img["at"] = offsets[k]
        for e, b in zip(entries, blobs):
            e["dataAt"] = at
            at += len(b)
        h = header()
        if 12 + len(h) + (-(12 + len(h)) & 3) == start:
            break
    else:
        raise RuntimeError("the car file's header did not settle")
    out = bytearray(magic + struct.pack("<I", len(h)) + h)
    out += b" " * (-len(out) & 3)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(out)
        for b in stored:
            f.write(b)
            f.write(bytes(-f.tell() & 3))
        for b in blobs:
            f.write(b)
    return path.stat().st_size


def read_pack(path) -> tuple[dict, list[bytes]]:
    """A written file's header and each car's buffers (for tests and checks)."""
    from pathlib import Path

    raw = Path(path).read_bytes()
    if raw[:8] not in (MAGIC, MAGIC_V3):
        raise ValueError(f"{path} is not a version 2 or 3 car file")
    (n,) = struct.unpack_from("<I", raw, 8)
    header = json.loads(raw[12 : 12 + n])
    return header, [gzip.decompress(raw[c["dataAt"] : c["dataAt"] + c["dataBytes"]]) for c in header["cars"]]


def build_pack(packages, out, *, only: list[str] | None = None, textures: bool = True, log=print) -> dict:
    """Every car of the game's list into one car file; returns counts and the cars skipped, with why."""
    from heat3d_gamefiles.unrealmesh import MeshShelf

    from .catalogue import cars as car_list

    shelf = MeshShelf(packages)
    looks = None
    if textures:
        from .carlooks import Looks

        looks = Looks(packages)
    done: list[tuple[dict, Shape]] = []
    skipped: dict[str, str] = {}
    for card in car_list(packages):
        card = {**card, "row": card["id"], "id": card.get("folder") or card["id"]}
        if only and card["id"] not in only and card["row"] not in only:
            continue
        shape, why = read_car(packages, shelf, card["id"], looks=looks)
        if shape is None:
            skipped[card["id"]] = why
            log(f"  {card['id']}: skipped, {why}")
            continue
        done.append((card, shape))
        log(f"  {card['id']}: {sum(p.faces for p in shape.parts):,} triangles, "
            f"{shape.length:.2f} x {shape.width:.2f} x {shape.height:.2f} m, wheelbase "
            f"{shape.wheels[0][2] - shape.wheels[2][2]:.2f} m")
    size = pack(done, out, looks=looks) if done else 0
    if done:
        log(f"wrote {out} ({size:,} bytes): {len(done)} cars, {len(skipped)} skipped"
            + (f", {len(looks.failed)} textures unreadable" if looks is not None else ""))
    return {"cars": len(done), "skipped": skipped, "bytes": size, "texturesFailed": dict(looks.failed) if looks else {}}
