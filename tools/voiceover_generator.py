"""Generate shot-scoped Chinese WAV narration with Windows System.Speech."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from storage.file_store import ensure_dir, read_json, utc_now, write_json


DEFAULT_BACKEND = "edge_tts"
DEFAULT_EDGE_VOICE = "zh-CN-YunxiNeural"
DEFAULT_WINDOWS_VOICE = "Microsoft Huihui Desktop"
VOICE_BACKENDS = {"edge_tts", "windows"}
MIN_RATE = -10
MAX_RATE = 10
EDGE_TTS_ATTEMPTS = 4


def generate_voiceover(
    project_dir: str | Path,
    shot_id: str,
    *,
    backend: str = DEFAULT_BACKEND,
    voice_name: str | None = None,
    rate: int | None = None,
    powershell_binary: str | None = None,
    edge_tts_binary: str | None = None,
    ffmpeg_binary: str | None = None,
    run_command: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Generate a narration WAV and persist a manifest even when synthesis fails."""
    project = Path(project_dir)
    video_dir = project / "video_mvp"
    output = video_dir / "generated_audio" / f"{shot_id}.wav"
    manifest_path = video_dir / "voiceover_manifest.json"
    backend = backend.strip().lower()
    default_voice = DEFAULT_EDGE_VOICE if backend == "edge_tts" else DEFAULT_WINDOWS_VOICE
    selected_voice = (voice_name or default_voice).strip()
    manifest = {
        "project_id": project.name,
        "shot_id": shot_id,
        "backend": backend,
        "voice": selected_voice,
        "rate": rate,
        "output_audio": _project_relative(project, output),
        "status": "failed",
        "error": None,
        "created_at": utc_now(),
    }

    if backend not in VOICE_BACKENDS:
        return _failed(manifest_path, manifest, f"Unsupported voice backend: {backend}.")

    shot_table_path = video_dir / "shot_table.json"
    if not shot_table_path.is_file():
        return _failed(manifest_path, manifest, f"Shot table not found: {shot_table_path}")
    try:
        shot_table = read_json(shot_table_path)
        shot = _find_shot(shot_table, shot_id)
    except (OSError, ValueError, TypeError) as exc:
        return _failed(manifest_path, manifest, f"Unable to read shot table: {type(exc).__name__}: {exc}")
    if shot is None:
        return _failed(manifest_path, manifest, f"Shot ID not found: {shot_id}")

    if str(shot.get("audio_type") or "") == "silence":
        output.unlink(missing_ok=True)
        manifest.update({"status": "skipped", "error": None, "text": "", "created_at": utc_now()})
        _write_manifest(video_dir, manifest_path, manifest)
        return manifest

    selected_voice = str(voice_name or shot.get("voice_name") or default_voice).strip()
    selected_rate = int(rate if rate is not None else shot.get("voice_rate", 1))
    manifest["voice"] = selected_voice
    manifest["rate"] = selected_rate
    if not MIN_RATE <= selected_rate <= MAX_RATE:
        return _failed(manifest_path, manifest, f"Voice rate must be between {MIN_RATE} and {MAX_RATE}.")

    text = str(shot.get("voiceover") or shot.get("action") or "").strip()
    if not text:
        return _failed(manifest_path, manifest, f"Shot {shot_id} has no voiceover or action text.")
    manifest["text"] = text

    if backend == "edge_tts":
        return _generate_edge_voiceover(
            project,
            output,
            manifest_path,
            manifest,
            text,
            selected_voice,
            selected_rate,
            edge_tts_binary=edge_tts_binary,
            ffmpeg_binary=ffmpeg_binary,
            run_command=run_command,
        )

    binary = powershell_binary or shutil.which("powershell") or shutil.which("pwsh")
    if not binary:
        return _failed(manifest_path, manifest, "PowerShell was not found; Windows System.Speech narration is unavailable.")

    ensure_dir(output.parent)
    command = [binary, "-NoProfile", "-NonInteractive", "-EncodedCommand", _encoded_script(text, output, selected_voice, selected_rate)]
    try:
        result = run_command(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        return _failed(manifest_path, manifest, f"Unable to run PowerShell: {type(exc).__name__}: {exc}")
    if getattr(result, "returncode", 1) != 0:
        details = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "Unknown speech synthesis error").strip()
        return _failed(manifest_path, manifest, f"Voice synthesis failed: {details}")
    if not output.is_file() or output.stat().st_size <= 44:
        return _failed(manifest_path, manifest, "Speech synthesis completed without creating a valid WAV file.")

    manifest.update({"status": "generated", "error": None, "file_size": output.stat().st_size, "created_at": utc_now()})
    _write_manifest(video_dir, manifest_path, manifest)
    return manifest


