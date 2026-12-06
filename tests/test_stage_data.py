"""
Whole stages, cars and the catalogue on made-up bytes laid out the way the
game lays them out: routes (spline components), timing gates, the physics
tiles' frame check, the game's tables, skeletons and the car file. No game data.
"""

from __future__ import annotations

import json
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from heat3d_ext_acrally import baked, cars, catalogue, splines
from heat3d_ext_acrally.acrally import is_track_tile, list_stages

from .unreal_fixtures import unversioned


# ------------------------------------------------------------------ stage list


def test_stages_from_generated_splits_not_the_menu():
    files = {
        "../../../acr/content/levels/examplestage.umap": 0,
        "../../../acr/content/environments/examplestage/generatedsplits/sm_examplestagetrack0101_road_0.uasset": 0,
        "../../../acr/content/levels/mainmenuexample.umap": 0,
        "../../../acr/content/environments/mainmenuexample/generatedsplits/sm_mainmenuexampletrack0101_road_0.uasset": 0,
    }
    names = {k: k.replace("examplestage", "ExampleStage").replace("mainmenuexample", "MainMenuExample") for k in files}
    store = SimpleNamespace(files=files, names=names)
    assert list_stages(SimpleNamespace(store=store)) == ["ExampleStage"]
    assert is_track_tile("/environments/x/generatedsplits/sm_xtrack0101_terrain_0.uasset")
    assert not is_track_tile("/environments/x/generatedsplits/sm_xrock01.uasset")


# ------------------------------------------------------------------ routes


def spline_component(keys: np.ndarray, *, leading: dict[int, bytes] | None = None) -> bytes:
    """A DMSplineComponent: properties up to `SplineCurves` (slot 2), its `Position` curve's points."""
    leading = leading or {}
    out = bytearray(unversioned([*leading, 2]))
    for slot in sorted(leading):
        out += leading[slot]
    out += unversioned([0, 1, 2, 3])  # FSplineCurves: Position, Rotation, Scale, ReparamTable
    out += unversioned([0])  # FInterpCurveVector: Points
    out += struct.pack("<i", len(keys))
    tangents = np.gradient(keys, axis=0)
    for i, p in enumerate(keys):
        out += unversioned([0, 1, 2, 3, 4], zero={0} if i == 0 else set())
        if i:
            out += struct.pack("<f", float(i))
        out += struct.pack("<3d", *p) + struct.pack("<3d", *tangents[i]) + struct.pack("<3d", *tangents[i]) + b"\x03"
    return bytes(out)


def _straight(n=11, step=2000.0):
    """A straight road along Unreal's X, centimetres, 2 m up."""
    return np.array([[i * step, 0.0, 200.0] for i in range(n)])


def test_a_spline_component_curve_reads_and_samples_on_its_keys():
    keys = _straight()
    curve = splines.read_curve(spline_component(keys, leading={0: struct.pack("<i", 10)}))
    assert curve is not None and np.allclose(curve.keys, keys)
    line = curve.sample(4)
    assert len(line) == 4 * (len(keys) - 1) + 1
    assert np.allclose(line[::4], keys)
    assert splines.read_curve(b"\x00\x01") is None


def test_the_route_card_in_the_physics_frame_with_start_and_finish_at_the_gates():
    route = splines.Route("SplinesActor_1", splines.Curve(_straight(), *[np.gradient(_straight(), axis=0)] * 2), reverse=False)
    gate_list = [
        baked.Gate("RaceSector0", "A", (20.0, 2.0, 0.5)),  # 20 m in (the physics frame: x = X/100, z = Y/100)
        baked.Gate("RaceSector1", "A", (100.0, 2.0, 0.0)),
        baked.Gate("RaceSector2", "A", (180.0, 2.0, -0.5)),
        baked.Gate("RaceSector0", "B", (180.0, 2.0, 0.0)),  # the run the other way starts at this run's finish
        baked.Gate("RaceSector3", "C", (100.0, 2.0, 500.0)),  # off this road
    ]
    card = splines.route_card(route, baked.PHYSICS_FRAME, gate_list)
    assert card["direction"] == "forward" and card["length"] == pytest.approx(200.0)
    assert card["startDistance"] == pytest.approx(20.0) and card["finishDistance"] == pytest.approx(180.0)
    assert card["stageLength"] == pytest.approx(160.0)
    assert card["start"] == pytest.approx([20.0, 2.0, 0.0]) and card["finish"] == pytest.approx([180.0, 2.0, 0.0])
    c = card["center"]
    assert c["y"][0] == pytest.approx(2.0) and c["distance"][-1] == pytest.approx(200.0)


