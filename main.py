from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from config import AGENT_STAGE_IDS, ALL_STAGE_IDS, PROJECT_DIR
from tools.diagnose_project import diagnose_project
from tools.setup_input import setup_project_input
from tools.validate_project import validate_project
from workflows.generate_first_chapter import generate_first_chapter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="AI 小说 IP 自动孵化系统 MVP")
    parser.add_argument("--mock", action="store_true", help="Run without calling a real LLM.")
    parser.add_argument("--debug", action="store_true", help="Write additional debug snapshots.")
    parser.add_argument("--validate-only", action="store_true", help="Validate existing projects/novel_001 only.")
    parser.add_argument("--diagnose", action="store_true", help="Generate diagnostic_report.md only.")
    parser.add_argument("--setup", action="store_true", help="Interactively create input/project_input.json.")
    parser.add_argument("--web", action="store_true", help="Start the local web console.")
    parser.add_argument("--video-mvp", action="store_true", help="Run the mock novel-to-video MVP workflow only.")
    parser.add_argument("--video-only", action="store_true", help="Alias for --video-mvp.")
    parser.add_argument(
        "--video-platform",
        choices=["douyin", "bilibili", "generic"],
        default="douyin",
        help="Platform grammar used by the content-first video script planner.",
    )
    parser.add_argument(
        "--target-duration",
        type=float,
        default=45,
        help="Target duration in seconds for the platform script and executable shot plan.",
    )
    parser.add_argument(
        "--max-script-revisions",
        type=int,
        default=4,
        help="Maximum content-review revision cycles before the video pipeline fails closed.",
    )
    parser.add_argument("--generate-assets", action="store_true", help="Generate image assets from video_mvp/visual_prompts.json.")
    parser.add_argument("--check-comfyui", action="store_true", help="Check whether ComfyUI is reachable.")
    parser.add_argument("--backend", choices=["mock", "comfyui"], help="Image backend for --generate-assets.")
    parser.add_argument("--asset-id", help="Generate only one asset ID when used with --generate-assets.")
    parser.add_argument("--asset-type", choices=["character", "scene", "prop", "audio"], help="Filter asset generation by type.")
    parser.add_argument("--limit", type=int, help="Maximum number of matching assets to process.")
    parser.add_argument("--video-clean", action="store_true", help="Remove temporary video_mvp outputs only.")
    parser.add_argument("--compose-shot", action="store_true", help="Compose a static 1080x1920 shot preview.")
    parser.add_argument("--render-shot", action="store_true", help="Render a static preview to a five-second MP4.")
    parser.add_argument("--generate-voiceover", action="store_true", help="Generate a shot-scoped narration WAV with Windows System.Speech.")
    parser.add_argument("--review-shot", action="store_true", help="Write a rule-based quality report for one shot.")
    parser.add_argument("--assemble-video", action="store_true", help="Assemble rendered shots into one final MP4.")
    parser.add_argument(
        "--render-video-release",
        action="store_true",
        help="Compose, voice, sound-design, render, and assemble every visually verified shot.",
    )
    parser.add_argument("--review-profile", choices=["structural", "release"], default="release", help="Quality gate used by --review-shot.")
    parser.add_argument(
        "--transition",
        choices=["none", "fade", "fadeblack"],
        default="fadeblack",
        help="Transition used by --assemble-video.",
    )
    parser.add_argument("--transition-duration", type=float, default=0.24, help="Transition duration in seconds.")
    parser.add_argument("--shot-id", help="Shot ID for asset generation, composition, rendering, or review.")
    parser.add_argument("--layout", choices=["storyboard", "composite", "full_frame"], default="storyboard", help="Layout for --compose-shot.")
    parser.add_argument(
        "--motion",
        choices=["none", "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right"],
        default="none",
        help="Motion for --render-shot.",
    )
    parser.add_argument("--voice-name", help="Installed Windows speech voice used by --generate-voiceover.")
    parser.add_argument("--voice-rate", type=int, help="Speech rate from -10 to 10; defaults to the shot plan or 1.")
    parser.add_argument("--voice-backend", choices=["edge_tts", "windows"], default="edge_tts", help="Narration backend.")
    parser.add_argument("--include-legacy-video", action="store_true", help="Also remove legacy video-MVP outputs with --video-clean.")
    parser.add_argument("--web-host", default="127.0.0.1", help="Host for the local web console.")
    parser.add_argument("--web-port", type=int, default=8765, help="Port for the local web console.")
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser when starting --web.")
    parser.add_argument("--stop-after", choices=ALL_STAGE_IDS, help="Stop after the specified stage succeeds.")
    parser.add_argument("--resume-from", choices=AGENT_STAGE_IDS, help="Resume from the specified stage.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    project_dir = Path(PROJECT_DIR)

    if args.web:
        from tools.web_console import run_web_console

        try:
            run_web_console(host=args.web_host, port=args.web_port, open_browser=not args.no_open)
        except ValueError as exc:
            print(str(exc))
            return 2
        return 0

    if args.check_comfyui:
        return check_comfyui()

    if args.video_clean:
        return video_clean(args)

    if args.generate_assets:
        return generate_assets(args)

    if args.compose_shot:
        return compose_shot(args)

    if args.generate_voiceover:
        return generate_voiceover(args)

    if args.render_shot:
        return render_shot(args)

    if args.review_shot:
        return review_shot(args)

    if args.assemble_video:
        return assemble_video(args)

    if args.render_video_release:
        return render_video_release(args)

    if args.video_mvp or args.video_only:
        from workflows.novel_to_video_mvp import generate_video_mvp

        return generate_video_mvp(args)

    if args.setup:
        setup_project_input()
        if not args.mock and not args.debug and not args.stop_after and not args.resume_from:
            print("设定已保存。运行 python main.py --mock 可生成 mock 结果，或运行 python main.py 调用真实 LLM。")
            return 0

    if args.validate_only:
        if not project_dir.exists():
            print("没有可验证的项目目录：projects/novel_001")
            return 1
        result = validate_project(project_dir, write_log=False)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["valid"] else 1

    if args.diagnose:
        result = diagnose_project(project_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    return generate_first_chapter(args)


def generate_assets(args: argparse.Namespace) -> int:
    from agents.video.asset_image_generator_agent import AssetImageGeneratorAgent
    from config import get_image_backend
    from storage.file_store import append_error, append_jsonl, utc_now

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    video_dir = project_dir / "video_mvp"
    required_files = [
        video_dir / "visual_prompts.json",
        video_dir / "asset_registry.json",
    ]
    if args.shot_id:
        required_files.append(video_dir / "shot_table.json")
    missing = [path.relative_to(project_dir).as_posix() for path in required_files if not path.exists()]
    if missing:
        print(
            "Missing files for asset generation: "
            + ", ".join(missing)
            + ". Please run python main.py --video-mvp --mock first."
        )
        return 1

    try:
        if args.mock and args.backend == "comfyui":
            print("Cannot use --mock together with --backend comfyui. Use either --mock or --backend comfyui.")
            return 2
        backend = "mock" if args.mock else (args.backend or get_image_backend())
        append_jsonl(
            video_dir / "logs" / "video_mvp_generation_log.jsonl",
            {
                "timestamp": utc_now(),
                "stage": "asset_image_generation",
                "agent": "AssetImageGeneratorAgent",
                "status": "started",
                "input_files": [
                    "video_mvp/visual_prompts.json",
                    "video_mvp/asset_registry.json",
                ],
                "output_files": [
                    "video_mvp/generated_assets",
                    "video_mvp/asset_registry.json",
                ],
                "backend": backend,
            },
        )
        agent = AssetImageGeneratorAgent(
            project_dir,
            video_dir,
            use_mock=backend == "mock",
            image_backend=backend,
        )
        result = agent.run(asset_id=args.asset_id, asset_type=args.asset_type, limit=args.limit, shot_id=args.shot_id)
        summary = result["summary"]
        append_jsonl(
            video_dir / "logs" / "video_mvp_generation_log.jsonl",
            {
                "timestamp": utc_now(),
                "stage": "asset_image_generation",
                "agent": "AssetImageGeneratorAgent",
                "status": "success" if summary["failed"] == 0 else "failed",
                "summary": summary,
            },
        )
        print(f"Completed asset generation: {video_dir / 'generated_assets'}")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if backend == "comfyui" and summary["failed"]:
            print("Some ComfyUI assets failed. Run python main.py --check-comfyui to check the local ComfyUI server.")
        return 0 if summary["failed"] == 0 else 1
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if project_dir.exists():
            append_error(project_dir, "Asset image generation failed.", error)
        print(f"Failed asset generation: {error}")
        return 1


def check_comfyui() -> int:
    from tools.comfyui_client import ComfyUIClient

    client = ComfyUIClient(backend="comfyui")
    result = client.health_check()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def video_clean(args: argparse.Namespace | None = None) -> int:
    from tools.video_clean import clean_video_temporary_files

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    removed = clean_video_temporary_files(project_dir, include_legacy_video=bool(args and args.include_legacy_video))
    cleaned = ", ".join(path.name for path in removed) or "nothing"
    print(f"Video temporary files cleaned: {cleaned}.")
    return 0


def compose_shot(args: argparse.Namespace) -> int:
    if not args.shot_id:
        print("--compose-shot requires --shot-id <shot_id>.")
        return 2
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    try:
        result = ShotStaticComposerAgent(project_dir).run(args.shot_id, layout=args.layout)
        print(f"Static shot preview created: {result['output_path']}")
        return 0
    except Exception as exc:
        print(f"Failed static shot composition: {type(exc).__name__}: {exc}")
        return 1


def render_shot(args: argparse.Namespace) -> int:
    if not args.shot_id:
        print("--render-shot requires --shot-id <shot_id>.")
        return 2
    from tools.shot_renderer import render_shot as render_static_shot

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    result = render_static_shot(project_dir, args.shot_id, motion=args.motion)
    if result["status"] == "rendered":
        print(f"Shot rendered: {result['output_video']}")
        return 0
    print(f"Shot render failed: {result['error']}")
    return 1


def generate_voiceover(args: argparse.Namespace) -> int:
    if not args.shot_id:
        print("--generate-voiceover requires --shot-id <shot_id>.")
        return 2
    from tools.voiceover_generator import generate_voiceover as synthesize_voiceover

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    result = synthesize_voiceover(
        project_dir,
        args.shot_id,
        backend=args.voice_backend,
        voice_name=args.voice_name,
        rate=args.voice_rate,
    )
    if result["status"] == "generated":
        print(f"Voiceover generated: {result['output_audio']}")
        return 0
    print(f"Voiceover generation failed: {result['error']}")
    return 1


def review_shot(args: argparse.Namespace) -> int:
    if not args.shot_id:
        print("--review-shot requires --shot-id <shot_id>.")
        return 2
    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    try:
        result = ShotQualityReviewerAgent(project_dir).run(args.shot_id, profile=args.review_profile)
    except Exception as exc:
        print(f"Failed shot review: {type(exc).__name__}: {exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def assemble_video(args: argparse.Namespace) -> int:
    from tools.video_sequence_assembler import assemble_video_sequence

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    result = assemble_video_sequence(
        project_dir,
        transition=args.transition,
        transition_duration=args.transition_duration,
    )
    if result["status"] == "assembled":
        print(f"Final video assembled: {result['output_video']}")
        return 0
    print(f"Final video assembly failed: {result['error']}")
    return 1


def render_video_release(args: argparse.Namespace) -> int:
    from tools.release_video_pipeline import render_video_release as render_release

    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    try:
        result = render_release(
            project_dir,
            voice_backend=args.voice_backend,
            layout="full_frame",
            transition=args.transition,
            ffmpeg_binary=os.environ.get("FFMPEG_BINARY") or None,
        )
    except Exception as exc:
        print(f"Release video render failed: {type(exc).__name__}: {exc}")
        return 1
    print(f"Release video rendered: {result['final_video']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
