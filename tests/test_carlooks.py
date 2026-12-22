"""
The cars' looks on made-up bytes laid out the way the game lays them out: material slots and
sections, UVs and normals, material instance parameters, texture levels, normal maps, and the
textured car file (version 3). No game data.
"""

from __future__ import annotations

import io
import json
import struct
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from heat3d_ext_acrally import carlooks, cars


def _package(names, imports, data, *, kind="/Script/Engine.MaterialInstanceConstant", path="/Game/M/MI_Example"):
    return SimpleNamespace(
        path=path, names=names, imports=imports, exports=[0], imported_packages=imports,
        class_name=lambda e: kind, export_data=lambda e: data,
        reference=lambda ref: ("import", (imports[-ref - 1],)) if -len(imports) <= ref < 0 else ("none", (None,)),
    )


# ------------------------------------------------------------------ slots and sections


def test_material_slots_from_the_mesh_array():
    imports = ["/Game/M/MI_Paint", "/Game/M/MI_Glass"]
    slots = b"".join(struct.pack("<i", ref) + bytes(40) for ref in (-1, -2))
    data = bytes(32) + struct.pack("<i", 2) + slots + bytes(16)
    assert carlooks.material_slots(_package([], imports, data), data) == imports


def test_material_slots_of_a_static_mesh():
    imports = ["/Game/T/T_Unused", "/Game/M/MI_Rim"]
    data = bytes(12) + b"\x00\x0b" + struct.pack("<i", -2) + bytes(8) + b"\x80\x0b\x01" + struct.pack("<i", -2) + bytes(8)
    assert carlooks.material_slots(_package([], imports, data), data) == ["/Game/M/MI_Rim", "/Game/M/MI_Rim"]


def test_sections_chain_from_the_first_face_to_the_last():
    def section(slot, base, count):
        return struct.pack("<HHII", 0x0105, slot, base, count)

    data = b"\xaa" * 64 + section(0, 0, 2) + b"\xbb" * 20 + section(1, 6, 3) + b"\xcc" * 16
    found = carlooks.skeletal_sections(data, faces=5, before=len(data), slots=2)
    assert [(s.slot, s.first_face, s.faces) for s in found] == [(0, 0, 2), (1, 2, 3)]
    assert carlooks.skeletal_sections(data, faces=6, before=len(data), slots=2) == []  # no chain reaches face 6


def test_uvs_and_normals_after_the_positions():
    n, channels = 3, 3
    tangents = np.zeros((n, 2, 4), "<i2")
    tangents[:, 0, 0] = 32767  # tangent along x
    tangents[:, 1, 2] = 32767  # normal along z
    uv = np.arange(n * channels * 2, dtype="<f4").reshape(n, channels, 2) / 10
    data = (bytes(10) + struct.pack("<H", 0) + struct.pack("<IIII", channels, n, 1, 0)
            + struct.pack("<ii", 16, n) + tangents.tobytes() + struct.pack("<ii", 8, n * channels) + uv.tobytes())
    found = carlooks.skeletal_attributes(data, position_end=10, vertices=n)
    assert found.uvs == pytest.approx(uv[:, 0, :])
    assert found.livery == pytest.approx(uv[:, carlooks.LIVERY_UV, :])  # the livery's own channel
    assert found.normals == pytest.approx(np.tile([0.0, 0.0, 1.0], (n, 1)))
    assert carlooks.skeletal_attributes(data, position_end=10, vertices=4).uvs is None


# ------------------------------------------------------------------ material instances


def _element(name: int, value: bytes, head: bytes = b"\x00\x07") -> bytes:
    return head + b"\x00\x07" + struct.pack("<II", name, 0) + b"\x00" + struct.pack("<i", -1) + value + bytes(16)


def test_material_instance_parameters_and_switches():
    names = ["None", "Roughness", "VehicleBaseCoat_AlbedoColor", "VehicleLivery_AlbedoMask", "VehicleBaseCoat_Enable", "/Game/T/T_Livery"]
    imports = ["/Game/T/T_Livery", "/Game/M/M_CarPaint"]
    data = (bytes(8)
            + struct.pack("<i", 1) + _element(1, struct.pack("<f", 0.3))
            + struct.pack("<i", 1) + _element(2, struct.pack("<4f", 1.0, 0.5, 0.25, 1.0))
            + struct.pack("<i", 1) + _element(3, struct.pack("<i", -1))
            + b"\x00\x09\x01" + b"\x00\x07" + struct.pack("<II", 4, 0) + b"\x00" + struct.pack("<i", -1) + bytes(24))
    params = carlooks.material_params(_package(names, imports, data))
    assert params.scalars == {"Roughness": pytest.approx(0.3)}
    assert params.vectors["VehicleBaseCoat_AlbedoColor"] == pytest.approx((1.0, 0.5, 0.25, 1.0))
    assert params.textures == {"VehicleLivery_AlbedoMask": "/Game/T/T_Livery"}
    assert params.switches == {"VehicleBaseCoat_Enable": True}
    assert params.parent == "/Game/M/M_CarPaint"
    child = carlooks.MaterialParams("/Game/M/MI_Child", "/Game/M/MI_Example", scalars={"Roughness": 0.6})
    merged = child.merged(params)
    assert merged.scalars["Roughness"] == 0.6 and merged.textures == params.textures and merged.parent == "/Game/M/M_CarPaint"


