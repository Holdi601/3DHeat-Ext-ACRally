---
title: "Whole stages, cars and the catalogue"
nav_order: 3.5
---

# Whole stages, cars and the catalogue

These commands read your own install alone; no recorded run is needed. What
they write stays on your machine.

```bash
heat3d-acrally-maps extract [STAGE ...] [-o FOLDER]
heat3d-acrally-maps course <STAGE> [-o FILE.glb]
heat3d-acrally-maps cars [-o FILE.h3dcars] [--only CAR ...] [--no-textures]
heat3d-acrally-maps catalogue [-o FILE.json]
```

## `extract`: whole stages

`extract` writes each stage (every stage when none is named, by the names
[`stages`](stages.md) lists) as `<Stage>.glb` and `<Stage>.course.json` into
`$HEAT3D_LEVELS/acrally/courses` (or `-o FOLDER`). `course <Stage>` does the
same for one stage when it is given a stage's name instead of a lap. The
options are `course`'s: `--margin` (metres of ground either side of the road,
default 80), `--no-trees`, `--no-placed`, `--no-textures`, `--texture-size`,
`--detail-budget`.

The course is cut along the stage's own routes. Each stage has two
`SplinesActor`s in its cells, the same road run either way, each with the
road's centre line and both edges and the line the game's drivers take, as
Hermite curves in the world. The ground (the road and terrain tiles), the
barriers, signs and other placed models within the margin of them go into the
`.glb`, the ground textured from the stage's baked ground colour, as for a
course around a run.

**The frame** is the telemetry's: the frame of the game's own physics engine,
whose copy of the stage is in the stage's baked data (`DA_<Stage>BakedData`).
Its tiles are the Unreal road tiles in metres with Unreal's Z as y and
Unreal's Y as z: `x = X/100, y = Z/100, z = Y/100`. Each export checks that
on the stage's first physics tile (its vertices against the Unreal tile's
surface, within 5 cm) and refuses to write a course when less than 90 % fit;
the card records the share (`frameCheck`).

### The course card (`.course.json`)

| Field | What |
|---|---|
| `format`, `version` | `heat3d-acrally-stage`, 1 |
| `stage`, `extractor` | the stage's map name; the tool's version |
| `frame`, `frameCheck` | the frame in words; `{share, vertices}` of the check above |
| `length`, `start`, `finish`, `line` | the forward run's length start to finish (m), its start and finish points, its centre line `{x, y, z, distance}` |
| `routes` | both runs: `direction` (`forward` / `reverse`), `length` (the whole line), `stageLength`, `startDistance`, `finishDistance`, `start`, `finish`, `center {x, y, z, distance}`, `left`, `right`, `ideal {x, y, z}` |
| `gates` | the timing gates: `name` (`RaceSector0` the start, the highest the finish), `group`, `position` |
| `lines` | where the physics engine keeps them: its driving lines `{length, start, finish, x, y, z, distance}` |

A run starts at the first start gate along its line and finishes at the last
gate along it; the lines run on a little past both. Which of the two runs is
the game's "forward" one is taken from a flag on one of the two actors
(the actor that has it is called `reverse` here).

## `cars`: every car's shape

`cars` writes `$HEAT3D_LEVELS/acrally/acrally.h3dcars` (version 3 of the
viewer's car file): every car in the game's list in its own shape at its true
size, its body and its four wheels apart so the viewer can turn and steer
them, and painted as the game draws it. `--no-textures` writes version 2:
shapes and flat colours only, far smaller.

A car is assembled the way its Blueprint (`Data/Vehicles/<Folder>/BC_<Car>`)
draws it: the deformable body panels (skeletal meshes) each seated where the
car's collision skin has the panel's root bone, the outer windows, and per
wheel the tyre, rim and brake disc the Blueprint names, at the wheel bones of
the suspension's reference pose. The car's key is its asset folder name
(`HyundaiI20NRally2`, say); `aliases` adds the game's table row name and its
display name.

Each face keeps the material instance the game draws it with, and with it a
kind (paint, decal, glass, light, tail lamp, tyre, rim, trim, chrome,
interior) and its look:

- paint: the base coat's colour under the car's default livery (the livery
  map's alpha says where it covers the coat), drawn with the panels' livery
  UVs (a second set, `uv2At`; the material says `uvSet: 1`); on a wheel, the
  part's own colour over the coat where its coat mask says so;
- decals and details: their colour map, cut out where their opacity is low,
  with their normal and roughness/metal maps;
- lamps: their colour, normal and roughness/metal maps; tyres: their normal
  map;
- glass: a see-through tint, drawn from both sides;
- metal, plastic, rubber, leather, fabric, grilles and radiators: their colour,
  roughness and metal (their maps are small patterns repeated across a part).

Images are JPEG (PNG where alpha cuts the surface out), at most 1024 pixels
across for paint and decals and 512 or 256 for the rest, within about 4 MB a
car; an image used by several cars is stored once. Race numbers and names the
game draws at run time are not part of the stored livery and are not drawn.

Only the finest level of detail of a skeletal mesh is stored with it, so a
car has one level.

## `catalogue`

`catalogue` writes `$HEAT3D_LEVELS/acrally/catalogue.json` from the game's
own tables (`Data/Database/Main`) and their English texts:

- `cars`: `id` (the asset folder, as in the car file), `row` (the table's
  row name), `make`, `model`, `name`, `year`, `class`, `drivetrain` (`AWD`,
  `FWD`, `RWD`), `engine`, `enginePosition`, `induction`, `gearbox`.
- `stages`: `id` (the map name), `name`, `region`, `surface` (`asphalt`,
  `gravel` or `snow`, from the material folders the stage's environment
  ships), `variants` (the game's full, short and cut runs either way) and
  `length` (the forward run, start to finish, in metres).

## In the app

The window and `extract --new` keep the stages, the car file and the
catalogue current: each is recorded with the containers it was made from, so
a game update that changes them shows them as changed, and new stages as new.

## Replays

The game records replays with its own replay system (a replay manager and
quality settings in its data; the engine's local-file replay streamer is in
the program). Where, and whether, it saves them to disk is not known yet: no
saved replay has been seen. Runs come from the telemetry
([GameCapture](https://holdi601.github.io/3DHeat-GameCapture/)) until then.
