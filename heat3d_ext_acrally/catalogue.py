"""
The game's own list of its cars and stages, for `catalogue.json`.

Read from the game's data tables under `Data/Database/Main/` and its string
tables under `Data/Localization/ContentTexts/`:

- `CarSelection/DT_Cars`: a row per car. Its values are the game's own
  structs (no schema ships for them), read by what they hold: each choice is
  a row handle - a table name and a row name (`Manufacturers` -> `Lancia`,
  `CarsClasses` -> `Rally2`, `WheelDrives` -> `Four`, `EngineTypes`,
  `EnginePositions`, `Inductions`, `GearsTypes`) - the model's year as a
  32-bit integer, the car's Blueprint as a soft path
  (`/Game/Data/Vehicles/<Folder>/BC_<Car>`), and its name as a localised
  text whose key (`CARNAME_...`) the string table `ST_Cars` resolves.
- `TrackSelection/DT_Tracks`: a row per stage: its name's key
  (`TRACK_STAGE_...`, resolved by `ST_Track`), its level (`Levels` ->
  `<Stage>`), its location (`TracksLocations` -> `Alsace`) and its variants
  (`TracksVariants` -> `<Stage>FullForward`, `...Cut1Reverse`, ...).

The surface is not in those rows; it is taken from the stage's environment:
the material folders it ships (`AsphaltMaterial`, `GravelMaterial`, snow).
"""

from __future__ import annotations

import re
import struct

CARS_TABLE = "/data/database/main/carselection/dt_cars.uasset"
TRACKS_TABLE = "/data/database/main/trackselection/dt_tracks.uasset"
CARS_TEXT = "/data/localization/contenttexts/st_cars.uasset"
TRACK_TEXT = "/data/localization/contenttexts/st_track.uasset"

_WHEELS = {"Four": "AWD", "Front": "FWD", "Rear": "RWD"}
_SURFACES = ("asphalt", "gravel", "snow")


def _open(packages, suffix: str):
    path = next((p for p in packages.store.files if p.endswith(suffix)), None)
    package = packages.open(path) if path else None
    if package is None or not package.exports:
        return None, b""
    return package, package.export_data(package.exports[0])