def test_the_stage_card_puts_the_forward_route_first():
    from heat3d_ext_acrally.acrallycourse import stage_card

    forward = {"direction": "forward", "stageLength": 160.0, "start": [20, 2, 0], "finish": [180, 2, 0], "center": {"x": [0]}}
    reverse = {**forward, "direction": "reverse", "stageLength": 150.0}
    card = stage_card("ExampleStage", [], [], (1.0, 500), extractor="t", frame_note="physics", routes=[reverse, forward])
    assert card["length"] == 160.0 and card["start"] == [20, 2, 0] and card["frameCheck"] == {"share": 1.0, "vertices": 500}
    assert json.loads(json.dumps(card))["routes"][0]["direction"] == "reverse"


# ------------------------------------------------------------------ gates and the frame


def test_a_trigger_box_location_after_its_extent():
    box = unversioned([0, 125, 126]) + struct.pack("<3d", 200.0, 50.0, 300.0) + struct.pack("<3d", 1000.0, -2000.0, 300.0)
    assert baked._leading_vector(box) == (1000.0, -2000.0, 300.0)
    plain = unversioned([125]) + struct.pack("<3d", 5.0, 6.0, 7.0)
    assert baked._leading_vector(plain) == (5.0, 6.0, 7.0)
    assert baked._leading_vector(unversioned([3, 125]) + bytes(40)) is None  # something unknown before it


def test_the_first_physics_tile_is_found_however_far_in():
    vertices = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]] * 20, dtype="<f4")
    tile = struct.pack("<i", vertices.size) + vertices.tobytes() + struct.pack("<iiiif", 4, 0, 0, 0, 1.0)
    tile += struct.pack("<i", 6) + struct.pack("<6i", 0, 1, 2, 2, 1, 0) + b"PersistentLevel.SM_ExampleTrack0101_GEN"
    data = bytes(123_457) + tile
    found = baked.first_physics_tile(data)
    assert found is not None and found[1] == "SM_ExampleTrack0101" and np.allclose(found[0], vertices.reshape(-1, 3))


def test_driving_lines_each_once():
    points = [(float(i) * 5.0, 1.0, 2.0) for i in range(60)]
    block = b"\x80\x05\x02" + struct.pack("<3d", *points[0])
    for i, p in enumerate(points[1:], 1):
        block += b"\x00\x05" + struct.pack("<3d", *p) + struct.pack("<d", i * 5.0)
    lines = baked.driving_lines(bytes(10) + block + bytes(10) + block)
    assert len(lines) == 1 and len(lines[0].points) == 60 and lines[0].length == pytest.approx(295.0)


# ------------------------------------------------------------------ catalogue


