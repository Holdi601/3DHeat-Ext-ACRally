# Changelog

## 0.10.0

- **Models look right away from the road.** They were simplified from 25 m beside it. Now each has its full shape
  close up and a simpler one far away, as in the game. Extract your courses again to get this.
- **Car textures keep their colours.** Some parts came out black.
- **Looking for new courses no longer slows the PC down.** Big game files are read again only when the game was
  updated.
- **Coming from 0.8.0 or older:** updating inside the old program does not work on Windows. Close it, click the file
  that ends in `windows-x64.zip` under **Assets** on this page, unpack it into a new folder and start it from there.
  Your settings stay. You do this only once: after that, updates install themselves. If you use the 3DHeat app, it
  updates its tools for you.

### Details

- Models in the game's own levels of detail: a model placed often, or one with coarser levels, is written once per
  level with its copies as placements, instead of every copy melted into one mesh. 3DHeat draws each copy in the level
  the game would (each level's screen size from the mesh), Full detail included. Every copy keeps its full model near
  the camera: before, copies past 25 m of the road were written coarser, and past 60 m at their coarsest.
- `--no-lod-steps` melts everything into one mesh as before. Needs 3DHeat-GameFiles 1.8.0.
- A check for new maps reads a game's item lists and hashes its big archives again only when the game or the tool changed,
  and no longer holds the PC up while it runs.
- Everything since 0.8.0 is in this version too; the changes of 0.9.0 are listed in `CHANGELOG.md`.

## 0.9.0 (unreleased)

- Detail steps for courses: after a course is written its structures are cut into cells, each a placed kind whose
  finest shape is the course exactly as before and whose coarser shapes (about 1/4, 1/16, 1/64 of the triangles)
  are drawn with distance (3DHeat-GameFiles 1.7.0 `lod-steps`). 3DHeat's Level detail has real steps: Full is the
  course as before, triangle for triangle. `--no-lod-steps` keeps one mesh. Courses written before keep working;
  `python -m heat3d_gamefiles lod-steps <course.glb>` gives them steps.
- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.
- Car textures keep their colour where alpha is 0 or low when shrunk: each channel is resized on its own
  (Pillow weights an RGBA picture's colour by its alpha, which turned masks black).

## 0.8.0

- `course`, `courses` and the one-command extract place trees, bushes and the forests by default, as the
  stage stands them inside the corridor (they share the automatic triangle budget like every placed
  model). `--no-trees` leaves them out and skips reading the forests, as before.

## 0.7.0

- Cars look as in the game: `cars` now writes version 3 of the car file (`H3DCARS3`). Each face keeps
  the material instance the game draws it with: the paint with the car's default livery over its base
  coat, decals and details cut out by their opacity, lamps, glass (see-through, both sides), tyres
  with their normal maps, and metal, plastic, rubber and the cockpit in their own colours and
  roughness. The images (JPEG, or PNG where alpha cuts the surface out) sit once in the file, however
  many cars use them, within about 4 MB a car; pieces carry their UVs and normals. The livery is
  drawn with the panels' own livery UVs (`uv2At`; the material says `uvSet: 1`), as the game draws it;
  painted decals show the livery over the coat there too.
- `cars --no-textures` writes version 2 as before (shapes and flat colours, far smaller).
- Lamps, mirrors and other parts on a one-bone skeleton sit where the body puts them instead of at
  the car's origin; add-on lamp pods the game hides by default are left out.

## 0.6.0

- Courses: every triangle now faces up and out as in the game. The ground and the placed models
  were wound the wrong way round (seen from above, the ground showed its back and its normals
  pointed down; buildings were inside out). Courses written by 0.5.0 are seen as outdated.

## 0.5.0

- Whole stages without a run: `extract [STAGE ...]` (and `course <Stage>`) writes each stage's road,
  ground and placed models along both of its runs into `<levels>/acrally/courses/<Stage>.glb`, with a
  `.course.json` card: both runs' centre lines with the distance along them, the road's edges and the
  game's ideal line, start and finish at the timing gates, the timing gates, and (where the game keeps
  them) the physics engine's driving lines. The routes are the stage's own spline actors.
- The frame is the telemetry's, checked on every stage: the physics engine's copy of the stage (its
  baked data) lies on the Unreal road tiles with `x = X/100, y = Z/100, z = Y/100`; an export refuses
  when it does not fit, and the card records the check.
- The stage list reads the current layout (road tiles in `GeneratedSplits`); menus and service parks
  are left out.
- Cars: `cars` writes `<levels>/acrally/acrally.h3dcars` (car file version 2): every car at its true
  size, body panels seated where the car's collision skin puts them, windows, and four wheels (tyre,
  rim, disc) at the suspension's wheel bones, with material kinds.
