"""
What a stage's physics knows about it: the frame the telemetry is in, the
stage's driving lines, and its timing gates.

Each stage has a `DA_<Stage>BakedData` asset (class
`dmphysics.BakedDataContainer`, the game's own physics engine) in its
environment's `DataAssets` folder. It holds the physics engine's copy of the
stage - the drivable tiles as triangle meshes, each named after the Unreal
tile it was made from - and, for some stages, the driving lines the game
plans along it. The physics engine's world is the telemetry's: the shared
memory's tyre contact points are the physics engine's.

**The frame.** A physics tile's vertices are its Unreal tile's, in metres,
with Unreal's Z (up) as y and Unreal's Y as z: `x = X/100, y = Z/100,
z = Y/100` (checked on the files: a tile's vertices lie on its Unreal mesh to
the millimetre, and no other way round fits at all). `check_frame` repeats
that check on the first physics tile of a stage.

**Driving lines.** An array of lines, each an array of points `{position,
distance}` - three float64 (metres, the frame above) and a float64 (metres
along the line, about 5 m apart), each point a property block of its own (two
values; the first point's distance is zero and stored as such).

**Timing gates.** Each `RaceSector` actor of the stage's cells (`RaceSector0`
the start, the highest number the finish; some stages label them `SectorN`)
has a `Trigger` box; its location is the box's `RelativeLocation`.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

import numpy as np

#: Unreal's world (cm, Z up, rows `[p, 1] @ M`) to the physics engine's and the telemetry's (m, Y up).
PHYSICS_FRAME = np.array(
    [
        [0.01, 0.0, 0.0, 0.0],
        [0.0, 0.0, 0.01, 0.0],
        [0.0, 0.01, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]
)

_POINT = b"\x00\x05"  # a property block with two values, none zero
_FIRST = b"\x80\x05\x02"  # two values, the second (distance) zero
_POINT_SIZE = 2 + 24 + 8
_FIRST_SIZE = 3 + 24


def baked_path(store_files, stage: str) -> str | None:
    """The stage's baked-data package (`.../environments/<stage>/.../da_<stage>bakeddata*.uasset`)."""
    key = f"/content/environments/{stage.lower()}/"
    found = sorted(p for p in store_files if key in p and re.search(r"/da_[^/]*bakeddata\d*\.uasset$", p))
    return found[0] if found else None


def baked_data(packages, stage: str) -> bytes | None:
    path = baked_path(packages.store.files, stage)
    package = packages.open(path) if path else None
    if package is None or not package.exports:
        return None
    return package.export_data(package.exports[0])


@dataclass
class Line:
    points: np.ndarray  # (n, 3) metres, the physics frame
    distance: np.ndarray  # (n,) metres along the line

    @property
    def length(self) -> float:
        return float(self.distance[-1]) if len(self.distance) else 0.0


def driving_lines(data: bytes, *, least: int = 50) -> list[Line]:
    """Every driving line in a baked-data block, each once (the game keeps some twice)."""
    lines: list[Line] = []
    seen: set[tuple] = set()
    at = 0
    while True:
        at = data.find(_POINT, at)
        if at < 0:
            break
        if not all(data[at + _POINT_SIZE * k : at + _POINT_SIZE * k + 2] == _POINT for k in range(1, least)):
            at += 2
            continue
        end = at
        while data[end + _POINT_SIZE : end + _POINT_SIZE + 2] == _POINT:
            end += _POINT_SIZE
        n = (end - at) // _POINT_SIZE + 1
        rec = np.frombuffer(data, np.uint8, count=n * _POINT_SIZE, offset=at).reshape(n, _POINT_SIZE)
        points = rec[:, 2:26].copy().view("<f8").astype(np.float64)
        distance = rec[:, 26:34].copy().view("<f8")[:, 0].astype(np.float64)
        first = at - _FIRST_SIZE
        if first >= 0 and data[first : first + 3] == _FIRST:
            p0 = np.frombuffer(data, "<f8", count=3, offset=first + 3).astype(np.float64)
            points = np.vstack([p0, points])
            distance = np.r_[0.0, distance]
        at = end + _POINT_SIZE
        ok = np.isfinite(points).all() and np.abs(points).max() < 1e6 and (np.diff(distance) > 0).all()
        if not ok:
            continue
        key = (round(float(distance[-1]), 1), *np.round(points[0], 1), *np.round(points[-1], 1))
        if key in seen:
            continue
        seen.add(key)
        lines.append(Line(points, distance))
    return lines


#: What follows a physics tile's vertices: four integers (4, 0, 0, 0) and a float 1.0.
_TILE_HEAD = struct.pack("<iiiif", 4, 0, 0, 0, 1.0)


