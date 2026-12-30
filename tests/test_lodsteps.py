"""Courses get 3DHeat-GameFiles' detail steps by default; `--no-lod-steps` keeps one mesh."""

from __future__ import annotations

from heat3d_ext_acrally import cli


def test_the_course_command_takes_the_switch(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(cli, "_course", lambda args: seen.append(args.no_lod_steps) or 0)
    lap = tmp_path / "lap.csv"
    lap.write_text("x")
    assert cli.main(["course", str(lap)]) == 0
    assert cli.main(["course", str(lap), "--no-lod-steps"]) == 0
    assert seen == [False, True]


def test_the_shared_step_is_there():
    from heat3d_gamefiles.lodcells import LOD_STEPS_VERSION, add_lod_steps

    assert callable(add_lod_steps) and LOD_STEPS_VERSION >= 1
