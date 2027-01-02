"""The made-up example the packed program runs on a clean machine (tools/check_package.py): a whole stage - road, ground with a
satellite picture, fences - becomes a course, and the game's tables the catalogue."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from tests.test_stage_data import _fstring, _ref
from tests.unreal_fixtures import name_batch, unversioned, write_container, zen_package

NONE, SCRIPT, PACKAGE = 3 << 62, 1 << 62, 2 << 62
CLASSES = ["StaticMesh", "StaticMeshComponent", "Texture2D", "DataTable", "StringTable"]
PUBLIC = 77  # the number other packages name a mesh by
ENVIRONMENT = "Environments/ExampleStage"


def cls(name: str) -> int:
    return SCRIPT | (CLASSES.index(name) + 2)


def script_objects() -> bytes:
    """The engine's classes, as `global.utoc` lists them: a package, and the classes in it."""
    rows = struct.pack("<IIQQQ", 0, 0, SCRIPT | 1, NONE, NONE)
    rows += b"".join(struct.pack("<IIQQQ", i + 1, 0, cls(c), SCRIPT | 1, NONE) for i, c in enumerate(CLASSES))
    return name_batch(["/Script/Engine", *CLASSES]) + struct.pack("<i", 1 + len(CLASSES)) + rows


def bulk(size: int, data: bytes) -> bytes:
    return struct.pack("<ii", size, len(data) // size) + data


def grid(width: float, depth: float, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A flat sheet in centimetres, its corners, UVs and triangles."""
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n))
    u, v = u.ravel(), v.ravel()
    i = np.arange(n * (n - 1)).reshape(n - 1, n)[:, :-1].ravel()
    return (np.stack([u * width, v * depth, 0 * u], 1), np.stack([u, v], 1),
            np.concatenate([np.stack([i, i + n, i + 1], 1), np.stack([i + 1, i + n, i + n + 1], 1)]))


def mesh(name: str, *levels) -> bytes:
    """A cooked static mesh: per level of detail its section, bounds, positions, tangents and UVs, indices."""
    data = struct.pack("<IHIii", 0, 0, 1, 0, 0) + bytes(16) + struct.pack("<ii", 0, len(levels))
    for p, uv, f in levels:
        n = len(p)
        data += struct.pack("<Hi", 0xC00, 1) + struct.pack("<iIIII", 0, 0, len(f), 0, n - 1) + bytes(20) + bytes(56)
        data += struct.pack("<fIIIHII", 0.0, 0, 1, 0, 0, 12, n) + bulk(12, p.astype("<f4").tobytes())
        data += struct.pack("<HIIII", 0, 1, n, 1, 0) + bulk(8, bytes(8 * n)) + bulk(8, uv.astype("<f4").tobytes())
        data += struct.pack("<HII", 0, 0, 0) + (struct.pack("<I", 0) + bulk(2, f.astype("<u2").tobytes()) + struct.pack("<I", 0)) * 2
        data += struct.pack("<iif", 0, 0, 0.0) * 2 + bytes(12)
    return zen_package(["None", name], [{"name": 1, "cls": cls("StaticMesh"), "data": data, "public": PUBLIC}])


def picture() -> bytes:
    """An 8 x 8 picture of one green, DXT1, its pixels in the package itself."""
    pixels = struct.pack("<HHI", 0x2C85, 0x2C85, 0) * 4
    head = struct.pack("<3i", 8, 8, 1) + _fstring("PF_DXT1") + struct.pack("<ii", 0, 1) + struct.pack("<4i", 0, 8, 8, 1)
    return zen_package(["None", "T_Sat_B", "PF_DXT1"], [{"name": 1, "cls": cls("Texture2D"), "data": head + pixels}],
                       bulk=[(len(head), len(pixels), 0x48)])


def level(placed: list[tuple[str, tuple[float, float, float]]]) -> bytes:
    """A map that places each mesh (its `/Game/...` name) at a spot."""
    meshes = sorted({m for m, _ in placed})
    exports = [{"name": 1, "cls": cls("StaticMeshComponent"),
                "data": unversioned([4, 163]) + struct.pack("<i3d", -1 - meshes.index(m), *at) + bytes(4)} for m, at in placed]
    return zen_package(["None", "StaticMeshComponent0"], exports, hashes=[PUBLIC], imports=[PACKAGE | i << 32 for i in range(len(meshes))],
                       imported=[(m, 0) for m in meshes])


def tables() -> dict[str, bytes]:
    """One stage and one car, as the game's tables name them."""
    def table(kind: str, names: list[str], data: bytes) -> bytes:
        return zen_package(names, [{"name": 0, "cls": cls(kind), "data": data}])

    car = ["ExampleOne", "Manufacturers", "Example", "CarsClasses", "Rally2", "/Game/Data/Vehicles/ExampleRallyCar/BC_ExampleRallyCar"]
    row = bytes(16) + _ref(car, "ExampleOne") + bytes(4) + _ref(car, "Manufacturers") + _ref(car, "Example") + bytes(3)
    row += struct.pack("<i", 2021) + _fstring("CARNAME_EXAMPLE_ONE") + bytes(2) + _ref(car, "CarsClasses") + _ref(car, "Rally2") + _ref(car, car[-1])
    stage = ["Levels", "ExampleStage", "TracksLocations", "Alsace"]
    track = bytes(16) + _fstring("TRACK_STAGE_EXAMPLE") + bytes(5) + b"".join(_ref(stage, n) for n in stage)
    return {
        "Data/Database/Main/CarSelection/DT_Cars.uasset": table("DataTable", car, row),
        "Data/Database/Main/TrackSelection/DT_Tracks.uasset": table("DataTable", stage, track),
        "Data/Localization/ContentTexts/ST_Cars.uasset": table(
            "StringTable", ["ST_Cars"], struct.pack("<i", 1) + _fstring("CARNAME_EXAMPLE_ONE") + _fstring("One Rally2")),
        "Data/Localization/ContentTexts/ST_Track.uasset": table(
            "StringTable", ["ST_Track"], struct.pack("<i", 1) + _fstring("TRACK_STAGE_EXAMPLE") + _fstring("Example Stage")),
    }


def make(folder: Path) -> dict:
    road, verge, far, fence = (f"{ENVIRONMENT}/GeneratedSplits/SM_ExampleStageTrack0101_Road_0",
                               f"{ENVIRONMENT}/GeneratedSplits/SM_ExampleStageTrack0101_Terrain_0",
                               f"{ENVIRONMENT}/MeshesTerrain/SM_ExampleStageTerrain0101", "Props/SM_Fence")
    panel, uv, faces = grid(400.0, 100.0, 9)
    coarse = grid(400.0, 100.0, 2)
    placed = [(road, (0.0, 0.0, 0.0)), (verge, (0.0, 800.0, 0.0)), (far, (0.0, 0.0, -50.0))]
    placed += [(fence, (400.0 * i, 850.0, 0.0)) for i in range(12)]
    paks = folder / "game" / "acr" / "Content" / "Paks"
    write_container(paks, "pakchunk0-Windows", {
        "Levels/ExampleStage.umap": level([(f"/Game/{m}", at) for m, at in placed]),
        f"{road}.uasset": mesh("SM_Road", grid(10000.0, 800.0, 20)),
        f"{verge}.uasset": mesh("SM_Verge", grid(10000.0, 4000.0, 20)),
        f"{far}.uasset": mesh("SM_Far", grid(20000.0, 20000.0, 8)),
        f"{fence}.uasset": mesh("SM_Fence", (panel[:, [0, 2, 1]], uv, faces), (coarse[0][:, [0, 2, 1]], *coarse[1:])),
        f"{ENVIRONMENT}/Textures/T_Sat_B.uasset": picture(),
        **tables(),
    })
    engine = write_container(paks, "global", {"ScriptObjects.bin": script_objects()}, mount="../../../Engine/")
    toc = bytearray(engine.read_bytes())
    toc[144 + 11] = 5  # this chunk's kind: the script objects
    engine.write_bytes(bytes(toc))
    return {"games": {"acrally": "game"},
            "run": [["extract", "ExampleStage", "content:catalogue"]],
            "expect": ["levels/acrally/courses/ExampleStage.glb", "levels/acrally/courses/ExampleStage.course.json",
                       "levels/acrally/catalogue.json"]}