def _fstring(data: bytes, at: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<i", data, at)
    at += 4
    if n >= 0:
        if n > 4096 or at + n > len(data):
            raise ValueError("not a string")
        raw = data[at : at + n]
        if n and raw[-1] != 0:
            raise ValueError("not a string")
        return raw[:-1].decode("latin-1"), at + n
    n = -n
    if n > 4096 or at + 2 * n > len(data):
        raise ValueError("not a string")
    return data[at : at + 2 * n - 2].decode("utf-16-le"), at + 2 * n


def string_table(data: bytes, *, search: int = 64) -> dict[str, str]:
    """A string table's entries (key -> text): a count, then key and text strings in turn."""
    for start in range(0, min(search, len(data) - 8)):
        (count,) = struct.unpack_from("<i", data, start)
        if not 0 < count < 100_000:
            continue
        out: dict[str, str] = {}
        at = start + 4
        try:
            for _ in range(count):
                key, at = _fstring(data, at)
                text, at = _fstring(data, at)
                if not key or not key.isprintable():
                    raise ValueError("not a key")
                out[key] = text
        except (ValueError, struct.error, UnicodeDecodeError):
            continue
        return out
    return {}


def _names_at(package, data: bytes) -> dict[int, str]:
    """Every place an FName of the package's name map appears (index, number 0), by offset."""
    names = package.names
    out: dict[int, str] = {}
    for at in range(0, len(data) - 7):
        index, number = struct.unpack_from("<iI", data, at)
        if number == 0 and 0 <= index < len(names):
            out[at] = names[index]
    return out


def _handles(found: dict[int, str], tables: set[str], start: int, end: int) -> list[tuple[str, str]]:
    """Row handles (table name, row name) between `start` and `end`."""
    return [(name, found[at + 8]) for at, name in sorted(found.items()) if start <= at < end and name in tables and at + 8 in found]


def _surface(store_files, stage: str, region: str) -> str | None:
    def counts(folder: str) -> dict[str, int]:
        key = f"/content/environments/{folder}/"
        c = {s: 0 for s in _SURFACES}
        for path in store_files:
            if key in path:
                tail = path.split(key, 1)[1]
                for s in _SURFACES:
                    c[s] += s in tail
        return c

    for folder in (stage.lower(), f"{region.lower()}shared"):
        c = counts(folder)
        if any(c.values()):
            return max(c, key=lambda s: c[s])
    return None


def cars(packages) -> list[dict]:
    """Every car of `DT_Cars`: id, folder, make, model, year, class, drivetrain, engine."""
    package, data = _open(packages, CARS_TABLE)
    if package is None:
        return []
    _, text_data = _open(packages, CARS_TEXT)
    texts = string_table(text_data) if text_data else {}
    found = _names_at(package, data)
    rows = sorted(at for at, name in found.items() if name == "Manufacturers" and at + 8 in found)
    tables = {"Manufacturers", "EngineTypes", "EnginePositions", "Inductions", "WheelDrives", "GearsTypes", "CarsClasses"}
    out = []
    for k, at in enumerate(rows):
        end = rows[k + 1] - 16 if k + 1 < len(rows) else len(data)
        row_id = found.get(at - 12) or found.get(at - 8)
        if row_id is None:
            continue
        chosen = dict(_handles(found, tables, at, end))
        segment = data[at:end]
        year = next(
            (v for o in range(0, len(segment) - 3) if 1940 <= (v := struct.unpack_from("<i", segment, o)[0]) <= 2035),
            None,
        )
        key = re.search(rb"CARNAME_[A-Z0-9_]+", segment)
        blueprint = next((n for o, n in found.items() if at <= o < end and n.startswith("/Game/Data/Vehicles/") and "/BC_" in n), None)
        if blueprint is None:
            blueprint = next((n for n in package.names if n.startswith("/Game/Data/Vehicles/") and "/BC_" in n and row_id.lower() in n.lower()), None)
        make = texts.get(f"MANUFACTURER_{chosen.get('Manufacturers', '').upper()}") or chosen.get("Manufacturers")
        model = texts.get(key.group().decode()) if key else None
        car = {
            "id": row_id,
            "folder": blueprint.split("/")[4] if blueprint else None,
            "make": make,
            "model": model,
            "name": " ".join(x for x in (make, model) if x and not (model or "").startswith(make or "\0")) or row_id,
            "year": year,
            "class": chosen.get("CarsClasses"),
            "drivetrain": _WHEELS.get(chosen.get("WheelDrives", ""), chosen.get("WheelDrives")),
            "engine": chosen.get("EngineTypes"),
            "enginePosition": chosen.get("EnginePositions"),
            "induction": chosen.get("Inductions"),
            "gearbox": chosen.get("GearsTypes"),
        }
        out.append({k: v for k, v in car.items() if v is not None})
    return out


def stages(packages, *, known: list[str] | None = None, lengths: dict[str, float] | None = None) -> list[dict]:
    """
    Every stage of `DT_Tracks`: id (its level), name, region, surface, variants, length if given. With
    `known` (the levels the install has), a row whose level is not one of them is matched to the one
    level of its location (the ice school's row names a test level).
    """
    package, data = _open(packages, TRACKS_TABLE)
    if package is None:
        return []
    _, text_data = _open(packages, TRACK_TEXT)
    texts = string_table(text_data) if text_data else {}
    found = _names_at(package, data)
    keys = [(m.start(), m.group().decode()) for m in re.finditer(rb"TRACK_(?:STAGE|TEST)_[A-Z0-9_]+(?=\x00)", data)]
    out = []
    for k, (at, key) in enumerate(keys):
        end = keys[k + 1][0] if k + 1 < len(keys) else len(data)
        handles = _handles(found, {"Levels", "TracksLocations", "TracksVariants"}, at, end)
        level = next((r for t, r in handles if t == "Levels"), None)
        location = next((r for t, r in handles if t == "TracksLocations"), None)
        variants = [r for t, r in handles if t == "TracksVariants"]
        if level is None:
            continue
        # Some rows name the level with a typo (`WelesS3...`); the stage's own level is the one that exists.
        stage = re.sub(r"^Weles", "Wales", level)
        if known and stage not in known:
            same = [s for s in known if location and s.lower().startswith(location.lower())]
            if len(same) != 1:
                continue
            stage = same[0]
        region_key = {"MonteCarlo": "MONTECARLO", "Greece": "GRECE"}.get(location or "", (location or "").upper())
        entry = {
            "id": stage,
            "name": texts.get(key),
            "region": texts.get(f"TRACK_LOCATION_{region_key}") or location,
            "surface": _surface(packages.store.files, stage, location or ""),
            "variants": sorted({re.sub(r"^Weles", "Wales", v) for v in variants}),
        }
        if lengths and stage in lengths:
            entry["length"] = round(lengths[stage], 1)
        out.append({k: v for k, v in entry.items() if v not in (None, [])})
    return out


def catalogue(packages, *, extractor: str, known: list[str] | None = None, lengths: dict[str, float] | None = None) -> dict:
    return {
        "format": "heat3d-catalogue",
        "version": 1,
        "game": "assetto-corsa-rally",
        "extractor": extractor,
        "cars": cars(packages),
        "stages": stages(packages, known=known, lengths=lengths),
    }
