"""The motion renderer: script → frames → H.264 MP4 via an FFmpeg pipe.

Frames are produced in-process with Pillow and streamed as ``rgb24`` into
FFmpeg's stdin, so no intermediate image sequence touches disk. A frame is a
pure function of ``(script, frame_index)``: the same script renders to the
same bytes (given the same FFmpeg build), which is what makes the output
auditable and the tests meaningful.

Scene changes are owned by the incoming scene's ``transition``: ``cut``
switches on the first frame of the new scene, ``dissolve`` and ``wipe`` blend
over the first fraction of a second, and ``dip`` passes through the backdrop
colour. A global chrome layer (progress rail, scene counter) sits above the
composite, and a subtle grain and the final fade sit above that.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from packages.motion_kit import canvas
from packages.motion_kit.easing import ease_in_out_cubic, ease_out_cubic
from packages.motion_kit.models import (
    ImageScene,
    MotionScriptPayload,
)
from packages.motion_kit.templates import (
    TEMPLATE_RENDERERS,
    MotionAssetError,
    RenderContext,
)
from packages.motion_kit.text import draw_tracked, font_for, resolve_faces, type_size
from packages.motion_kit.theme import resolve_palette

#: How long each non-cut transition plays, before it is clamped to the scenes.
TRANSITION_SECONDS: dict[str, float] = {
    "cut": 0.0,
    "dissolve": 0.45,
    "dip": 0.5,
    "wipe": 0.55,
}

#: Fraction of the shorter adjacent scene a transition may occupy.
_TRANSITION_SHARE = 0.42

#: Duration of the closing fade on the last scene.
_FINAL_FADE_SECONDS = 0.55


@dataclass(frozen=True)
class MotionRenderOptions:
    crf: int = 20
    preset: str = "medium"
    narration_path: Path | None = None
    music_path: Path | None = None
    bgm_volume: float = 0.18
    audio_fade_seconds: float = 0.6
    timeout_seconds: int = 900
    #: Per-frame temporal grain. Off by default on purpose: the backdrop already
    #: carries a static dither against banding, and temporal noise multiplies
    #: the encoded size roughly a hundredfold for a texture most films do not want.
    grain: bool = False


@dataclass(frozen=True)
class SceneFrameCount:
    scene_id: str
    template: str
    start_seconds: float
    end_seconds: float
    frame_count: int


@dataclass(frozen=True)
class MotionTransition:
    at_seconds: float
    kind: str
    duration_seconds: float


@dataclass(frozen=True)
class MotionRenderResult:
    output_path: Path
    width: int
    height: int
    fps: int
    duration_seconds: float
    frame_count: int
    has_audio: bool
    scenes: list[SceneFrameCount] = field(default_factory=list)
    transitions: list[MotionTransition] = field(default_factory=list)
    palette: str = ""
    font_family: str = ""
    notes: list[str] = field(default_factory=list)
    command: list[str] = field(default_factory=list)
    codec: str = "h264"
    pixel_format: str = "yuv420p"


class MotionRenderer:
    """Renders a validated :class:`MotionScriptPayload` to an MP4 file."""

    renderer_key = "local_motion_renderer"

    def __init__(self, *, ffmpeg_path: str | None = None) -> None:
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")

    def check_availability(self) -> bool:
        return bool(self.ffmpeg_path)

    # -- public API -------------------------------------------------------- #

    def render(
        self,
        script: MotionScriptPayload,
        *,
        output_path: Path,
        assets: dict[str, str] | None = None,
        options: MotionRenderOptions | None = None,
    ) -> MotionRenderResult:
        options = options or MotionRenderOptions()
        if not self.ffmpeg_path:
            raise RuntimeError("ffmpeg binary is required to render a motion script")
        width, height, fps = script.width, script.height, script.fps
        duration = float(script.duration_seconds)
        total_frames = max(1, round(duration * fps))

        asset_map = dict(assets or {})
        self._require_assets(script, asset_map)

        palette = resolve_palette(script.theme.palette)
        regular_face, _ = resolve_faces(script.theme.font_family)
        context = RenderContext(
            width=width,
            height=height,
            palette=palette,
            family=script.theme.font_family,
            assets=asset_map,
        )
        # Warm the font cache before spawning FFmpeg, so a font problem is a
        # clear MotionFontError rather than a half-written video.
        font_for("regular", type_size("body", context.unit), script.theme.font_family)
        font_for("bold", type_size("h1", context.unit), script.theme.font_family)

        scenes = list(script.scenes)
        ownership = self._frame_owners(scenes, total_frames, fps)
        transition_table = self._transition_table(scenes)
        notes = list(script.notes)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = self._build_command(
            script,
            output_path=output_path,
            options=options,
            total_frames=total_frames,
        )
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert process.stdin is not None
        assert process.stderr is not None
        try:
            for frame_index in range(total_frames):
                t = frame_index / fps
                frame = self._compose_frame(
                    context=context,
                    script=script,
                    scenes=scenes,
                    transition_table=transition_table,
                    owner=ownership[frame_index],
                    t=t,
                    duration=duration,
                )
                if options.grain:
                    canvas.apply_grain(frame, frame_index)
                process.stdin.write(frame.convert("RGB").tobytes())
            process.stdin.close()
            stderr = process.stderr.read()
            return_code = process.wait(timeout=options.timeout_seconds)
        except BrokenPipeError as exc:
            process.kill()
            stderr = process.stderr.read()
            raise RuntimeError(f"ffmpeg closed the pipe: {_tail(stderr)}") from exc
        except BaseException:
            process.kill()
            process.wait()
            raise
        if return_code != 0:
            raise RuntimeError(f"ffmpeg failed: {_tail(stderr)}")

        # Report the timeline the file actually contains: each scene's span is
        # its first and last owned frame, not the script's nominal decimals. The
        # spans therefore land on frame edges and tile the output exactly.
        first_frame: dict[int, int] = {}
        last_frame: dict[int, int] = {}
        for position, owner in enumerate(ownership):
            first_frame.setdefault(owner, position)
            last_frame[owner] = position
        scene_frames = []
        for index, scene in enumerate(scenes):
            frames = sum(1 for owner in ownership if owner == index)
            if index in first_frame:
                start_seconds = round(first_frame[index] / fps, 4)
                end_seconds = round((last_frame[index] + 1) / fps, 4)
            else:  # a scene shorter than one frame interval drew nothing
                start_seconds = round(scene.start_seconds, 4)
                end_seconds = round(scene.end_seconds, 4)
            scene_frames.append(
                SceneFrameCount(
                    scene_id=scene.scene_id,
                    template=scene.template,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    frame_count=frames,
                )
            )
        if any(entry.frame_count == 0 for entry in scene_frames):
            empty = [entry.scene_id for entry in scene_frames if entry.frame_count == 0]
            notes.append(
                "scene(s) shorter than one frame interval produced no frames: " + ", ".join(empty)
            )
        has_audio = bool(options.narration_path or options.music_path)
        return MotionRenderResult(
            output_path=output_path,
            width=width,
            height=height,
            fps=fps,
            duration_seconds=round(total_frames / fps, 4),
            frame_count=total_frames,
            has_audio=has_audio,
            scenes=scene_frames,
            transitions=self._active_transitions(
                scenes,
                transition_table,
                starts=[entry.start_seconds for entry in scene_frames],
            ),
            palette=script.theme.palette,
            font_family=regular_face.family,
            notes=notes,
            command=command,
        )

    # -- planning helpers -------------------------------------------------- #

    @staticmethod
    def _require_assets(script: MotionScriptPayload, assets: dict[str, str]) -> None:
        missing = sorted(
            {
                scene.content.image_asset_id
                for scene in script.scenes
                if isinstance(scene, ImageScene) and scene.content.image_asset_id not in assets
            }
        )
        if missing:
            raise MotionAssetError(
                "image scene(s) reference asset(s) with no local file: " + ", ".join(missing)
            )

    @staticmethod
    def _frame_owners(scenes: list[Any], total_frames: int, fps: int) -> list[int]:
        owners: list[int] = []
        for frame_index in range(total_frames):
            t = frame_index / fps
            owner = 0
            for index, scene in enumerate(scenes):
                if t >= scene.start_seconds - 1e-9:
                    owner = index
            owners.append(owner)
        return owners

    @staticmethod
    def _transition_table(scenes: list[Any]) -> list[dict[str, Any] | None]:
        table: list[dict[str, Any] | None] = [None]
        for index in range(1, len(scenes)):
            scene = scenes[index]
            previous = scenes[index - 1]
            kind = scene.transition
            if kind == "cut":
                table.append(None)
                continue
            duration = TRANSITION_SECONDS.get(kind, 0.45)
            limit = _TRANSITION_SHARE * min(
                scene.end_seconds - scene.start_seconds,
                previous.end_seconds - previous.start_seconds,
            )
            duration = min(duration, limit)
            if duration <= 1e-3:
                table.append(None)
                continue
            table.append({"kind": kind, "duration": duration})
        return table

    @staticmethod
    def _active_transitions(
        scenes: list[Any],
        table: list[dict[str, Any] | None],
        *,
        starts: list[float] | None = None,
    ) -> list[MotionTransition]:
        entries = []
        for index in range(1, len(scenes)):
            entry = table[index]
            if entry is None:
                continue
            at = starts[index] if starts else scenes[index].start_seconds
            entries.append(
                MotionTransition(
                    at_seconds=round(at, 4),
                    kind=entry["kind"],
                    duration_seconds=round(entry["duration"], 4),
                )
            )
        return entries

    # -- ffmpeg command ---------------------------------------------------- #

    def _build_command(
        self,
        script: MotionScriptPayload,
        *,
        output_path: Path,
        options: MotionRenderOptions,
        total_frames: int,
    ) -> list[str]:
        width, height, fps = script.width, script.height, script.fps
        duration = total_frames / fps
        command = [
            self.ffmpeg_path or "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(fps),
            "-i",
            "pipe:0",
        ]
        next_input = 1
        narration_index: int | None = None
        music_index: int | None = None
        if options.narration_path is not None:
            command.extend(["-i", str(options.narration_path)])
            narration_index = next_input
            next_input += 1
        if options.music_path is not None:
            command.extend(["-stream_loop", "-1", "-i", str(options.music_path)])
            music_index = next_input
            next_input += 1

        filters: list[str] = []
        labels: list[str] = []
        if narration_index is not None:
            filters.append(
                f"[{narration_index}:a]aresample=48000,apad=whole_dur={duration:.3f}[a_n]"
            )
            labels.append("[a_n]")
        if music_index is not None:
            filters.append(
                f"[{music_index}:a]aresample=48000,volume={options.bgm_volume:.3f}[a_m]"
            )
            labels.append("[a_m]")

        command.extend(["-map", "0:v"])
        if labels:
            fade_start = max(0.0, duration - options.audio_fade_seconds)
            tail = (
                f"atrim=0:{duration:.3f},"
                f"afade=t=out:st={fade_start:.3f}:d={options.audio_fade_seconds:.3f}[a]"
            )
            if len(labels) == 1:
                filters.append(labels[0] + tail)
            else:
                filters.append(
                    "".join(labels)
                    + f"amix=inputs={len(labels)}:duration=longest:dropout_transition=0,{tail}"
                )
            command.extend(["-map", "[a]"])
        if filters:
            command.extend(["-filter_complex", ";".join(filters)])

        command.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                options.preset,
                "-crf",
                str(options.crf),
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(fps),
            ]
        )
        if labels:
            command.extend(["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"])
        command.extend(["-t", f"{duration:.3f}", "-movflags", "+faststart", str(output_path)])
        return command

    # -- frame composition ------------------------------------------------- #

    def _compose_frame(
        self,
        *,
        context: RenderContext,
        script: MotionScriptPayload,
        scenes: list[Any],
        transition_table: list[dict[str, Any] | None],
        owner: int,
        t: float,
        duration: float,
    ) -> Image.Image:
        scene = scenes[owner]
        frame = self._render_scene(context, scene, t - scene.start_seconds, duration, owner + 1)
        transition = transition_table[owner] if owner > 0 else None
        if transition is not None:
            elapsed = t - scene.start_seconds
            if elapsed < transition["duration"]:
                previous = scenes[owner - 1]
                before = self._render_scene(
                    context, previous, t - previous.start_seconds, duration, owner
                )
                weight = ease_in_out_cubic(elapsed / transition["duration"])
                frame = self._blend(before, frame, transition["kind"], weight, context)
        self._draw_chrome(context, frame, t, duration, owner, scenes)
        self._apply_final_fade(context, frame, t, duration, owner, len(scenes))
        return frame

    def _render_scene(
        self, context: RenderContext, scene: Any, local_time: float, duration: float, seed: int
    ) -> Image.Image:
        renderer = TEMPLATE_RENDERERS[scene.template]
        return renderer(context, scene.content, max(0.0, local_time), duration, seed)

    def _blend(
        self, before: Image.Image, after: Image.Image, kind: str, weight: float, context: RenderContext
    ) -> Image.Image:
        if kind == "dissolve":
            return Image.blend(before, after, weight)
        if kind == "dip":
            backdrop_colour = context.palette.bg_bottom
            solid = Image.new("RGBA", before.size, (*backdrop_colour, 255))
            if weight < 0.5:
                return Image.blend(before, solid, ease_in_out_cubic(weight * 2.0))
            return Image.blend(solid, after, ease_in_out_cubic((weight - 0.5) * 2.0))
        if kind == "wipe":
            return Image.composite(after, before, self._wipe_mask(before.size, weight))
        return after

    @staticmethod
    def _wipe_mask(size: tuple[int, int], weight: float) -> Image.Image:
        width, height = size
        soft = max(1, width // 12)
        edge = round((width + soft) * (ease_out_cubic(weight)))
        strip = Image.new("L", (width, 1), 0)
        pixels = strip.load()
        for x in range(width):
            if x <= edge - soft:
                pixels[x, 0] = 255
            elif x >= edge:
                pixels[x, 0] = 0
            else:
                pixels[x, 0] = round(255 * (edge - x) / soft)
        return strip.resize((width, height), Image.Resampling.NEAREST)

    # -- global chrome ----------------------------------------------------- #

    def _draw_chrome(
        self,
        context: RenderContext,
        frame: Image.Image,
        t: float,
        duration: float,
        owner: int,
        scenes: list[Any],
    ) -> None:
        """Progress rail with scene ticks and the ``03 / 08`` counter."""

        draw = ImageDraw.Draw(frame, "RGBA")
        palette = context.palette
        safe = context.safe
        unit = context.unit
        if context.portrait:
            rail_y = context.height - round(context.height * 0.076)
        elif context.landscape:
            rail_y = context.height - round(context.height * 0.062)
        else:
            rail_y = context.height - round(context.height * 0.072)
        left, right = safe.left, safe.right
        rail_w = right - left
        thickness = max(2, round(2 * unit))

        draw.rectangle(
            (left, rail_y, right, rail_y + thickness - 1),
            fill=canvas.rgba(palette.ink_muted, 0.26),
        )
        done = min(max(t / max(duration, 1e-6), 0.0), 1.0)
        filled = round(rail_w * done)
        if filled > 0:
            draw.rectangle(
                (left, rail_y, left + filled, rail_y + thickness - 1),
                fill=canvas.rgba(palette.accent, 0.95),
            )
        tick_h = max(4, round(8 * unit))
        for scene in scenes[1:]:
            tick_x = left + round(rail_w * min(max(scene.start_seconds / duration, 0.0), 1.0))
            draw.rectangle(
                (tick_x - max(1, round(unit)), rail_y - tick_h, tick_x + max(1, round(unit)), rail_y - 1),
                fill=canvas.rgba(palette.ink_muted, 0.55),
            )
        counter_font = font_for(
            "bold", max(10, round(type_size("micro", unit) * 0.9)), context.family
        )
        draw_tracked(
            draw,
            (right, rail_y - counter_font.size - round(14 * unit)),
            f"{owner + 1:02d} / {len(scenes):02d}",
            counter_font,
            canvas.rgba(palette.ink_muted, 0.85),
            tracking=counter_font.size * 0.14,
            anchor_x="r",
        )

    def _apply_final_fade(
        self,
        context: RenderContext,
        frame: Image.Image,
        t: float,
        duration: float,
        owner: int,
        scene_count: int,
    ) -> None:
        if owner != scene_count - 1:
            return
        remaining = duration - t
        if remaining >= _FINAL_FADE_SECONDS:
            return
        weight = 1.0 - max(remaining, 0.0) / _FINAL_FADE_SECONDS
        solid = Image.new("RGBA", frame.size, (*context.palette.bg_bottom, 255))
        frame.paste(Image.blend(frame, solid, ease_out_cubic(weight)))


def _tail(stderr: bytes | None, limit: int = 1500) -> str:
    if not stderr:
        return "no stderr output"
    text = stderr.decode("utf-8", errors="replace").strip()
    return text[-limit:] or "no stderr output"


__all__ = [
    "TRANSITION_SECONDS",
    "MotionRenderOptions",
    "MotionRenderResult",
    "MotionRenderer",
    "MotionTransition",
    "SceneFrameCount",
]
