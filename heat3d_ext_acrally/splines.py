"""
A stage's routes: the splines its physics engine drives along.

Each route of a stage is a `SplinesActor` (class `dmphysics.SplinesActor`)
in one of the stage's cells, with `DMSplineComponent`s named `CenterSpline`,
`LeftBorderSpline`, `RightBorderSpline` (the road's middle and edges),
`IdealSpline` (the line the game's drivers take), `ContourSpline` (a loop
round the whole area, not a route) and three empty pit-lane splines. Every
stage has two such actors, the same road run either way: one of them carries
a flag (its property slot 1, a byte, 1) the other lacks, taken here as the
reverse run. The splines run on a little past the start and finish; where a
run starts and ends is where its timing gates are (`baked.gates`).

A spline component's curve is its `SplineCurves` property (schema slot 2): a
struct whose first value, `Position`, is an `FInterpCurveVector` - an array
of points, each a property block `{InVal (float), OutVal, ArriveTangent,
LeaveTangent (three float64 each), InterpMode (a byte)}` - in the world
(centimetres, Z up; the components sit at the origin). The points are
Hermite keys about 20 m apart; `sample` evaluates the curve between them.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

from heat3d_gamefiles.unversioned import read_header

SPLINES_ACTOR = "/Script/dmphysics.SplinesActor"
SPLINE = "/Script/dmphysics.DMSplineComponent"
#: Sizes of the properties that may come before `SplineCurves` (slot 2) in a spline component.
_BEFORE = {0: 4, 1: 4}
#: An interp-curve point's values by slot: InVal, OutVal, ArriveTangent, LeaveTangent, InterpMode.
_POINT = {0: 4, 1: 24, 2: 24, 3: 24, 4: 1}


@dataclass
class Curve:
    keys: np.ndarray  # (n, 3) world, centimetres
    arrive: np.ndarray  # (n, 3)
    leave: np.ndarray  # (n, 3)

    def sample(self, per_key: int = 4) -> np.ndarray:
        """The curve as a polyline, `per_key` pieces between each pair of keys."""
        if len(self.keys) < 2:
            return self.keys.copy()
        t = np.arange(per_key, dtype=np.float64)[:, None] / per_key
        h00, h10, h01, h11 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t, -2 * t**3 + 3 * t**2, t**3 - t**2
        p0, p1 = self.keys[:-1, None, :], self.keys[1:, None, :]
        m0, m1 = self.leave[:-1, None, :], self.arrive[1:, None, :]
        pts = h00 * p0 + h10 * m0 + h01 * p1 + h11 * m1
        return np.vstack([pts.reshape(-1, 3), self.keys[-1:]])


def read_curve(data: bytes) -> Curve | None:
    """A spline component's `SplineCurves.Position`, or None if it has none (or it cannot be read)."""
    try:
        present, at = read_header(data, 0)
        for slot, is_zero in present:
            if slot == 2 and not is_zero:
                break
            if slot not in _BEFORE:
                return None
            if not is_zero:
                at += _BEFORE[slot]
        else:
            return None
        curves, at = read_header(data, at)  # FSplineCurves
        if not curves or curves[0] != (0, False):
            return None
        position, at = read_header(data, at)  # FInterpCurveVector
        if not position or position[0] != (0, False):
            return None
        (n,) = struct.unpack_from("<i", data, at)
        at += 4
        if not 0 < n < 1_000_000:
            return None
        values = np.zeros((3, n, 3))
        for i in range(n):
            point, at = read_header(data, at)
            for slot, is_zero in point:
                if slot not in _POINT:
                    return None
                if is_zero:
                    continue
                if 1 <= slot <= 3:
                    values[slot - 1, i] = struct.unpack_from("<3d", data, at)
                at += _POINT[slot]
    except (struct.error, IndexError):
        return None
    if not np.isfinite(values).all() or np.abs(values[0]).max() > 1e9:
        return None
    return Curve(values[0], values[1], values[2])


@dataclass
class Route:
    actor: str  # the SplinesActor's name
    center: Curve
    left: Curve | None = None
    right: Curve | None = None
    ideal: Curve | None = None
    reverse: bool | None = None  # the actor's flag; None when it could not be read


