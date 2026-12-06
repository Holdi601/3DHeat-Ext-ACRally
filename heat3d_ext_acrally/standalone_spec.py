"""
The standalone app's description of this tool (app/spec.py): the Assetto
Corsa Rally install it reads, the checks before anything is exported, its
stages as the maps the app keeps current (each a whole stage, from the
install alone; new, changed and outdated ones are found by the manifest), the
car file and the catalogue as content, and a course around a recorded run as
a task. `python -m heat3d_ext_acrally.standalone_spec` runs the app from a
checkout; the release executables run the same.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import __version__
from .app.spec import Check, GameSpec, Input, MapSource, Spec, Task, game_folders

TOOL = "heat3d-acrally-maps"
#: Courses, cars and catalogues made by an older version than this are `outdated` (bump when the output changes).
OUTPUT_VERSION = "0.5.0"


def _find(given: str | None) -> Path | None:
    from .acrally import find_paks

    if given:
        return find_paks((given,), defaults=False)
    return find_paks()


def _store(install: Path):
    from heat3d_gamefiles.iostore import Store
    from .acrally import open_packages

    return open_packages(Store(install))


def _containers(packages, keys: tuple[str, ...]) -> list[Path]:
    """The container files (`.utoc` and `.ucas`) holding any file whose path has one of `keys`."""
    store = packages.store
    numbers = sorted({n for path, (n, _e) in store.files.items() if any(k in path for k in keys)})
    out = []
    for n in numbers:
        utoc = Path(store.containers[n].path)
        out += [f for f in (utoc, utoc.with_suffix(".ucas")) if f.is_file()]
    return out


def _maps(install: Path) -> list[MapSource]:
    from .acrally import list_stages

    packages = _store(install)
    out = []
    for stage in list_stages(packages):
        low = stage.lower()
        sources = _containers(packages, (f"/content/levels/{low}", f"/content/environments/{low}/"))
        region = next((r for r in ("Alsace", "Greece", "Livigno", "MonteCarlo", "Sweden", "Wales") if stage.startswith(r)), "")
        out.append(MapSource(stage, stage, sources, note=region))
    return out


def _extract(install: Path, source: MapSource, out: Path, log) -> list[Path]:
    import contextlib
    import io
    from types import SimpleNamespace

    from .acrallycourse import export_stage

    target = out / "courses" / f"{source.id}.glb"
    args = SimpleNamespace(margin=80.0, trees=False, no_textures=False, texture_size=2048, no_placed=False, detail_budget=None)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = export_stage(source.id, target, args, paks=install)
    for line in said.getvalue().splitlines():
        if line.strip():
            log(line)
    if code != 0:
        raise RuntimeError(f"{source.id}: the export failed (exit {code})")
    return [target, target.with_name(f"{source.id}.course.json")]


def _existing(out: Path, source: MapSource) -> list[Path]:
    return [p for p in (out / "courses" / f"{source.id}.glb", out / "courses" / f"{source.id}.course.json") if p.is_file()]


def _contents(install: Path) -> list[MapSource]:
    packages = _store(install)
    cars = _containers(packages, ("/content/data/vehicles/", "/content/vehicles/", "/content/vehiclesshared/",
                                  "/data/database/main/carselection/"))
    tables = _containers(packages, ("/data/database/main/", "/data/localization/contenttexts/"))
    return [
        MapSource("catalogue", "Catalogue (cars and stages)", tables, kind="catalog"),
        MapSource("cars", "Car file (every car's shape)", cars, kind="cars"),
    ]


def _extract_content(install: Path, source: MapSource, out: Path, log) -> list[Path]:
    import contextlib
    import io
    from types import SimpleNamespace

    from .cli import _cars, _catalogue

    target = out / ("catalogue.json" if source.id == "catalogue" else "acrally.h3dcars")
    run = _catalogue if source.id == "catalogue" else _cars
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = run(SimpleNamespace(out=target, install=Path(install), only=None))
    for line in said.getvalue().splitlines():
        if line.strip():
            log(line)
    if code != 0 or not target.is_file():
        raise RuntimeError(f"{source.id}: the export failed (exit {code})")
    return [target]


def _install_args() -> list[str]:
    """`--install <Paks>` when the install is known (chosen in the window, or found)."""
    paks = game_folders(SPEC).get("acrally")
    return ["--install", str(paks)] if paks else []


def _checks(found: dict, levels: Path) -> list[Check]:
    from ._gamefiles import NEEDED, find_gamefiles

    checks = [Check("gamefiles", "3DHeat GameFiles (the readers this tool builds on)", find_gamefiles(),
                    "found" if find_gamefiles() else NEEDED)]
    if not checks[0].ok:
        return checks
    from heat3d_gamefiles.oodle import find_oodle

    paks = found.get("acrally")
    lib = None
    if paks is not None:
        game = paks.parent.parent.parent if paks.name.lower() == "paks" else paks
        for where in (game, game / "Engine" / "Binaries" / "ThirdParty" / "Oodle" / "Win64",
                      game / "Engine" / "Binaries" / "Win64", game / "acr" / "Binaries" / "Win64"):
            lib = find_oodle(where) if where.is_dir() else None
            if lib:
                break
    lib = lib or find_oodle()
    if sys.platform != "win32":
        detail = "the Oodle library is a Windows DLL; a course whose blocks are Oodle-compressed is exported on Windows"
        checks.append(Check("oodle", "Oodle library (from your own install)", False, detail))
    else:
        checks.append(Check(
            "oodle", "Oodle library (from your own install)", lib is not None,
            str(lib) if lib else "not found; Oodle-compressed blocks need it. Set HEAT3D_OODLE to an "
            "oo2core_*_win64.dll from a game or engine installed on this machine.",
        ))
    return checks


SPEC = Spec(
    id="heat3d-acrally",
    name="3DHeat AC Rally",
    repo="Holdi601/3DHeat-Ext-ACRally",
    version=__version__,
    tools={TOOL: "heat3d_ext_acrally.cli:main"},
    default_tool=TOOL,
    description="Assetto Corsa Rally stages as 3DHeat courses, every car's shape, and the catalogue",
    module="heat3d_ext_acrally.standalone_spec",
    games=[GameSpec(
        key="acrally", label="Assetto Corsa Rally", find=_find, subdir="acrally",
        maps=_maps, extract=_extract, existing_outputs=_existing, output_version=OUTPUT_VERSION,
        contents=_contents, extract_content=_extract_content,
        platforms=("windows-x64", "linux-x64"),
    )],
    checks=_checks,
    tasks=[
        Task(
            "course", "Course around a run",
            [Input("lap", "A recorded run (a lap file, or a .csv with its positions)", "file")],
            lambda v, levels: [TOOL, "course", v["lap"], *_install_args()],
            help="the stage's ground and what stands on it along the run, into <levels>/acrally/courses",
        ),
        Task(
            "cars", "Car file",
            [],
            lambda v, levels: [TOOL, "cars", "-o", str(levels / "acrally" / "acrally.h3dcars"), *_install_args()],
            help="every car in its own shape at its true size, for the viewer",
        ),
        Task(
            "catalogue", "Catalogue",
            [],
            lambda v, levels: [TOOL, "catalogue", "-o", str(levels / "acrally" / "catalogue.json"), *_install_args()],
            help="the cars' make, model, class, year and drivetrain; the stages' region, surface and length",
        ),
        Task(
            "stages", "List the stages",
            [],
            lambda v, levels: [TOOL, "stages", *_install_args()],
            help="where the game is, and every stage it has",
        ),
    ],
    min_free_gb=2.0,
    notice="Not affiliated with or endorsed by the makers or publishers of Assetto Corsa Rally.",
)

if __name__ == "__main__":
    from .app.entry import main
    from .update import apply

    raise SystemExit(main(SPEC, apply_source=apply))
