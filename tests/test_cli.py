from __future__ import annotations

from typer.testing import CliRunner

from jobintel.cli import app

runner = CliRunner()


def _env(tmp_path, profile_dir):
    return {"JOBINTEL_DATA_DIR": str(tmp_path / "data"), "JOBINTEL_PROFILE_DIR": str(profile_dir)}


def test_doctor_passes_on_example_profile(tmp_path, example_profile_dir):
    result = runner.invoke(app, ["doctor"], env=_env(tmp_path, example_profile_dir))
    assert result.exit_code == 0, result.output
    assert "all good" in result.output


def test_profile_check_passes_on_example(tmp_path, example_profile_dir):
    result = runner.invoke(app, ["profile", "check"], env=_env(tmp_path, example_profile_dir))
    assert result.exit_code == 0, result.output


def test_lint_exits_1_on_errors(tmp_path, example_profile_dir):
    draft = tmp_path / "draft.txt"
    draft.write_text("Hi <Name>, I am a 10x engineer.", encoding="utf-8")
    result = runner.invoke(app, ["lint", str(draft)], env=_env(tmp_path, example_profile_dir))
    assert result.exit_code == 1
    assert "ten-x-engineer" in result.output


def test_lint_rejects_unknown_kind(tmp_path, example_profile_dir):
    draft = tmp_path / "d.txt"
    draft.write_text("fine", encoding="utf-8")
    result = runner.invoke(app, ["lint", str(draft), "--kind", "tweet"], env=_env(tmp_path, example_profile_dir))
    assert result.exit_code == 2
