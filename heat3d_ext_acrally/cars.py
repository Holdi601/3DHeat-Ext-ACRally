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
from dataclasses import dataclass

import numpy as np

from . import __version__

MAGIC = b"H3DCARS2"
FORMAT_VERSION = 2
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

    body = sorted(p for p in imports if re.search(r"/Deformable/SK_[^/]+$", p, re.I))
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
        if not 2 <= n <= 2000 or at + 8 + 12 * n + 80 * n > len(data):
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


def place_panel(positions: np.ndarray, own: dict, frame_bones: dict) -> np.ndarray:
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


def pieces(pos: np.ndarray, tri: np.ndarray, mat: np.ndarray) -> list[Piece]:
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
        out.append(Piece(pos[used], local.reshape(-1, 3).astype(np.uint32), [(int(r[0]), len(r)) for r in runs]))
        start = end
    return out


class _Materials:
    def __init__(self) -> None:
        self.entries: list[dict] = []
        self.index: dict[str, int] = {}

    def of(self, kind: str) -> int:
        if kind not in self.index:
            self.index[kind] = len(self.entries)
            entry = {"name": kind, "kind": kind, "colour": list(DEFAULT_COLOUR[kind])}
            if kind == "glass":
                entry["alpha"] = 0.45
            self.entries.append(entry)
        return self.index[kind]


def build_shape(body: list[tuple[str, np.ndarray, np.ndarray]], wheel_meshes: list[tuple[str, np.ndarray, np.ndarray]],
                centres: np.ndarray, radius: float) -> Shape | None:
    """
    A car from its body meshes (name, positions in the car's space, faces) and its wheel meshes (each
    about its own centre, the axle along X, as the left wheels wear it), the four wheel centres and the
    tyre's radius (cm).
    """
    frame = frame_of(centres, [radius] * 4)
    if frame is None or not body:
        return None
    mats = _Materials()
    parts = []
    pos, tri, mat, base = [], [], [], 0
    for name, p, f in body:
        pos.append(frame.local(p))
        tri.append(f + base)
        mat.append(np.full(len(f), mats.of(part_kind(name)), dtype=np.int32))
        base += len(p)
    parts.append(Part("body", "body", [0.0, 0.0, 0.0], pieces(np.concatenate(pos), np.concatenate(tri), np.concatenate(mat))))
    # The right-hand wheels are the left-hand ones turned half round about the vertical.
    turn = np.diag([-1.0, -1.0, 1.0])
    for k, w in enumerate(WHEELS):
        if not wheel_meshes:
            break
        right_side = (centres[k] - frame.origin) @ frame.right > 0
        pos, tri, mat, base = [], [], [], 0
        for name, p, f in wheel_meshes:
            q = p @ turn if right_side else p
            pos.append(frame.local(q + centres[k]))
            tri.append(f + base)
            mat.append(np.full(len(f), mats.of(part_kind(name)), dtype=np.int32))
            base += len(p)
        pivot = [round(float(v), 4) for v in frame.local(centres[k : k + 1])[0]]
        parts.append(Part(f"wheel_{w.lower()}", "wheel", pivot, pieces(np.concatenate(pos), np.concatenate(tri), np.concatenate(mat)), k))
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


def read_car(packages, shelf, folder: str) -> tuple[Shape | None, str]:
    """A car's shape from its Blueprint, or None and why not."""
    bp = blueprint_path(packages.store.files, folder)
    package = packages.open(bp) if bp else None
    if package is None:
        return None, "no Blueprint"
    found = meshes_of(list(package.imported_packages))
    # Where each panel sits: the collision skin's bones, one per panel's root.
    _, held = _skeletal(packages, found.collider) if found.collider else (None, None)
    seats = reference_pose(held[1], held[0].names) if held else {}
    body = []
    for name in found.body + found.glass:
        if "/SK_" in name:
            lod, held = _skeletal(packages, name)
            own = reference_pose(held[1], held[0].names) if held else {}
            if lod is not None:
                body.append((name, place_panel(lod.positions.astype(np.float64), own, seats), lod.faces))
        else:
            lod = _static(packages, shelf, name)
            if lod is not None:
                body.append((name, lod.positions.astype(np.float64), lod.faces))
    if not body:
        return None, "no body mesh could be read"
    if found.suspension is None:
        return None, "no suspension mesh (the wheels' places)"
    _, held = _skeletal(packages, found.suspension)
    centres = wheel_centres(reference_pose(held[1], held[0].names)) if held else None
    if centres is None:
        return None, "the suspension names no wheel bones"
    wheel = []
    radius = float(np.mean(centres[:, 2]))
    for name in (found.tyre, found.rim, found.disc):
        lod = _static(packages, shelf, name) if name else None
        if lod is None:
            continue
        p = lod.positions.astype(np.float64)
        wheel.append((name, p, lod.faces))
        if name == found.tyre:
            radius = float(np.abs(p[:, 1:]).max())
    shape = build_shape(body, wheel, centres, radius)
    return shape, "" if shape is not None else "the wheels do not make a car's axes"