- Catalogue: `catalogue` writes `<levels>/acrally/catalogue.json` from the game's own tables: cars
  (make, model, year, class, drivetrain, engine, induction, gearbox) and stages (name, region,
  surface, variants, length).
- The app keeps the stages, the car file and the catalogue current (new and changed ones found by
  the extract record); `plugin.json` declares maps, cars and catalogue.
- Timing gates are read for every stage (their labels differ between stages; a trigger box's extent
  before its location is skipped).
- `/Game/...` names are mapped onto the game's own Content folder, never a plugin's.

## 0.4.0

- `plugin.json`: the manifest 3DHeat's Games page reads to know what this tool does, which games it is
  for and how to call it. The release archive carries it and the tool's icon (`icon-64.png`) beside the
  program.
- The shared app (3DHeat extractor kit) with new-content detection: `status --json` reports content
  entries and the install's new items beside the maps, and `check-new [--json] [--auto-extract]` is the
  unattended check that skips the game while it runs or updates and extracts only what is new (never
  replaces files).
- Outputs made before the extract record (`.heat3d-extract.json`) existed are no longer all called
  outdated: when every output is newer than the game files it was made from it counts as current
  (`"untracked": true` in `status --json`), otherwise outdated.

## 0.3.0

- Its own icon: the 3DHeat cube with a text badge for its game (letters in 3DHeat's colours), as the
  program, window, taskbar and docs icon.
- A new window: the 3DHeat look in dark and light (follows the system, switchable), the logo and
  icon, sharp at any display scaling. Four steps: find the game (each requirement with its fix),
  choose (maps ticked when there is something to do, filters, search; jobs with their fields
  inline), work (progress, time left, cancel), done (open in 3DHeat, open the output folder, and
  for a failure what went wrong and what to do, copy details, report a problem).
- No console window on Windows: the program is a window program. From a terminal it still prints
  as before; `heat3d-acrally-cli.cmd` beside it waits for it in a terminal and passes its exit code.
- The update offer in the same look: Update now / Later / Skip this version, and "Update
  automatically" from the dialog.
- CI draws every page and dialog of the window (on Linux under a virtual display) and checks the
  Windows build is a window program.

## 0.2.0

- A standalone program for Windows and Linux (Steam/Proton, Steam Deck included; no Python needed), built by
  CI with a `SHA256SUMS` file. Without arguments it opens a window: what is found and what is missing
  (install, 3DHeat GameFiles, Oodle library, disk space), the levels folder, the course around a run you pick,
  the stage list, and updates. `--check --json` and `status --json` for scripts; a course is cut around a run,
  so `extract` has nothing to extract from the install alone and says so.
- Updates ask first (update now / later / skip this version) unless automatic updates were chosen
  (`--auto-update`, the window's checkbox, or `HEAT3D_AUTO_UPDATE=1`).
- The install is also found in Steam libraries on Linux (native and flatpak).

## 0.1.0

- First version, moved out of 3DHeat GameFiles with its history (GameFiles'
  `course` now runs this tool for an Assetto Corsa Rally lap): the stage's
  ground, split into road and terrain and coloured from the game's baked
  ground colour, with the placed models, around an AC Rally run as a 3DHeat
  course, the stage and the lap's frame found from the lap. `course` takes
  exactly GameFiles' `course` options; another game's lap, and a `--level`
  that is no stage, exit 2. `--install` takes the game's folder or its
  `Content\Paks`. New: `stages` says where the game is and lists its stages;
  `identify` recognises the game's own IoStore containers. Builds on 3DHeat
  GameFiles as a library, installed by pip or found beside a checkout.
- Installs with one pip line from the release zip, no Git needed (GameFiles comes from its own release zip); a pip install knows its version and updates itself with pip when a newer release is out.
- README: a quick start for new users.

## Docs

Where each feature is documented
([holdi601.github.io/3DHeat-Ext-ACRally](https://holdi601.github.io/3DHeat-Ext-ACRally/)):

| Feature | Page |
|---|---|
| Installing, GameFiles, Oodle, a first run | [Before you start](docs/before-you-start.md) |
| Exporting a course (`course` and its options): the install, the stage, the frame, ground, texture, models | [Course export](docs/course-assetto-corsa-rally.md) |
| Finding the install and its stages (`stages`, `--install`) | [Finding the game: stages](docs/stages.md) |
| Naming the game's containers (`identify`) | [What is this file: identify](docs/identify.md) |
| The game's content, Oodle, the formats | [Terms and licence](docs/terms.md) |
| Every option and part name, generated | [Command reference](docs/cli-reference.md) |
| Release checklist for the docs | [Maintaining these docs](docs/maintaining.md) |
