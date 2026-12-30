"""
A model placed often stays itself in a course, in the game's own levels of detail (3DHeat-GameFiles `placedkinds`):
the same triangles in the same places as the course that melts every copy into one mesh. Made-up meshes only.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from heat3d_ext_acrally.acrally import Placement, Stage
from heat3d_ext_acrally.acrallycourse import frames, write_course
from heat3d_gamefiles import lodcells as L
from heat3d_gamefiles.placedkinds import distance_of_screen_size


def _lod(p, f):
    return SimpleNamespace(positions=np.asarray(p, np.float32), faces=np.asarray(f, np.int64), uvs=None, sections=[])


def _drum(n):
    """A drum 100 cm across and 90 high, standing 30 cm off its own origin, n sides: 2 n wall and n lid triangles."""
    a = np.arange(n) / n * 2 * np.pi
    ring = np.stack([30 + 50 * np.cos(a), 50 * np.sin(a)], 1)
    p = np.concatenate([np.c_[ring, np.zeros(n)], np.c_[ring, np.full(n, 90.0)], [[30, 0, 90]]])
    i, j = np.arange(n), (np.arange(n) + 1) % n
    return _lod(p, np.concatenate([np.stack([i, n + j, j], 1), np.stack([i, n + i, n + j], 1), np.stack([n + i, np.full(n, 2 * n), n + j], 1)]))


SHELF = {
    "/game/track/sm_track_road": SimpleNamespace(lods=[_lod([[-5000, -500, 0], [5000, -500, 0], [5000, 500, 0], [-5000, 500, 0]], [[0, 1, 2], [0, 2, 3]])], screen_sizes=[]),
    "/game/props/sm_drum": SimpleNamespace(lods=[_drum(128), _drum(32), _drum(8)], screen_sizes=[2.0, 0.5, 0.1]),
    "/game/props/sm_crate": SimpleNamespace(lods=[_drum(4)], screen_sizes=[2.0]),
}


def _matrix(x, y, turn, scale=(1.0, 1.0, 1.0)):
    m = np.eye(4)
    c, s = np.cos(turn), np.sin(turn)
    m[:3, :3] = np.diag(scale) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
    m[3, :3] = [x, y, 0]
    return m


COPIES = [_matrix(-4000 + 800 * k, 700, 0.3 * k, (1.0, -1.0 if k == 3 else 1.0, 1.0 + 0.05 * k)) for k in range(10)]


@pytest.fixture(scope="module", params=[0, 5], ids=["x, z", "swapped and mirrored"])
def courses(request, tmp_path_factory):
    monkey = pytest.MonkeyPatch()
    import heat3d_ext_acrally.acrallycourse as course

    monkey.setattr(course, "ground_kind", lambda mesh: "road" if "track" in mesh.lower() else None)
    frame = frames()[request.param]
    stage = Stage("made", [Placement("/Game/Track/SM_Track_Road", np.eye(4))])
    stage.placed += [Placement("/Game/Props/SM_Drum", m) for m in COPIES] + [Placement("/Game/Props/SM_Crate", _matrix(0, -900, 0))]
    # Out of the band: in neither course.
    stage.placed.append(Placement("/Game/Props/SM_Drum", _matrix(0, 90000, 0)))
    shelf = SimpleNamespace(get=lambda path: SHELF.get(path.lower()), failed={})
    route = np.array([[x, 0.0, 0.0, 1.0] for x in np.linspace(-5000, 5000, 60)]) @ frame[:, :3]
    out = {}
    for how in ("placed", "melted"):
        path = tmp_path_factory.mktemp("made") / f"{how}.glb"
        args = SimpleNamespace(margin=20.0, no_textures=True, texture_size=512, no_placed=False, trees=False, detail_budget=None, no_lod_steps=how == "melted")
        assert write_course(None, shelf, stage, frame, route, path, args) == 0
        out[how] = L.read_glb(path)
    monkey.undo()
    return out


def _corners(doc, b, prim):
    p = L._raw(doc, b, prim["attributes"]["POSITION"]).astype(np.float64)
    return p[L._raw(doc, b, prim["indices"]).reshape(-1)].reshape(-1, 3, 3)


def _copies(doc, b, node, prim):
    at = node["extensions"]["EXT_mesh_gpu_instancing"]["attributes"]
    rows = np.stack([L._raw(doc, b, at[f"_ROW{r}"]) for r in range(3)], axis=1).astype(np.float64)
    local = _corners(doc, b, prim)
    return np.concatenate([local @ m[:, :3].T + m[:, 3] for m in rows])


def test_the_copies_are_the_triangles_the_melted_course_has(courses):
    doc, b = courses["placed"]
    nodes = [n for n in doc["nodes"] if n.get("extras", {}).get("kind") == "sm_drum"]
    assert sum(n["extras"]["count"] for n in nodes) == len(COPIES)
    placed = np.concatenate([_copies(doc, b, n, doc["meshes"][n["mesh"]]["primitives"][0]) for n in nodes])
    old, ob = courses["melted"]
    melted = np.concatenate([_corners(old, ob, m["primitives"][0]) for m in old["meshes"] if m["name"] == "structure:props"])
    # The melted course has the two models in one part, and the far copies' coarser shapes: all are near here.
    crate = 12
    assert len(melted) == len(placed) + crate
    # By their middles: every placed triangle is one of the melted ones.
    grid = {tuple(r) for r in np.round(melted.mean(axis=1), 2)}
    near = lambda r: any((round(r[0] + i, 2), round(r[1] + j, 2), round(r[2] + k, 2)) in grid for i in (-0.01, 0, 0.01) for j in (-0.01, 0, 0.01) for k in (-0.01, 0, 0.01))  # noqa: E731
    assert all(near(r) for r in placed.mean(axis=1))


def test_each_level_is_drawn_as_far_as_the_game_draws_it(courses):
    doc, _ = courses["placed"]
    x = next(n for n in doc["nodes"] if n.get("extras", {}).get("kind") == "sm_drum")["extras"]
    assert x["triangles"] == [384, 96, 24] and x["levels"] == ["LOD0", "LOD1", "LOD2"] and x["drawAs"] == "structure"
    radius = float(np.linalg.norm([1.0, 1.0, 0.9])) / 2
    # The next level starts at half and at a tenth of the view's height.
    size = np.median([1.0 + 0.05 * k for k in range(9)])
    assert x["lodDistances"] == pytest.approx([distance_of_screen_size(radius, s) * size for s in (0.5, 0.1)], abs=0.02)
    assert "lodSource" not in x


def test_normals_point_out_of_the_model(courses):
    doc, b = courses["placed"]
    node = next(n for n in doc["nodes"] if n.get("extras", {}).get("kind") == "sm_drum")
    prim = doc["meshes"][node["mesh"]]["primitives"][0]
    p = L._raw(doc, b, prim["attributes"]["POSITION"]).astype(np.float64)
    n = L._raw(doc, b, prim["attributes"]["NORMAL"]).astype(np.float64)[:, :3]
    out = p - [0, 0.45, 0]
    assert (np.einsum("ij,ij->i", n[:, [0, 2]], out[:, [0, 2]]) >= 0).mean() > 0.95
    lid = p[:, 1] > 0.85
    assert (n[lid][:, 1] > 0).all()


def test_a_single_small_model_stays_in_the_mesh(courses):
    doc, _ = courses["placed"]
    assert {n["extras"]["kind"] for n in doc["nodes"] if "extensions" in n} == {"sm_drum"}
    assert any(n["name"] == "structure:props" for n in doc["nodes"]) and any(n["name"].startswith("ground:road") for n in doc["nodes"])