# ------------------------------------------------------------------ the file


def car_blob(s: Shape) -> tuple[bytes, list[dict]]:
    data = bytearray()

    def put(raw: bytes) -> int:
        while len(data) % 2:
            data.append(0)
        at = len(data)
        data.extend(raw)
        return at

    parts = []
    for part in s.parts:
        pcs = []
        for p in part.pieces:
            vertex_at = put(np.clip(np.round(p.positions * 1000), -32767, 32767).astype("<i2").tobytes())
            face_at = put(p.faces.astype("<u2").tobytes())
            pcs.append({"vertexAt": vertex_at, "vertices": int(len(p.positions)), "normalAt": -1,
                        "faceAt": face_at, "faces": int(len(p.faces)), "groups": [list(g) for g in p.groups]})
        entry = {"name": part.name, "role": part.role, "pivot": part.pivot, "pieces": pcs}
        if part.wheel is not None:
            entry["wheel"] = part.wheel
        parts.append(entry)
    return bytes(data), [{"parts": parts}]


def pack(cars: list[tuple[dict, Shape]], path, *, source: str = "acrally") -> int:
    """
    The viewer's car file (`.h3dcars`, version 2): `H3DCARS2`, a u32 header length, the JSON header,
    spaces to a multiple of 4, then each car's buffers as one gzip member (int16 millimetre vertices,
    16-bit faces).
    """
    from pathlib import Path

    blobs, entries = [], []
    for card, s in cars:
        raw, lods = car_blob(s)
        blob = gzip.compress(raw, compresslevel=6)
        blobs.append(blob)
        aliases = sorted({a for a in (card.get("row"), card.get("name")) if a and a != card["id"]})
        entries.append({
            "key": card["id"], "aliases": aliases, "ordinals": [], "make": card.get("make") or "",
            "model": card.get("model") or card["id"], "year": card.get("year"),
            "height": round(s.height, 3), "length": round(s.length, 3), "width": round(s.width, 3),
            "wheels": s.wheels, "lights": s.lights, "materials": s.materials, "lods": lods,
            "dataAt": 0, "dataBytes": len(blob), "rawBytes": len(raw),
        })

    def header() -> bytes:
        return json.dumps({"format": "heat3d-cars", "version": FORMAT_VERSION, "game": "assetto-corsa-rally",
                           "source": f"{source} {__version__}", "cars": entries}, separators=(",", ":")).encode()

    for _ in range(4):
        start = 12 + len(header())
        start += -start & 3
        at = start
        for e, b in zip(entries, blobs):
            e["dataAt"] = at
            at += len(b)
        h = header()
        if 12 + len(h) + (-(12 + len(h)) & 3) == start:
            break
    else:
        raise RuntimeError("the car file's header did not settle")
    out = bytearray(MAGIC + struct.pack("<I", len(h)) + h)
    out += b" " * (-len(out) & 3)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(out)
        for b in blobs:
            f.write(b)
    return path.stat().st_size


def read_pack(path) -> tuple[dict, list[bytes]]:
    """A written file's header and each car's buffers (for tests and checks)."""
    from pathlib import Path

    raw = Path(path).read_bytes()
    if raw[:8] != MAGIC:
        raise ValueError(f"{path} is not a version 2 car file")
    (n,) = struct.unpack_from("<I", raw, 8)
    header = json.loads(raw[12 : 12 + n])
    return header, [gzip.decompress(raw[c["dataAt"] : c["dataAt"] + c["dataBytes"]]) for c in header["cars"]]


def build_pack(packages, out, *, only: list[str] | None = None, log=print) -> dict:
    """Every car of the game's list into one car file; returns counts and the cars skipped, with why."""
    from heat3d_gamefiles.unrealmesh import MeshShelf

    from .catalogue import cars as car_list

    shelf = MeshShelf(packages)
    done: list[tuple[dict, Shape]] = []
    skipped: dict[str, str] = {}
    for card in car_list(packages):
        card = {**card, "row": card["id"], "id": card.get("folder") or card["id"]}
        if only and card["id"] not in only and card["row"] not in only:
            continue
        shape, why = read_car(packages, shelf, card["id"])
        if shape is None:
            skipped[card["id"]] = why
            log(f"  {card['id']}: skipped, {why}")
            continue
        done.append((card, shape))
        log(f"  {card['id']}: {sum(p.faces for p in shape.parts):,} triangles, "
            f"{shape.length:.2f} x {shape.width:.2f} x {shape.height:.2f} m, wheelbase "
            f"{shape.wheels[0][2] - shape.wheels[2][2]:.2f} m")
    size = pack(done, out) if done else 0
    if done:
        log(f"wrote {out} ({size:,} bytes): {len(done)} cars, {len(skipped)} skipped")
    return {"cars": len(done), "skipped": skipped, "bytes": size}
