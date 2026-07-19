from pathlib import Path
from types import SimpleNamespace

from storage.file_store import read_json, write_json
from tools.video_sequence_assembler import assemble_video_sequence


def create_sequence_project(tmp_path: Path) -> Path:
    project = tmp_path / "projects" / "novel_001"
    video_dir = project / "video_mvp"
    write_json(
        video_dir / "shot_table.json",
        {
            "shots": [
                {"shot_id": "shot_001"},
                {"shot_id": "shot_002"},
                {"shot_id": "shot_003"},
            ]
        },
    )
    for shot_id in ["shot_001", "shot_002", "shot_003"]:
        path = video_dir / "rendered_shots" / f"{shot_id}.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
    return project


def test_sequence_assembler_builds_crossfades_and_manifest(tmp_path):
    project = create_sequence_project(tmp_path)
    commands = []
    duration_by_name = {"shot_001.mp4": 5.0, "shot_002.mp4": 6.0, "shot_003.mp4": 4.0}

    def fake_run(command, **kwargs):
        commands.append(command)
        output = Path(command[-1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"final mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = assemble_video_sequence(
        project,
        transition="fade",
        transition_duration=0.5,
        ffmpeg_binary="ffmpeg.exe",
        probe_duration=lambda path: duration_by_name[path.name],
        run_command=fake_run,
    )

    assert result["status"] == "assembled"
    assert result["expected_duration_sec"] == 14.0
    graph = commands[0][commands[0].index("-filter_complex") + 1]
    assert "xfade=transition=fade:duration=0.5:offset=4.5" in graph
    assert "xfade=transition=fade:duration=0.5:offset=10.0" in graph
    assert graph.count("acrossfade") == 2
    assert read_json(project / "video_mvp" / "final_video_manifest.json")["status"] == "assembled"


def test_sequence_assembler_supports_short_fadeblack_to_avoid_subtitle_ghosting(tmp_path):
    project = create_sequence_project(tmp_path)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        output = Path(command[-1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"final mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = assemble_video_sequence(
        project,
        transition="fadeblack",
        transition_duration=0.24,
        ffmpeg_binary="ffmpeg.exe",
        probe_duration=lambda _: 5.0,
        run_command=fake_run,
    )

    graph = commands[0][commands[0].index("-filter_complex") + 1]
    assert result["expected_duration_sec"] == 14.52
    assert graph.count("xfade=transition=fadeblack:duration=0.24") == 2
    assert graph.count("acrossfade=d=0.24") == 2


def test_sequence_assembler_reports_missing_rendered_shot(tmp_path):
    project = create_sequence_project(tmp_path)
    (project / "video_mvp" / "rendered_shots" / "shot_002.mp4").unlink()

    result = assemble_video_sequence(
        project,
        ffmpeg_binary="ffmpeg.exe",
        probe_duration=lambda _: 5.0,
    )

    assert result["status"] == "failed"
    assert "shot_002.mp4" in result["error"]