def _fstring(text: str) -> bytes:
    try:
        raw = text.encode("latin-1") + b"\x00"
        return struct.pack("<i", len(raw)) + raw
    except UnicodeEncodeError:
        raw = text.encode("utf-16-le") + b"\x00\x00"
        return struct.pack("<i", -(len(raw) // 2)) + raw


def test_a_string_table_with_wide_and_narrow_texts():
    entries = {"MANUFACTURER_EXAMPLE": "Exämple Motors", "CARNAME_EXAMPLE_ONE": "One ✓ Rally"}
    data = bytes(6) + struct.pack("<i", len(entries)) + b"".join(_fstring(k) + _fstring(v) for k, v in entries.items())
    assert catalogue.string_table(data) == entries


class _Tables:
    """A store holding made-up car and track tables and their string tables."""

    def __init__(self, files: dict[str, tuple[list[str], bytes]]):
        self.store = SimpleNamespace(files={path: 0 for path in files})
        self._files = files

    def open(self, path):
        names, data = self._files[path]
        return SimpleNamespace(names=names, exports=[0], export_data=lambda e: data)


def _ref(names: list[str], name: str) -> bytes:
    return struct.pack("<iI", names.index(name), 0)


def test_cars_and_stages_from_the_games_tables():
    car_names = ["/Game/Data/Vehicles/ExampleRallyCar/BC_ExampleRallyCar", "ExampleOne", "Manufacturers", "Example",
                 "CarsClasses", "Rally2", "WheelDrives", "Four", "EngineTypes", "Inline4", "GearsTypes", "Sequential5"]
    row = _ref(car_names, "ExampleOne") + bytes(4) + _ref(car_names, "Manufacturers") + _ref(car_names, "Example")
    row += bytes(3) + struct.pack("<i", 2021) + _fstring("CARNAME_EXAMPLE_ONE")
    for table, value in (("CarsClasses", "Rally2"), ("WheelDrives", "Four"), ("EngineTypes", "Inline4"), ("GearsTypes", "Sequential5")):
        row += bytes(2) + _ref(car_names, table) + _ref(car_names, value)
    row += _ref(car_names, car_names[0])
    texts = struct.pack("<i", 2) + _fstring("MANUFACTURER_EXAMPLE") + _fstring("Example") + _fstring("CARNAME_EXAMPLE_ONE") + _fstring("One Rally2")
    track_names = ["Levels", "ExampleStage", "TracksLocations", "Alsace", "TracksVariants", "ExampleStageFullForward", "ExampleStageFullReverse"]
    track = _fstring("TRACK_STAGE_EXAMPLE") + bytes(5) + _ref(track_names, "Levels") + _ref(track_names, "ExampleStage")
    track += _ref(track_names, "TracksLocations") + _ref(track_names, "Alsace")
    for v in ("ExampleStageFullForward", "ExampleStageFullReverse"):
        track += bytes(1) + _ref(track_names, "TracksVariants") + _ref(track_names, v)
    track_texts = struct.pack("<i", 2) + _fstring("TRACK_STAGE_EXAMPLE") + _fstring("Example Stage") + _fstring("TRACK_LOCATION_ALSACE") + _fstring("Alsace")
    root = "../../../acr/content"
    tables = _Tables({
        root + catalogue.CARS_TABLE: (car_names, bytes(16) + row),
        root + catalogue.CARS_TEXT: ([], texts),
        root + catalogue.TRACKS_TABLE: (track_names, bytes(16) + track),
        root + catalogue.TRACK_TEXT: ([], track_texts),
        root + "/environments/examplestage/gravelmaterial/m_gravel.uasset": ([], b""),
    })
    (car,) = catalogue.cars(tables)
    assert car == {"id": "ExampleOne", "folder": "ExampleRallyCar", "make": "Example", "model": "One Rally2",
                   "name": "Example One Rally2", "year": 2021, "class": "Rally2", "drivetrain": "AWD",
                   "engine": "Inline4", "gearbox": "Sequential5"}
    (stage,) = catalogue.stages(tables, known=["ExampleStage"], lengths={"ExampleStage": 1234.56})
    assert stage == {"id": "ExampleStage", "name": "Example Stage", "region": "Alsace", "surface": "gravel",
                     "variants": ["ExampleStageFullForward", "ExampleStageFullReverse"], "length": 1234.6}


# ------------------------------------------------------------------ cars


def _skeleton(names: list[str], bones: list[tuple[str, int, tuple, tuple]]) -> bytes:
    """A reference skeleton: bones (name, parent), then their transforms (rotation xyzw, translation, scale)."""
    out = struct.pack("<i", len(bones))
    for name, parent, _q, _t in bones:
        out += struct.pack("<iIi", names.index(name), 0, parent)
    out += struct.pack("<i", len(bones))
    for _n, _p, q, t in bones:
        out += struct.pack("<10d", *q, *t, 1.0, 1.0, 1.0)
    return bytes(7) + out + bytes(16)


def test_wheels_from_the_suspension_reference_pose():
    names = ["Root", "Root_Suspension", "EXT_FL_Tire", "EXT_FR_Tire", "EXT_RL_Tire", "EXT_RR_Tire"]
    half = np.sqrt(0.5)
    turn = (0.0, 0.0, half, half)  # 90 degrees about Z: the parent's X becomes the mesh's Y
    data = _skeleton(names, [
        ("Root", -1, (0, 0, 0, 1), (0, 0, 0)),
        ("Root_Suspension", 0, turn, (0, 0, 30.0)),
        ("EXT_FL_Tire", 1, (0, 0, 0, 1), (130.0, -80.0, 3.0)),
        ("EXT_FR_Tire", 1, (0, 0, 0, 1), (130.0, 80.0, 3.0)),
        ("EXT_RL_Tire", 1, (0, 0, 0, 1), (-130.0, -80.0, 3.0)),
        ("EXT_RR_Tire", 1, (0, 0, 0, 1), (-130.0, 80.0, 3.0)),
    ])
    centres = cars.wheel_centres(cars.reference_pose(data, names))
    assert centres is not None
    assert np.allclose(centres[0], [80.0, 130.0, 33.0]) and np.allclose(centres[3], [-80.0, -130.0, 33.0])


def test_a_panel_goes_where_the_collision_skin_seats_it():
    own = {"Root_Hood": (np.array([0, 0, 0, 1.0]), np.zeros(3))}
    seats = {"Root_Hood": (np.array([0, 0, 0, 1.0]), np.array([0.0, 120.0, 80.0]))}
    hood = np.array([[10.0, 0.0, 0.0], [0.0, 5.0, -2.0]])
    assert np.allclose(cars.place_panel(hood, own, seats), hood + [0, 120, 80])
    assert np.allclose(cars.place_panel(hood, {}, seats), hood)  # a panel already in the car's space


def _box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    p = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=np.float64)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                  [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return p, f


def test_a_car_in_the_viewers_axes_and_its_file():
    centres = np.array([[80.0, 130.0, 33.0], [-80.0, 130.0, 33.0], [80.0, -130.0, 33.0], [-80.0, -130.0, 33.0]])
    body, bf = _box((-90.0, -200.0, 10.0), (90.0, 200.0, 140.0))
    lamp, lf = _box((50.0, -205.0, 60.0), (70.0, -200.0, 70.0))  # rear left
    tyre, tf = _box((-11.0, -33.0, -33.0), (11.0, 33.0, 33.0))
    shape = cars.build_shape([("/Game/V/SK_Body", body, bf), ("/Game/V/SK_Lights_RL", lamp, lf)],
                             [("/Game/VehiclesShared/Tires/T/SM_T", tyre, tf)], centres, 33.0)
    assert shape is not None
    assert shape.length == pytest.approx(4.05) and shape.width == pytest.approx(1.82) and shape.height == pytest.approx(1.4)
    fl, fr, rl, rr = shape.wheels
    assert fl == pytest.approx([-0.8, 0.33, 1.3, 0.33]) and fr[0] == pytest.approx(0.8) and rl[2] == pytest.approx(-1.3)
    assert shape.lights and shape.lights[0][0] < 0 and shape.lights[0][2] < -1.9  # rear, left (x right is +)
    kinds = [m["kind"] for m in shape.materials]
    assert set(kinds) == {"paint", "taillight", "tyre"}
    card = {"id": "ExampleRallyCar", "row": "ExampleOne", "name": "Example One", "make": "Example", "model": "One", "year": 2021}
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.h3dcars"
        cars.pack([(card, shape)], path)
        header, blobs = cars.read_pack(path)
    (entry,) = header["cars"]
    assert header["format"] == "heat3d-cars" and header["version"] == 2 and header["game"] == "assetto-corsa-rally"
    assert entry["key"] == "ExampleRallyCar" and entry["aliases"] == ["Example One", "ExampleOne"]
    roles = [p["role"] for p in entry["lods"][0]["parts"]]
    assert roles == ["body", "wheel", "wheel", "wheel", "wheel"]
    body_piece = entry["lods"][0]["parts"][0]["pieces"][0]
    v = np.frombuffer(blobs[0], "<i2", count=3 * body_piece["vertices"], offset=body_piece["vertexAt"]).reshape(-1, 3)
    assert v[:, 1].min() == pytest.approx(100, abs=1) and v[:, 2].max() == pytest.approx(2000, abs=1)


def test_the_blueprints_meshes():
    found = cars.meshes_of([
        "/Game/Vehicles/G/Car/Deformable/SK_Body", "/Game/Vehicles/G/Car/Deformable/SK_Door_FL",
        "/Game/Vehicles/G/Car/DeformableCollider/SK_ColliderSkin", "/Game/Vehicles/G/Car/Animated/SK_Suspension",
        "/Game/Vehicles/G/Car/Static/SM_ExtWindow_F", "/Game/Vehicles/G/Car/Static/SM_ExtWindowFParticles",
        "/Game/VehiclesShared/Tires/T0/SM_T0", "/Game/VehiclesShared/Rims/R0/SM_R0Coverage", "/Game/VehiclesShared/Rims/R0/SM_R0",
        "/Game/VehiclesShared/Discs/D0/SM_D0",
    ])
    assert found.body == ["/Game/Vehicles/G/Car/Deformable/SK_Body", "/Game/Vehicles/G/Car/Deformable/SK_Door_FL"]
    assert found.glass == ["/Game/Vehicles/G/Car/Static/SM_ExtWindow_F"]
    assert found.collider.endswith("SK_ColliderSkin") and found.suspension.endswith("SK_Suspension")
    assert found.rim.endswith("SM_R0") and found.tyre.endswith("SM_T0") and found.disc.endswith("SM_D0")