def _generate_edge_voiceover(
    project: Path,
    output: Path,
    manifest_path: Path,
    manifest: dict[str, Any],
    text: str,
    voice_name: str,
    rate: int,
    *,
    edge_tts_binary: str | None,
    ffmpeg_binary: str | None,
    run_command: Callable[..., Any],
) -> dict[str, Any]:
    bundled_edge = Path(sys.executable).with_name("edge-tts.exe")
    edge_binary = edge_tts_binary or (str(bundled_edge) if bundled_edge.is_file() else shutil.which("edge-tts"))
    ffmpeg = ffmpeg_binary or os.environ.get("FFMPEG_BINARY", "").strip() or shutil.which("ffmpeg")
    if not edge_binary:
        return _failed(manifest_path, manifest, "edge-tts is not installed. Install dependencies from requirements.txt.")
    if not ffmpeg:
        return _failed(manifest_path, manifest, "FFmpeg is required to convert Edge TTS audio to WAV.")

    ensure_dir(output.parent)
    source_mp3 = output.with_suffix(".source.mp3")
    rate_percent = rate * 5
    edge_command = [
        edge_binary,
        "--voice",
        voice_name,
        f"--rate={rate_percent:+d}%",
        "--text",
        text,
        "--write-media",
        str(source_mp3),
    ]
    edge_result = None
    for _ in range(EDGE_TTS_ATTEMPTS):
        source_mp3.unlink(missing_ok=True)
        try:
            edge_result = run_command(edge_command, capture_output=True, text=True, check=False)
        except OSError as exc:
            return _failed(manifest_path, manifest, f"Unable to run Edge TTS: {type(exc).__name__}: {exc}")
        if getattr(edge_result, "returncode", 1) == 0 and source_mp3.is_file():
            break
    if edge_result is None or getattr(edge_result, "returncode", 1) != 0 or not source_mp3.is_file():
        details = (getattr(edge_result, "stderr", "") or getattr(edge_result, "stdout", "") or "Edge TTS produced no audio").strip()
        source_mp3.unlink(missing_ok=True)
        return _failed(manifest_path, manifest, f"Edge TTS failed after {EDGE_TTS_ATTEMPTS} attempts: {details}")

    convert_command = [
        ffmpeg,
        "-y",
        "-i",
        str(source_mp3),
        "-ar",
        "24000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(output),
    ]
    try:
        convert_result = run_command(convert_command, capture_output=True, text=True, check=False)
    except OSError as exc:
        source_mp3.unlink(missing_ok=True)
        return _failed(manifest_path, manifest, f"Unable to run FFmpeg: {type(exc).__name__}: {exc}")
    source_mp3.unlink(missing_ok=True)
    if getattr(convert_result, "returncode", 1) != 0:
        details = (getattr(convert_result, "stderr", "") or getattr(convert_result, "stdout", "") or "Unknown FFmpeg error").strip()
        return _failed(manifest_path, manifest, f"Voice conversion failed: {details}")
    if not output.is_file() or output.stat().st_size <= 44:
        return _failed(manifest_path, manifest, "Edge TTS conversion completed without creating a valid WAV file.")

    manifest.update({"status": "generated", "error": None, "file_size": output.stat().st_size, "created_at": utc_now()})
    _write_manifest(project / "video_mvp", manifest_path, manifest)
    return manifest


def _find_shot(shot_table: Any, shot_id: str) -> dict[str, Any] | None:
    if not isinstance(shot_table, dict) or not isinstance(shot_table.get("shots"), list):
        raise ValueError("shot_table.json must contain a shots array.")
    for shot in shot_table["shots"]:
        if isinstance(shot, dict) and shot.get("shot_id") == shot_id:
            return shot
    return None


def _encoded_script(text: str, output: Path, voice_name: str, rate: int) -> str:
    text_b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    output_b64 = base64.b64encode(str(output.resolve()).encode("utf-8")).decode("ascii")
    voice_b64 = base64.b64encode(voice_name.encode("utf-8")).decode("ascii")
    script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{text_b64}'))
$output = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{output_b64}'))
$voice = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{voice_b64}'))
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {{
    $installed = @($synth.GetInstalledVoices() | Where-Object {{ $_.Enabled }})
    $matching = $installed | Where-Object {{ $_.VoiceInfo.Name -eq $voice }} | Select-Object -First 1
    if ($matching) {{
        $synth.SelectVoice($matching.VoiceInfo.Name)
    }} else {{
        $chinese = $installed | Where-Object {{ $_.VoiceInfo.Culture.Name -eq 'zh-CN' }} | Select-Object -First 1
        if ($chinese) {{ $synth.SelectVoice($chinese.VoiceInfo.Name) }}
    }}
    $synth.Rate = {rate}
    $synth.SetOutputToWaveFile($output)
    $synth.Speak($text)
}} finally {{
    $synth.Dispose()
}}
""".strip()
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def _failed(path: Path, manifest: dict[str, Any], error: str) -> dict[str, Any]:
    manifest.update({"status": "failed", "error": error, "created_at": utc_now()})
    _write_manifest(path.parent, path, manifest)
    return manifest


def _write_manifest(video_dir: Path, latest_path: Path, manifest: dict[str, Any]) -> None:
    shot_id = str(manifest.get("shot_id") or "unknown")
    write_json(video_dir / "voiceover_manifests" / f"{shot_id}.json", manifest)
    write_json(latest_path, manifest)


def _project_relative(project_dir: Path, path: Path) -> str:
    return path.relative_to(project_dir).as_posix()