def first_physics_tile(data: bytes, *, names: int = 8) -> tuple[np.ndarray, str] | None:
    """
    The first physics tile: its vertices (metres) and the Unreal tile it was made from. A tile is a
    float count, the floats (x, y, z per vertex), a small head (4, 0, 0, 0, 1.0), an index count, the
    indices, and the tile's name (`PersistentLevel.SM_<Stage>TrackNNNN_...`) right after.
    """
    for k, m in enumerate(re.finditer(rb"PersistentLevel\.(SM_[A-Za-z0-9]+Track\d+)", data)):
        if k >= names:
            break
        head = data.rfind(_TILE_HEAD, 0, m.start())
        if head < 8:
            continue
        (count,) = struct.unpack_from("<i", data, head + len(_TILE_HEAD))
        if not 0 < count and head + len(_TILE_HEAD) + 4 + 4 * count <= m.start() <= head + len(_TILE_HEAD) + 4 + 4 * count + 64:
            continue
        # The float count sits right before the floats, which end at the head: `n` at `head - 4 - 4 n`.
        for r in range(4):
            ints = np.frombuffer(data, "<i4", count=(head - r) // 4, offset=r)
            at = r + 4 * np.arange(len(ints))
            hit = np.flatnonzero((ints > 0) & (ints % 3 == 0) & (at + 4 + 4 * ints.astype(np.int64) == head))
            for i in hit[::-1]:
                n = int(ints[i])
                floats = np.frombuffer(data, "<f4", count=n, offset=int(at[i]) + 4)
                if np.isfinite(floats).all() and np.abs(floats).max() < 1e5:
                    return floats.reshape(-1, 3).astype(np.float64), m.group(1).decode()
    return None


def check_frame(data: bytes, placed, shelf, *, cell: float = 2.0) -> tuple[float, int] | None:
    """
    How well `PHYSICS_FRAME` fits: the share of the first physics tile's vertices that lie within 5 cm
    of their Unreal tile's surface height, and how many were checked; None when there is nothing to check.
    """
    found = first_physics_tile(data)
    if found is None:
        return None
    vertices, name = found
    want = name.lower()
    heights: dict[tuple[int, int], list[float]] = {}
    for p in placed:
        if want not in p.mesh.lower():
            continue
        mesh = shelf.get(p.mesh)
        if mesh is None:
            continue
        pos = mesh.lods[0].positions.astype(np.float64)
        world = np.c_[np.c_[pos, np.ones(len(pos))] @ p.matrix[:, :3], np.ones(len(pos))] @ PHYSICS_FRAME[:, :3]
        for (i, j), y in zip(map(tuple, np.floor(world[:, [0, 2]] / cell).astype(np.int64).tolist()), world[:, 1].tolist()):
            heights.setdefault((i, j), []).append(y)
    if not heights:
        return None
    sample = vertices[:: max(1, len(vertices) // 500)]
    near = 0
    for x, y, z in sample:
        i, j = int(np.floor(x / cell)), int(np.floor(z / cell))
        if any(abs(h - y) <= 0.05 for di in (-1, 0, 1) for dj in (-1, 0, 1) for h in heights.get((i + di, j + dj), ())):
            near += 1
    return near / len(sample), len(sample)


@dataclass
class Gate:
    name: str  # RaceSector0 (the start) .. RaceSectorN (the finish)
    group: str  # the actor's id family: one per route the stage has
    position: tuple[float, float, float]  # metres, the physics frame


def gates(packages, stage_paths) -> list[Gate]:
    """Every timing gate of a stage: the location of each `RaceSector`'s trigger box."""
    out: list[Gate] = []
    seen: set[tuple] = set()
    for path in stage_paths:
        package = packages.open(path)
        if package is None:
            continue
        for export in package.exports:
            if package.class_name(export) != "/Script/acr.RaceSector":
                continue
            data = package.export_data(export)
            m = re.search(rb"Sector(\d+)\x00", data)  # its label: `RaceSector3` on some stages, `Sector3` on others
            if not m:
                continue
            name = f"RaceSector{int(m.group(1))}"
            for child in package.exports:
                if package.outer_export(child) is not export or not package.class_name(child).endswith(".BoxComponent"):
                    continue
                where = _leading_vector(package.export_data(child))
                if where is None:
                    continue
                p = np.array([*where, 1.0]) @ PHYSICS_FRAME[:, :3]
                group = re.sub(r"_\d+$", "", export.name)
                key = (name, group, *np.round(p, 1))
                if key in seen:
                    continue
                seen.add(key)
                out.append(Gate(name, group, tuple(round(float(v), 3) for v in p)))
    return sorted(out, key=lambda g: (g.group, int(g.name[10:])))


#: A box component's own properties before its scene component's: BoxExtent (a vector), LineThickness
#: (a float); its location (RelativeLocation) is the next slot after the primitive component's 123.
_BOX_SIZES = {0: 24, 1: 4}
_BOX_LOCATION = 125


def _leading_vector(data: bytes) -> tuple[float, float, float] | None:
    """A trigger box's location: its properties read up to `RelativeLocation` (three float64), with
    nothing but the box's own extent and line thickness before it."""
    from heat3d_gamefiles.unversioned import read_header

    try:
        present, at = read_header(data, 0)
    except (struct.error, IndexError):
        return None
    for slot, is_zero in present:
        if slot == _BOX_LOCATION:
            if is_zero or at + 24 > len(data):
                return None
            v = struct.unpack_from("<3d", data, at)
            if not all(np.isfinite(v)) or max(abs(c) for c in v) > 5e7:
                return None
            return v
        if slot not in _BOX_SIZES:
            return None
        if not is_zero:
            at += _BOX_SIZES[slot]
    return None