# ------------------------------------------------------------------ textures


def test_texture_levels_with_their_bytes_inline():
    name = "PF_DXT1"
    tag = struct.pack("<i", len(name) + 1) + name.encode() + b"\0"
    head = bytes(8) + struct.pack("<iii", 64, 64, 1) + tag + struct.pack("<i", 0) + struct.pack("<i", 2) + struct.pack("<i", 0)
    payload_at = len(head)
    data = head + b"\x55" * 32 + struct.pack("<iii", 64, 64, 1) + struct.pack("<i", 1) + struct.pack("<iii", 32, 32, 1)
    entries = [(payload_at, 32, 0x40), (0, 512, 0)]
    assert carlooks._mips(data, [name], entries) == (name, [(0, 64, 64), (1, 32, 32)])


def test_normal_maps_turn_green_up_and_rebuild_blue():
    image = np.zeros((2, 2, 4), np.uint8)
    image[:, :, 0] = 128
    image[0, 0, 1] = 0  # DirectX: green 0 is "up" on screen ...
    image[0, 1, 1] = 128
    out = carlooks.normal_map(image)
    assert out[0, 0, 1] == 255 and out[0, 0, 2] == pytest.approx(128, abs=2)  # ... glTF: green 255
    assert out[0, 1, 2] == 255 and (out[:, :, 3] == 255).all()


# ------------------------------------------------------------------ the textured car file


class _Looks:
    """Material instances and pixels as `carlooks.Looks` gives them, made up."""

    def __init__(self):
        livery = np.zeros((64, 64, 4), np.uint8)
        livery[:, :32] = 255  # white livery on the left half, the coat on the right
        cut = np.full((64, 64, 4), 255, np.uint8)
        cut[:, 32:, 0] = 0  # the decal's right half cut away
        flat = np.full((16, 16, 4), 128, np.uint8)
        self.images = {"/Game/T/T_Livery": livery, "/Game/T/T_Decal": np.full((64, 64, 4), 200, np.uint8),
                       "/Game/T/T_DecalORM": cut, "/Game/T/T_DecalN": flat}
        self.table = {
            "/Game/M/MI_Paint": carlooks.MaterialParams(
                "/Game/M/MI_Paint", "/Game/M/M_CarPaint", {"VehicleLivery_AlbedoMask": "/Game/T/T_Livery"},
                {"VehicleBaseCoat_Roughness": 0.3}, {"VehicleBaseCoat_AlbedoColor": (1.0, 0.0, 0.0, 1.0)},
                {"VehicleBaseCoat_Enable": True}),
            "/Game/M/MI_Decals": carlooks.MaterialParams(
                "/Game/M/MI_Decals", "/Game/M/M_CarDecals",
                {"AlbedoTexture": "/Game/T/T_Decal", "OpacityRoughnessMetallicTexture": "/Game/T/T_DecalORM",
                 "NormalAOTexture": "/Game/T/T_DecalN"}),
            "/Game/M/MI_DecalsPainted": carlooks.MaterialParams(
                "/Game/M/MI_DecalsPainted", "/Game/M/M_CarDecals",
                {"AlbedoTexture": "/Game/T/T_Livery", "OpacityRoughnessMetallicTexture": "/Game/T/T_DecalORM",
                 "NormalAOTexture": "/Game/T/T_DecalN"},
                vectors={"VehicleBaseCoat_AlbedoColor": (1.0, 0.0, 0.0, 1.0)}, switches={"AlbedoAsLiveryTexture": True}),
            "/Game/M/MI_Glass": carlooks.MaterialParams(
                "/Game/M/MI_Glass", "/Game/M/M_CarExternalGlass", vectors={"TransmissionColor": (0.2, 0.2, 0.25, 1.0)}),
        }
        self.forgotten = 0

    def params(self, name):
        return self.table.get(name)

    def pixels(self, name, largest):
        return self.images.get(name)

    def forget(self):
        self.forgotten += 1


def _box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=np.float64)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]], dtype=np.int64)
    return v, f


def _shape(looks):
    centres = np.array([[80.0, 130.0, 33.0], [-80.0, 130.0, 33.0], [80.0, -130.0, 33.0], [-80.0, -130.0, 33.0]])
    v, f = _box((-90.0, -200.0, 10.0), (90.0, 200.0, 140.0))
    uv = np.stack([np.linspace(0, 1, len(v)), np.linspace(1, 0, len(v))], axis=1).astype(np.float32)
    livery = (uv[:, ::-1] * 0.5).astype(np.float32)
    body = cars.MeshIn("/Game/V/SK_Body", v, f, uvs=uv, livery_uvs=livery,
                       slots=["/Game/M/MI_Paint", "/Game/M/MI_Decals", "/Game/M/MI_DecalsPainted", "/Game/M/MI_Glass"],
                       slot_of=np.array([0] * 7 + [2] + [1] * 2 + [3] * 2))
    tyre, tf = _box((-11.0, -33.0, -33.0), (11.0, 33.0, 33.0))
    return cars.build_shape([body], [("/Game/VehiclesShared/Tires/T/SM_T", tyre, tf)], centres, 33.0, looks=looks), uv, livery


