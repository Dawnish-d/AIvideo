from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoAgentError, VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


VOICE_BY_SPEAKER = {
    "苏岚": "zh-CN-XiaoyiNeural",
    "秦骁": "zh-CN-YunjianNeural",
    "系统": "zh-CN-XiaoxiaoNeural",
    "系统提示": "zh-CN-XiaoxiaoNeural",
    "登记员": "zh-CN-YunyangNeural",
    "登记台人员": "zh-CN-YunyangNeural",
    "旁白": "zh-CN-YunxiNeural",
    "林昼": "zh-CN-YunxiNeural",
}


class PlatformShotTableBuilderAgent(VideoBaseAgent):
    agent_name = "PlatformShotTableBuilderAgent"
    stage_id = "shot_table"
    input_files = [
        "video_mvp/platform_script.json",
        "video_mvp/platform_script_review.json",
        "chapters/chapter_001/adaptation_scene.json",
    ]
    output_files = ["video_mvp/shot_table.json"]

    def run(self) -> dict[str, Any]:
        script = self.read_video_json("platform_script.json")
        review = self.read_video_json("platform_script_review.json")
        if review.get("status") != "passed":
            raise VideoAgentError("Platform script must pass content review before shot-table generation.")
        adaptation = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        scenes = [item for item in adaptation.get("adaptation_scenes", []) if isinstance(item, dict)]
        scene_by_id = {str(scene.get("scene_id")): scene for scene in scenes}
        scene_index = {str(scene.get("scene_id")): index for index, scene in enumerate(scenes, start=1)}
        beats = script.get("beats") if isinstance(script.get("beats"), list) else []
        existing_by_id = self._existing_visual_bindings()
        shots = [self._shot(index, beat, scene_by_id, scene_index) for index, beat in enumerate(beats, start=1)]
        for shot in shots:
            existing = existing_by_id.get(str(shot.get("shot_id") or ""))
            if not existing:
                continue
            if existing.get("source_scene_id") != shot.get("source_scene_id"):
                continue
            if existing.get("source_beat_id") != shot.get("source_beat_id"):
                continue
            if [str(item) for item in existing.get("source_event_ids", [])] != [
                str(item) for item in shot.get("source_event_ids", [])
            ]:
                continue
            source_frame_id = str(existing.get("source_frame_id") or "")
            verified = self._verified_frame_binding(
                str(shot.get("shot_id") or ""),
                [str(item) for item in shot.get("source_event_ids", [])],
            )
            if source_frame_id and verified == source_frame_id:
                shot["source_frame_id"] = source_frame_id
            if isinstance(existing.get("frame_crop"), dict) and not shot.get("frame_crop_locked"):
                shot["frame_crop"] = existing["frame_crop"]
        shot_table = {
            "project_id": str(script.get("project_id") or PROJECT_ID),
            "chapter_id": str(script.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "source_file": "video_mvp/platform_script.json",
            "platform": script.get("target", {}).get("platform", "generic"),
            "target_duration_sec": script.get("target", {}).get("target_duration_sec"),
            "shot_count": len(shots),
            "shots": shots,
        }
        self.write_video_json("shot_table.json", shot_table)
        return shot_table

    def _existing_visual_bindings(self) -> dict[str, dict[str, Any]]:
        path = self.video_path("shot_table.json")
        if not path.is_file():
            return {}
        try:
            table = self.read_video_json("shot_table.json")
        except (OSError, ValueError, TypeError):
            return {}
        return {
            str(item.get("shot_id")): item
            for item in table.get("shots", [])
            if isinstance(item, dict) and item.get("shot_id")
        }

    def _shot(
        self,
        index: int,
        beat: Any,
        scene_by_id: dict[str, dict[str, Any]],
        scene_index: dict[str, int],
    ) -> dict[str, Any]:
        if not isinstance(beat, dict):
            raise VideoAgentError(f"beats[{index - 1}] must be an object.")
        source_scene_id = str(beat.get("source_scene_id") or "unknown")
        source_scene = scene_by_id.get(source_scene_id, {})
        continuity = beat.get("continuity") if isinstance(beat.get("continuity"), dict) else {}
        camera = beat.get("camera") if isinstance(beat.get("camera"), dict) else {}
        audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
        duration = max(0.8, min(8.0, float(beat.get("duration_sec") or 3)))
        assets = [str(item) for item in source_scene.get("assets", []) if str(item)]
        required_assets = [item for item in assets if not item.startswith("audio_")]
        if not required_assets:
            required_assets = [source_scene_id]
        characters = [str(item) for item in continuity.get("characters", []) if str(item)]
        props = [str(item) for item in continuity.get("props", []) if str(item)]
        speaker = str(audio.get("speaker") or "旁白")
        audio_type = str(audio.get("type") or "narration")
        audio_text = str(audio.get("text") or "")
        shot: dict[str, Any] = {
            "shot_id": f"shot_{index:03d}",
            "scene_id": source_scene_id,
            "source_scene_id": source_scene_id,
            "source_beat_id": str(beat.get("beat_id") or f"beat_{index:03d}"),
            "source_event_ids": [str(item) for item in beat.get("source_event_ids", []) if str(item)],
            "causal_link": beat.get("causal_link", {}),
            "visual_strategy": str(beat.get("visual_strategy") or "unique_state_change_frame"),
            "requires_unique_frame": bool(beat.get("requires_unique_frame")),
            "narrative_role": str(beat.get("narrative_role") or "setup"),
            "duration_sec": max(1, min(30, round(duration))),
            "render_duration_sec": round(duration, 2),
            "location": str(continuity.get("location") or source_scene.get("location") or ""),
            "characters": characters,
            "action": str(beat.get("visual_action") or ""),
            "emotion": str(continuity.get("emotion") or source_scene.get("emotion") or ""),
            "props": props,
            "camera": f"{camera.get('shot_size', 'medium')} / {camera.get('movement', 'static')} / focus: {camera.get('focus', 'subject')}",
            "motion": self._motion(str(camera.get("movement") or ""), index),
            "voiceover": "" if audio_type == "silence" else audio_text,
            "subtitle": str(beat.get("on_screen_text") or audio_text),
            "audio_type": audio_type,
            "speaker": speaker,
            "voice_name": VOICE_BY_SPEAKER.get(speaker, "zh-CN-YunxiNeural"),
            "voice_rate": 3 if audio_type in {"narration", "internal"} else 2,
            "ambience": "weathered_harbor",
            "sound_cues": self._sound_cues(str(beat.get("visual_action") or ""), audio_type),
            "required_assets": list(dict.fromkeys(required_assets)),
            "source_evidence": beat.get("source_evidence", []),
            "frame_crop": self._frame_crop(camera, index),
            "frame_crop_locked": any(key in camera for key in ["zoom", "focus_x", "focus_y"]),
        }
        master_index = scene_index.get(source_scene_id)
        if shot["requires_unique_frame"]:
            verified = self._verified_frame_binding(shot["shot_id"], shot["source_event_ids"])
            if verified:
                shot["source_frame_id"] = verified
                shot["visual_readiness"] = "verified_unique_frame"
            else:
                shot["visual_readiness"] = "missing_unique_frame"
        elif master_index:
            master_id = f"shot_{master_index:03d}"
            if (self.video_dir / "shot_frames" / f"{master_id}.png").is_file():
                shot["source_frame_id"] = master_id
                shot["visual_readiness"] = "reusable_master_ready"
        return shot

    def _sound_cues(self, action: str, audio_type: str) -> list[str]:
        exclusive_rules = [
            (("光带", "蓝纹", "发光"), "anomaly_rise"),
            (("递回", "递还", "接过刀"), "metal_handoff"),
            (("高声宣布", "登记台"), "crowd_drop"),
        ]
        for tokens, cue in exclusive_rules:
            if any(token in action for token in tokens):
                return [cue]
        rules = [
            (("狂奔", "转身就跑", "沿着窄路"), "running_steps"),
            (("砸地", "滑落", "滑落地面"), "bundle_thud"),
            (("割断", "切绳", "绳结断"), "cord_snap"),
            (("一拳", "拳头", "挥拳"), "punch_whoosh"),
            (("跃开", "避开", "躲开"), "body_whoosh"),
            (("抓进手里", "抓走", "抓取", "抓起", "弯腰把海图"), "paper_grab"),
            (("扯住", "扯离", "拽离", "拉住绳", "拉绳"), "rope_pull"),
            (("抄进掌心", "捞起工具刀", "拿到短柄工具刀"), "metal_pickup"),
            (("投放", "系统", "规则"), "system_pulse"),
            (("拳", "压住", "逼退"), "tension_hit"),
            (("扣环", "指向", "视线"), "cloth_shift"),
        ]
        cues: list[str] = []
        for tokens, cue in rules:
            if any(token in action for token in tokens):
                cues.append(cue)
        if audio_type == "silence" and not cues:
            cues.append("movement_rustle")
        return list(dict.fromkeys(cues))[:2]

    def _verified_frame_binding(self, shot_id: str, source_event_ids: list[str]) -> str:
        registry_path = self.video_path("shot_frame_registry.json")
        if not registry_path.is_file():
            return ""
        try:
            registry = self.read_video_json("shot_frame_registry.json")
        except (OSError, ValueError, TypeError):
            return ""
        for record in registry.get("frames", []):
            if not isinstance(record, dict) or str(record.get("shot_id") or "") != shot_id:
                continue
            if record.get("status") not in {"generated", "approved"}:
                continue
            if [str(item) for item in record.get("source_event_ids", [])] != source_event_ids:
                continue
            source_frame_id = str(record.get("source_frame_id") or "")
            if source_frame_id and (self.video_dir / "shot_frames" / f"{source_frame_id}.png").is_file():
                return source_frame_id
        return ""

    def _motion(self, movement: str, index: int = 1) -> str:
        value = movement.lower()
        if any(token in value for token in ["pull", "zoom_out", "拉远"]):
            return "slow_zoom_out"
        if any(token in value for token in ["pan_left", "左移"]):
            return "pan_left"
        if any(token in value for token in ["pan_right", "右移"]):
            return "pan_right"
        if any(token in value for token in ["横扫", "横移", "扫镜"]):
            return "pan_right" if index % 2 == 0 else "pan_left"
        if any(token in value for token in ["跟拍", "急摇", "快速切近"]):
            return "pan_right" if index % 2 == 0 else "pan_left"
        if any(token in value for token in ["static", "静止"]):
            return "none"
        if any(token in value for token in ["推近", "轻推", "微推", "下压"]):
            return "slow_zoom_in"
        return "slow_zoom_in"

    def _frame_crop(self, camera: dict[str, Any], index: int) -> dict[str, float]:
        shot_size = str(camera.get("shot_size") or "medium").lower()
        default_zoom = 1.0 if "wide" in shot_size else 1.85 if "close" in shot_size else 1.35
        return {
            "zoom": max(1.0, min(3.0, float(camera.get("zoom") or default_zoom))),
            "focus_x": max(0.0, min(1.0, float(camera.get("focus_x") or (0.42 if index % 2 else 0.58)))),
            "focus_y": max(0.0, min(1.0, float(camera.get("focus_y") or 0.5))),
        }
