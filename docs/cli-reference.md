---
title: Command reference
nav_order: 90
---

# Command reference

Generated from the code by `tools/gen_docs_reference.py`: do not edit by hand.
The other pages explain each command step by step.

## `heat3d-acrally-maps`

```text
usage: heat3d-acrally-maps [-h] [--version]
                           {course,extract,cars,catalogue,stages,identify} ...

Assetto Corsa Rally stages from your own install as 3DHeat courses

positional arguments:
  {course,extract,cars,catalogue,stages,identify}
    course              export the stage around an Assetto Corsa Rally lap, working
                        out the stage
    extract             export whole stages from the install alone (no run needed)
    cars                every car in its own shape at its true size, as a car file for
                        the viewer
    catalogue           the game's cars and stages as a catalogue
    stages              where Assetto Corsa Rally is, and every stage it has
    identify            say whether a file is one of Assetto Corsa Rally's containers

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit

It reads the files of your own install; the courses stay on your machine. Oodle-
compressed blocks need the Oodle library already on your machine (HEAT3D_OODLE).
```

## `extract`

```text
usage: heat3d-acrally-maps extract [-h] [--texture-size {2048,1024,512}]
                                   [--no-textures]
                                   [--season {summer,autumn,winter,spring}]
                                   [--no-placed] [--trees | --no-trees]
                                   [--detail-budget DETAIL_BUDGET] [-o OUT]
                                   [--margin MARGIN] [--install INSTALL]
                                   [stages ...]

positional arguments:
  stages                stages as `stages` lists them (default: every stage)

options:
  -h, --help            show this help message and exit
  --texture-size {2048,1024,512}
                        ground texture per 512 m tile, in pixels (2048 = 25 cm a
                        pixel)
  --no-textures         flat colours only: a far smaller file, and no ground detail
  --season {summer,autumn,winter,spring}
                        Forza only; accepted and ignored here
  --no-placed           the stage's ground only: leave out kerbs, barriers, signs,
                        rocks and buildings
  --trees, --no-trees   place trees and bushes, the forests included (the default;
                        --no-trees leaves them out: far fewer triangles and a quicker
                        read, as before 0.8.0)
  --detail-budget DETAIL_BUDGET
                        a ceiling on triangles for everything placed; the costliest
                        models drop to coarser levels of detail until it fits, and
                        past that the furthest copies are left out (default: enough to
                        keep every copy, and at least 1,500,000; kerbs always stay at
                        full detail)
  -o, --out OUT         the folder to write <Stage>.glb and .course.json into (default
                        $HEAT3D_LEVELS/acrally/courses)
  --margin MARGIN       metres of ground to keep either side of the road (default 80)
  --install INSTALL     the game's folder, or its Content\Paks, if it is not in a
                        Steam library
```

## `course`

```text
usage: heat3d-acrally-maps course [-h] [--texture-size {2048,1024,512}]
                                  [--no-textures]
                                  [--season {summer,autumn,winter,spring}]
                                  [--no-placed] [--trees | --no-trees]
                                  [--detail-budget DETAIL_BUDGET] [-o OUT]
                                  [--track TRACK] [--margin MARGIN]
                                  [--game {forza,beamng,acrally}] [--level LEVEL]
                                  [--install INSTALL]
                                  lap

positional arguments:
  lap                   a lap: a file written by heat3d_capture, a lap folder, or a
                        .csv with the lap's positions; or a stage's name for the whole
                        stage

options:
  -h, --help            show this help message and exit
  --texture-size {2048,1024,512}
                        ground texture per 512 m tile, in pixels (2048 = 25 cm a
                        pixel)
  --no-textures         flat colours only: a far smaller file, and no ground detail
  --season {summer,autumn,winter,spring}
                        Forza only; accepted and ignored here
  --no-placed           the stage's ground only: leave out kerbs, barriers, signs,
                        rocks and buildings
  --trees, --no-trees   place trees and bushes, the forests included (the default;
                        --no-trees leaves them out: far fewer triangles and a quicker
                        read, as before 0.8.0)
  --detail-budget DETAIL_BUDGET
                        a ceiling on triangles for everything placed; the costliest
                        models drop to coarser levels of detail until it fits, and
                        past that the furthest copies are left out (default: enough to
                        keep every copy, and at least 1,500,000; kerbs always stay at
                        full detail)
  -o, --out OUT         where to write the .glb (default: the lap's name, in
                        $HEAT3D_LEVELS/acrally/courses when that is set, else here)
  --track TRACK         Forza only; accepted and ignored here
  --margin MARGIN       metres of ground to keep either side of the driving (default
                        80)
  --game {forza,beamng,acrally}
                        which game the lap is from (default: what the lap file says,
                        else AC Rally); another game's lap exits 2
  --level LEVEL         the stage's map name, as `stages` lists it, if it should not
                        be found from the lap
  --install INSTALL     the game's folder, or its Content\Paks, if it is not in a
                        Steam library
```

## `cars`

```text
usage: heat3d-acrally-maps cars [-h] [-o OUT] [--only [ONLY ...]] [--no-textures]
                                [--install INSTALL]

options:
  -h, --help         show this help message and exit
  -o, --out OUT      the .h3dcars file (default
                     $HEAT3D_LEVELS/acrally/acrally.h3dcars)
  --only [ONLY ...]  only these cars (their folder names)
  --no-textures      shapes and flat colours only (a version 2 file, far smaller): no
                     paint, livery or maps
  --install INSTALL  the game's folder, or its Content\Paks, if it is not in a Steam
                     library
```

## `catalogue`

```text
usage: heat3d-acrally-maps catalogue [-h] [-o OUT] [--install INSTALL]

options:
  -h, --help         show this help message and exit
  -o, --out OUT      the .json file (default $HEAT3D_LEVELS/acrally/catalogue.json)
  --install INSTALL  the game's folder, or its Content\Paks, if it is not in a Steam
                     library
```

## `stages`

```text
usage: heat3d-acrally-maps stages [-h] [--install INSTALL]

options:
  -h, --help         show this help message and exit
  --install INSTALL  the game's folder, or its Content\Paks, if it is not in a Steam
                     library
```

## `identify`

```text
usage: heat3d-acrally-maps identify [-h] path

positional arguments:
  path        an IoStore table of contents (.utoc)

options:
  -h, --help  show this help message and exit
```

## Output

### `.glb` parts

The stage's ground, per 512 m square in Unreal space: `ground:road <x>_<y>` and `ground:terrain <x>_<y>`.

Placed models, one flat-coloured part per category: `structure:barriers` (barriers), `structure:signs` (signs), `structure:buildings` (buildings), `structure:infrastructure` (infrastructure), `structure:rocks` (rocks), `structure:props` (props), `structure:trees` (trees), `ground:kerbs` (kerbs).

Categories placed by default: `barriers`, `signs`, `buildings`, `infrastructure`, `rocks`, `props`, `kerbs`; `trees` too unless `--no-trees`.