def test_the_textured_car_file():
    looks = _Looks()
    shape, uv, livery = _shape(looks)
    assert shape is not None
    cards = [{"id": f"ExampleRallyCar{k}", "name": f"Example {k}", "make": "Example", "model": str(k), "year": 2021} for k in (1, 2)]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.h3dcars"
        cars.pack([(cards[0], shape), (cards[1], shape)], path, looks=looks)
        raw = path.read_bytes()
        header, blobs = cars.read_pack(path)
    assert raw[:8] == b"H3DCARS3" and header["version"] == 3 and looks.forgotten == 2
    (n,) = struct.unpack_from("<I", raw, 8)
    assert json.loads(raw[12 : 12 + n]) == header
    first, second = header["cars"]
    assert first["images"] and [i["at"] for i in first["images"]] == [i["at"] for i in second["images"]]  # written once
    from PIL import Image

    for img in first["images"]:
        assert img["at"] % 4 == 0 and img["at"] + img["bytes"] <= first["dataAt"]
        with Image.open(io.BytesIO(raw[img["at"] : img["at"] + img["bytes"]])) as im:
            assert im.size == (img["width"], img["height"])
            assert im.format == {"image/jpeg": "JPEG", "image/png": "PNG"}[img["mime"]]
    by_name = {m["name"]: m for m in first["materials"]}
    assert not any(k.startswith("_") for m in first["materials"] for k in m)
    paint = by_name["MI_Paint"]
    assert paint["kind"] == "paint" and first["images"][paint["texture"]]["mime"] == "image/jpeg"
    assert paint["colour"] == pytest.approx([1.0, 0.5, 0.5], abs=0.02)  # half white livery, half red coat
    assert paint["roughness"] == pytest.approx(0.3) and paint["uvSet"] == 1  # the livery's UVs
    decal = by_name["MI_Decals"]
    assert decal["kind"] == "decal" and decal["alphaMode"] == "MASK" and decal["doubleSided"] and "uvSet" not in decal
    painted = by_name["MI_DecalsPainted"]  # its albedo is the livery: drawn as the paint is, uncut
    assert painted["uvSet"] == 1 and "alphaMode" not in painted and "normalTexture" not in painted
    assert painted["texture"] == paint["texture"]
    assert first["images"][decal["texture"]]["mime"] == "image/png"
    assert "normalTexture" in decal and "mrTexture" in decal
    glass = by_name["MI_Glass"]
    assert glass["kind"] == "glass" and glass["alphaMode"] == "BLEND" and glass["doubleSided"] and "texture" not in glass
    body, *wheels = first["lods"][0]["parts"]
    piece = body["pieces"][0]
    assert piece["uvAt"] % 4 == 0 and piece["normalAt"] >= 0
    got = np.frombuffer(blobs[0], "<f4", count=2 * piece["vertices"], offset=piece["uvAt"]).reshape(-1, 2)
    assert sorted(map(tuple, got.round(4))) == sorted(map(tuple, uv.round(4)))
    assert piece["uv2At"] % 4 == 0
    got2 = np.frombuffer(blobs[0], "<f4", count=2 * piece["vertices"], offset=piece["uv2At"]).reshape(-1, 2)
    assert sorted(map(tuple, got2.round(4))) == sorted(map(tuple, livery.round(4)))
    assert all(p["uvAt"] == -1 and p["uv2At"] == -1 for w in wheels for p in w["pieces"])  # the tyre has no UVs
    faces = sum(p["faces"] for p in body["pieces"])
    assert faces == 12 and sum(c for p in body["pieces"] for _, c in p["groups"]) == 12


def test_without_looks_the_file_stays_version_2():
    shape, _, _ = _shape(None)
    card = {"id": "ExampleRallyCar", "name": "Example", "make": "Example", "model": "One", "year": 2021}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.h3dcars"
        cars.pack([(card, shape)], path)
        raw = path.read_bytes()
        header, _ = cars.read_pack(path)
    (entry,) = header["cars"]
    assert raw[:8] == b"H3DCARS2" and header["version"] == 2 and "images" not in entry
    assert all("uvAt" not in p and "uv2At" not in p for part in entry["lods"][0]["parts"] for p in part["pieces"])
    assert all("texture" not in m for m in entry["materials"])


def test_shrinking_keeps_colour_where_alpha_is_zero():
    # Alpha here is data (a mask), not opacity: Pillow alone would weight the colour by it and turn it black.
    from PIL import Image

    rgba = np.zeros((64, 64, 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 200, 120, 40
    for small in (carlooks._fit(rgba, (16, 16)),
                  np.asarray(carlooks.resize_bands(Image.fromarray(rgba), (16, 16), Image.LANCZOS))):
        assert small.shape == (16, 16, 4) and small[..., 3].max() == 0
        assert np.abs(small[..., :3].astype(int) - [200, 120, 40]).max() <= 1