def _reverse_flag(data: bytes) -> bool | None:
    try:
        present, at = read_header(data, 0)
    except (struct.error, IndexError):
        return None
    slots = [slot for slot, _zero in present]
    if 0 in slots:
        return None  # an unknown property before the flag
    if 1 not in slots:
        return False
    is_zero = dict(present)[1]
    return False if is_zero else bool(data[at])


def routes(packages, stage_paths) -> list[Route]:
    """Every route of a stage (each `SplinesActor` with a centre spline), each once."""
    out: list[Route] = []
    seen: set[tuple] = set()
    for path in stage_paths:
        package = packages.open(path)
        if package is None:
            continue
        actors = [e for e in package.exports if package.class_name(e) == SPLINES_ACTOR]
        for actor in actors:
            found: dict[str, Curve] = {}
            for child in package.exports:
                if package.outer_export(child) is not actor or package.class_name(child) != SPLINE:
                    continue
                curve = read_curve(package.export_data(child))
                if curve is not None and len(curve.keys) >= 2:
                    found[child.name] = curve
            center = found.get("CenterSpline")
            if center is None:
                continue
            key = (len(center.keys), *np.round(center.keys[0], -1), *np.round(center.keys[-1], -1))
            if key in seen:
                continue
            seen.add(key)
            out.append(Route(actor.name, center, found.get("LeftBorderSpline"), found.get("RightBorderSpline"), found.get("IdealSpline"),
                             _reverse_flag(package.export_data(actor))))
    return out


def polyline(curve: Curve, frame: np.ndarray, *, per_key: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """A curve sampled in `frame` (rows `[p, 1] @ frame`), and each point's distance along it (metres)."""
    p = curve.sample(per_key)
    p = np.c_[p, np.ones(len(p))] @ frame[:, :3]
    d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    return p, d


def start_and_finish(line: np.ndarray, distance: np.ndarray, gate_list, *, lateral: float = 30.0) -> tuple[float, float]:
    """
    Where a run starts and finishes along its line (metres): at the first start gate (`RaceSector0`)
    along it, and at the last timing gate along it. The stage's variants and the run the other way
    have gates of their own on the same road, so no one family of gates is taken: the full run starts
    at the earliest start gate and ends at the furthest gate. The line's ends where there is none.
    """
    start, finish = None, None
    for g in gate_list:
        d2 = np.sum((line - np.asarray(g.position)) ** 2, axis=1)
        k = int(np.argmin(d2))
        if d2[k] > lateral * lateral:
            continue
        d = float(distance[k])
        if g.name == "RaceSector0" and (start is None or d < start):
            start = d
        if finish is None or d > finish:
            finish = d
    start = 0.0 if start is None else start
    if finish is None or finish <= start:
        finish = float(distance[-1])
    return start, finish


def route_card(route: Route, frame: np.ndarray, gate_list) -> dict:
    """A route for the course card: its centre line with distance, borders, ideal line, start and finish."""

    def xyz(p: np.ndarray) -> dict:
        return {"x": [round(float(v), 2) for v in p[:, 0]], "y": [round(float(v), 2) for v in p[:, 1]],
                "z": [round(float(v), 2) for v in p[:, 2]]}

    line, distance = polyline(route.center, frame)
    start, finish = start_and_finish(line, distance, gate_list)

    def at(d: float) -> list[float]:
        return [round(float(np.interp(d, distance, line[:, k])), 3) for k in range(3)]

    card = {
        "actor": route.actor,
        "direction": None if route.reverse is None else ("reverse" if route.reverse else "forward"),
        "length": round(float(distance[-1]), 1),
        "stageLength": round(finish - start, 1),
        "startDistance": round(start, 1),
        "finishDistance": round(finish, 1),
        "start": at(start),
        "finish": at(finish),
        "center": {**xyz(line), "distance": [round(float(v), 1) for v in distance]},
    }
    for key, curve in (("left", route.left), ("right", route.right), ("ideal", route.ideal)):
        if curve is not None:
            card[key] = xyz(polyline(curve, frame)[0])
    return card
