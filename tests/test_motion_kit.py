"""P8: motion graphics — a declarative ``motion_script`` in, a deterministic MP4 out.

The properties pinned here are the ones a reviewer relies on:

* **A script tiles its runtime.** Gaps, overlaps, a first scene that does not
  start at zero and a last scene that ends early are all rejected — a film whose
  timeline has a hole is a film with a frozen frame nobody asked for.
* **A script is not a stylesheet.** It names templates and carries words and
  numbers; margins, easing and colour roles are the engine's. Unknown keys are
  refused rather than ignored, so a script that tries to pin a pixel margin fails
  loudly instead of silently rendering the default.
* **The composer never invents copy.** Every string in a built script is a
  substring of the input; a sentence that does not fit is merged into a longer
  card, never dropped.
* **The renderer tells the truth.** Frame counts in the report add up to the
  output frame count, ``has_audio`` matches what was supplied, and an ``image``
  scene whose asset is missing fails instead of drawing a placeholder.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import shutil
import subprocess

import pytest
from harness import build_client
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api.app import (
    db_models,  # noqa: F401  (registers the tables)
    routes,  # noqa: F401
)
from apps.api.app.actor import ActorContext
from apps.api.app.db import Base
from apps.api.app.db_store import DatabaseStore
from apps.api.app.models import (
    ApprovalRequest,
    MotionRenderRequest,
    ProjectCreate,
    RunCreate,
)
from apps.api.app.repositories import DEFAULT_TENANT_ID
from apps.api.app.review_gate import ReviewGateError
from packages.artifact_kit.registry import ArtifactSchemaRegistry, ArtifactValidationError
from packages.motion_kit.builder import build_motion_script
from packages.motion_kit.easing import (
    clamp01,
    ease_in_out_cubic,
    ease_out_back,
    ease_out_cubic,
    ease_out_expo,
    progress,
)
from packages.motion_kit.models import (
    PALETTE_KEYS,
    TEMPLATE_KEYS,
    MotionRenderReportPayload,
    MotionScriptPayload,
)
from packages.motion_kit.theme import PALETTES, contrast_ratio, resolve_palette
from packages.pipeline_kit.loader import PipelineLoader

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not on PATH")

RAW_SCRIPT = (
    "视频制作正在变快。过去一周的成片，平均交付周期缩短了38%。"
    "第一，脚本一次过。第二，素材自动归档。第三，成片可复算。"
)
INTAKE = {
    "language": "zh-CN",
    "raw_script": RAW_SCRIPT,
    "target_platform": "douyin",
    "aspect_ratio": "9:16",
    "target_duration_seconds": 10,
}


# --------------------------------------------------------------------------- #
# Fixtures / builders
# --------------------------------------------------------------------------- #


def _script(**overrides) -> dict:
    payload = {
        "version": "1.0",
        "language": "zh-CN",
        "title": "测试短片",
        "width": 480,
        "height": 854,
        "fps": 24,
        "duration_seconds": 2.4,
        "theme": {"palette": "midnight"},
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "start_seconds": 0.0,
                "end_seconds": 1.2,
                "template": "title",
                "transition": "cut",
                "content": {"eyebrow": "动效短片", "headline": "测试标题"},
            },
            {
                "scene_id": "scene_02",
                "order": 2,
                "start_seconds": 1.2,
                "end_seconds": 2.4,
                "template": "statement",
                "transition": "dissolve",
                "content": {"text": "一句话说清楚一件事。"},
            },
        ],
        "notes": [],
    }
    payload.update(overrides)
    return payload


def _tiny_script(*, duration_seconds: float = 2.4) -> dict:
    """Two scenes at 480x854 — small enough to render inside a test."""

    return _script(duration_seconds=duration_seconds)


@pytest.fixture()
def store_env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'motion.db'}")
    Base.metadata.create_all(engine)
    session = Session(engine)
    store = DatabaseStore(session)
    store.storage.root = tmp_path / "storage"
    project = store.create_project(ProjectCreate(title="Motion graphics"))
    run = store.create_run(
        project_id=project.project_id,
        payload=RunCreate(
            raw_script=RAW_SCRIPT,
            target_platform="douyin",
            aspect_ratio="9:16",
            target_duration_seconds=6,
        ),
        pipeline=PipelineLoader().get_pipeline("animation"),
    )
    try:
        yield session, store, run
    finally:
        session.close()


def _append_motion_script(store: DatabaseStore, run_id: str, payload: dict | None = None):
    return store.artifacts.append_artifact(
        run_id=run_id,
        stage_key="motion_script",
        artifact_type="motion_script",
        payload=payload or _tiny_script(),
    )


# --------------------------------------------------------------------------- #
# The script contract
# --------------------------------------------------------------------------- #


def test_a_minimal_script_validates_and_round_trips() -> None:
    payload = _tiny_script()
    script = MotionScriptPayload.model_validate(payload)
    assert script.width == 480 and script.height == 854
    assert [scene.template for scene in script.scenes] == ["title", "statement"]
    assert script.to_payload() == MotionScriptPayload.model_validate(
        script.to_payload()
    ).to_payload()


def test_scenes_must_tile_the_runtime_without_gaps_or_overlaps() -> None:
    gapped = _tiny_script(duration_seconds=3.6)
    gapped["scenes"][1]["start_seconds"] = 1.5
    gapped["scenes"][1]["end_seconds"] = 3.6
    with pytest.raises(ValidationError, match="tile the runtime"):
        MotionScriptPayload.model_validate(gapped)

    late = _tiny_script()
    late["scenes"][0]["start_seconds"] = 0.3
    late["scenes"][0]["end_seconds"] = 1.5
    with pytest.raises(ValidationError, match="start at 0"):
        MotionScriptPayload.model_validate(late)

    short = _tiny_script(duration_seconds=3.0)
    with pytest.raises(ValidationError, match="the last scene ends at"):
        MotionScriptPayload.model_validate(short)


def test_a_scene_shorter_than_its_entrance_is_refused() -> None:
    hurried = _tiny_script(duration_seconds=1.9)
    hurried["scenes"][0]["end_seconds"] = 0.9
    hurried["scenes"][1]["start_seconds"] = 0.9
    hurried["scenes"][1]["end_seconds"] = 1.9
    with pytest.raises(ValidationError, match="at least 1.0s"):
        MotionScriptPayload.model_validate(hurried)


def test_scene_ids_and_order_are_pinned() -> None:
    duplicated = _tiny_script()
    duplicated["scenes"][1]["scene_id"] = "scene_01"
    with pytest.raises(ValidationError, match="scene_id values must be unique"):
        MotionScriptPayload.model_validate(duplicated)

    reordered = _tiny_script()
    reordered["scenes"][1]["order"] = 3
    with pytest.raises(ValidationError, match="ordered 1..n"):
        MotionScriptPayload.model_validate(reordered)

    bad_id = _tiny_script()
    bad_id["scenes"][0]["scene_id"] = "scene 01"
    with pytest.raises(ValidationError, match="scene_id"):
        MotionScriptPayload.model_validate(bad_id)


def test_canvas_must_be_even_because_yuv420p_subsamples_chroma() -> None:
    with pytest.raises(ValidationError, match="must be even"):
        MotionScriptPayload.model_validate(_script(width=481))
    with pytest.raises(ValidationError, match="must be even"):
        MotionScriptPayload.model_validate(_script(height=855))


def test_a_script_cannot_carry_style_keys() -> None:
    """Layout belongs to the engine; an unknown key is refused, not ignored."""

    styled = _tiny_script()
    styled["scenes"][1]["content"]["margin_px"] = 24
    with pytest.raises(ValidationError):
        MotionScriptPayload.model_validate(styled)

    styled_scene = _tiny_script()
    styled_scene["scenes"][1]["margin_px"] = 24
    with pytest.raises(ValidationError):
        MotionScriptPayload.model_validate(styled_scene)


def test_statement_emphasis_must_actually_occur_in_the_text() -> None:
    absent = _tiny_script()
    absent["scenes"][1]["content"]["emphasis"] = ["不存在"]
    with pytest.raises(ValidationError, match="emphasis"):
        MotionScriptPayload.model_validate(absent)

    repeated = _tiny_script()
    repeated["scenes"][1]["content"] = {
        "text": "可复算，可复算，再复算一次。",
        "emphasis": ["可复算", "可复算"],
    }
    with pytest.raises(ValidationError, match="listed twice"):
        MotionScriptPayload.model_validate(repeated)


def test_stat_decimals_must_match_the_value() -> None:
    scene = _tiny_script()["scenes"][1]
    scene["template"] = "stat"
    scene["content"] = {"value": 38.5, "decimals": 0, "suffix": "%", "label": "交付周期缩短"}
    payload = _tiny_script()
    payload["scenes"][1] = scene
    with pytest.raises(ValidationError, match="decimals"):
        MotionScriptPayload.model_validate(payload)

    scene["content"]["decimals"] = 1
    assert MotionScriptPayload.model_validate(payload).scenes[1].content.decimals == 1


def test_bars_reject_duplicate_labels_and_an_out_of_range_highlight() -> None:
    content = {
        "items": [{"label": "甲", "value": 4}, {"label": "甲", "value": 6}],
        "highlight_index": 0,
    }
    scene = _tiny_script()["scenes"][1]
    scene["template"] = "bars"
    scene["content"] = content
    payload = _tiny_script()
    payload["scenes"][1] = scene
    with pytest.raises(ValidationError, match="label"):
        MotionScriptPayload.model_validate(payload)

    content["items"] = [{"label": "甲", "value": 4}, {"label": "乙", "value": 6}]
    content["highlight_index"] = 2
    with pytest.raises(ValidationError, match="highlight_index"):
        MotionScriptPayload.model_validate(payload)


def test_the_template_and_palette_vocabularies_are_closed() -> None:
    assert len(TEMPLATE_KEYS) == 11
    assert len(PALETTE_KEYS) == 4
    assert set(TEMPLATE_KEYS) == {
        "title",
        "statement",
        "stat",
        "bars",
        "list",
        "compare",
        "quote",
        "steps",
        "chapter",
        "image",
        "outro",
    }
    bad = _tiny_script()
    bad["scenes"][1]["template"] = "carousel"
    with pytest.raises(ValidationError):
        MotionScriptPayload.model_validate(bad)
    with pytest.raises(ValidationError):
        MotionScriptPayload.model_validate(_script(theme={"palette": "neon"}))


# --------------------------------------------------------------------------- #
# Theme and easing
# --------------------------------------------------------------------------- #


def test_every_palette_meets_the_contrast_bar_its_type_relies_on() -> None:
    for key, palette in PALETTES.items():
        ink = contrast_ratio(palette.ink, palette.surface)
        muted = contrast_ratio(palette.ink_muted, palette.surface)
        accent = contrast_ratio(palette.accent, palette.surface)
        assert ink >= 7.0, f"{key}: body copy contrast {ink:.2f} is below AAA"
        assert muted >= 4.5, f"{key}: muted copy contrast {muted:.2f} is below AA"
        assert accent >= 4.5, f"{key}: accent contrast {accent:.2f} is below AA"


def test_an_unknown_palette_is_refused() -> None:
    assert resolve_palette("midnight") is PALETTES["midnight"]
    with pytest.raises(ValueError, match="unknown palette"):
        resolve_palette("neon")


def test_easing_curves_start_at_zero_and_end_at_one() -> None:
    for curve in (ease_out_cubic, ease_out_expo, ease_in_out_cubic):
        assert curve(0.0) == pytest.approx(0.0)
        assert curve(1.0) == pytest.approx(1.0)
        values = [curve(step / 10) for step in range(11)]
        assert values == sorted(values), "curve must not go backwards"


def test_ease_out_back_overshoots_then_settles() -> None:
    assert ease_out_back(0.0) == pytest.approx(0.0)
    assert ease_out_back(1.0) == pytest.approx(1.0)
    assert max(ease_out_back(step / 20) for step in range(21)) > 1.0


def test_progress_clamps_at_both_ends_and_survives_zero_duration() -> None:
    assert clamp01(-4) == 0.0 and clamp01(9) == 1.0
    assert progress(0.5, 0.5, 0.0) == 1.0
    assert progress(0.4, 0.5, 0.5) == 0.0
    assert progress(0.75, 0.5, 0.5) == pytest.approx(0.5)


# --------------------------------------------------------------------------- #
# Text layout (needs a CJK font, not just Pillow)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def cjk_faces():
    from packages.motion_kit.text import MotionFontError, resolve_faces

    try:
        return resolve_faces(None)
    except MotionFontError as exc:  # pragma: no cover - depends on host fonts
        pytest.skip(f"no CJK font on this host: {exc}")


def test_cjk_breaks_per_character_and_keeps_latin_words_whole(cjk_faces) -> None:
    from packages.motion_kit.text import font_for, wrap_text

    font = font_for("regular", 40)
    lines = wrap_text("可复算的 Render pipeline 一步到位", font, font.getlength("可复算的") * 1.6)
    assert len(lines) >= 2
    assert any("Render" in line for line in lines), "a Latin word must not be split"
    assert "".join(lines).replace(" ", "") == "可复算的Renderpipeline一步到位"


def test_no_line_starts_with_closing_punctuation_or_ends_with_opening(cjk_faces) -> None:
    from packages.motion_kit.text import font_for, wrap_text

    font = font_for("regular", 40)
    text = "他说（这一步）很关键，所以要记住「成片可复算」这句话。"
    for width in (font.getlength(text) * factor for factor in (0.3, 0.45, 0.6, 0.75)):
        for line in wrap_text(text, font, width):
            assert line[0] not in "，。、）」！？", line
            assert line[-1] not in "（「", line


def test_fit_text_shrinks_to_fit_and_avoids_a_stranded_glyph(cjk_faces) -> None:
    from packages.motion_kit.text import fit_text, font_for, wrap_text

    # 13 ideographs at 52px measure ~676px: two lines need the size to drop
    # below the start size (52px) so seven characters fit in the 360px measure.
    text = "这是一句需要自动缩放才能在两行放下的标题"
    size, font, lines = fit_text(
        text,
        weight="bold",
        family=None,
        max_width=360,
        max_lines=2,
        start_role="h1",
        unit=0.5,
    )
    assert len(lines) <= 2
    assert "".join(lines) == text
    start_size = 104 * 0.5
    start_font = font_for("bold", round(start_size), None)
    assert len(wrap_text(text, start_font, 360)) > 2, "the fixture must need shrinking"
    assert size < start_size, "the text had to shrink to fit two lines"
    if len(lines) > 1:
        assert font.getlength(lines[-1]) >= 360 * 0.2

    # Seven characters leave a single orphan on the second line at 52px (6 + 1);
    # the fitter steps down one size so all seven sit on one line together.
    orphan_text = "七个字不要落单"
    orphan_size, orphan_font, orphan_lines = fit_text(
        orphan_text,
        weight="bold",
        family=None,
        max_width=360,
        max_lines=2,
        start_role="h1",
        unit=0.5,
    )
    assert len(orphan_lines) == 1, orphan_lines
    assert orphan_size < start_size
    assert orphan_font.getlength(orphan_lines[0]) <= 360


# --------------------------------------------------------------------------- #
# The rule-based composer
# --------------------------------------------------------------------------- #


def test_the_composer_turns_an_enumeration_into_one_list() -> None:
    script = build_motion_script(intake=INTAKE)
    lists = [scene for scene in script["scenes"] if scene["template"] == "list"]
    assert len(lists) == 1
    assert lists[0]["content"]["items"] == ["脚本一次过", "素材自动归档", "成片可复算"]


def test_the_composer_reads_the_number_out_of_the_sentence() -> None:
    script = build_motion_script(intake=INTAKE)
    stats = [scene for scene in script["scenes"] if scene["template"] == "stat"]
    assert len(stats) == 1
    content = stats[0]["content"]
    assert content["value"] == 38.0
    assert content["decimals"] == 0
    assert content["suffix"] == "%"
    assert content["label"] == "平均交付周期缩短"
    assert content["context"] == "过去一周的成片"


def test_the_composer_does_not_say_a_line_twice() -> None:
    script = build_motion_script(intake=INTAKE)
    templates = [scene["template"] for scene in script["scenes"]]
    assert templates == ["title", "stat", "list", "outro"]
    headline = script["scenes"][0]["content"]["headline"]
    # The end card echoes the title rather than repeating a body sentence.
    assert script["scenes"][-1]["content"]["headline"] == headline
    body_texts = [scene["content"].get("text") for scene in script["scenes"][1:-1]]
    assert headline not in body_texts


def test_the_composer_tiles_the_target_runtime() -> None:
    script = build_motion_script(intake=INTAKE)
    scenes = script["scenes"]
    assert scenes[0]["start_seconds"] == 0.0
    assert scenes[-1]["end_seconds"] == pytest.approx(script["duration_seconds"])
    for previous, current in itertools.pairwise(scenes):
        assert current["start_seconds"] == pytest.approx(previous["end_seconds"])
    assert all(
        scene["end_seconds"] - scene["start_seconds"] >= 1.0 for scene in scenes
    ), "every scene must hold the screen for at least a second"


def test_the_composer_never_invents_words() -> None:
    script = build_motion_script(intake=INTAKE)
    allowed_template_copy = {"动效短片", "DOUYIN", "感谢观看", "下一条，再见"}
    for scene in script["scenes"]:
        for value in _string_values(scene["content"]):
            assert value in RAW_SCRIPT or value in allowed_template_copy, value


def _string_values(node) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [text for item in node for text in _string_values(item)]
    if isinstance(node, dict):
        return [text for item in node.values() for text in _string_values(item)]
    return []


def test_the_composer_maps_the_aspect_ratio_to_a_canvas() -> None:
    landscape = build_motion_script(intake={**INTAKE, "aspect_ratio": "16:9"})
    assert (landscape["width"], landscape["height"]) == (1920, 1080)
    square = build_motion_script(intake={**INTAKE, "aspect_ratio": "1:1"})
    assert (square["width"], square["height"]) == (1080, 1080)
    unknown = build_motion_script(intake={**INTAKE, "aspect_ratio": "21:9"})
    assert (unknown["width"], unknown["height"]) == (1080, 1920)


def test_a_long_script_is_merged_into_longer_cards_never_dropped() -> None:
    sentences = [
        "第一句话讲清楚背景。",
        "第二句话说明问题所在。",
        "第三句话给出解决办法。",
        "第四句话交代需要付出的代价。",
        "第五句话说明结果如何验证。",
    ]
    short = build_motion_script(
        intake={
            "language": "zh-CN",
            "raw_script": "".join(sentences),
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_seconds": 7,
        }
    )
    shown = "".join(_string_values([scene["content"] for scene in short["scenes"]]))
    for sentence in sentences:
        assert sentence.rstrip("。") in shown, sentence


def test_the_built_script_satisfies_its_own_contract() -> None:
    for intake in (INTAKE, {"language": "en-US", "raw_script": "Speed wins.", "target_duration_seconds": 6}):
        script = build_motion_script(intake=intake)
        MotionScriptPayload.model_validate(script)
        ArtifactSchemaRegistry().validate(artifact_type="motion_script", payload=script)


# --------------------------------------------------------------------------- #
# Registry, pipeline, runner
# --------------------------------------------------------------------------- #


def test_the_registry_knows_both_new_artifacts_and_accepts_no_placeholder() -> None:
    registry = ArtifactSchemaRegistry()
    for artifact_type in ("motion_script", "motion_render_report"):
        schema = registry.schema_for(artifact_type)
        assert schema is not None
        assert schema.schema_key == f"{artifact_type}.v1"
        assert schema.allow_placeholder is False
        placeholder = {"status": "placeholder", "stage_key": "render"}
        with pytest.raises(ArtifactValidationError):
            registry.validate(artifact_type=artifact_type, payload=placeholder)
    registry.validate(artifact_type="motion_script", payload=_tiny_script())
    with pytest.raises(ArtifactValidationError):
        registry.validate(artifact_type="motion_script", payload={"title": "no scenes"})


def test_the_animation_pipeline_puts_gates_where_decisions_are_made() -> None:
    pipeline = PipelineLoader().get_pipeline("animation")
    stages = {stage.stage_key: stage for stage in pipeline.stages}
    assert [stage.stage_key for stage in pipeline.ordered_stages()] == [
        "intake",
        "script",
        "motion_script",
        "render",
        "publish",
    ]
    assert stages["script"].requires_human_review is True
    assert stages["motion_script"].requires_human_review is True
    # The render gate is a gate on purpose: it is where a reviewer watches the
    # film, and the report it reviews is produced by the render call.
    assert stages["render"].requires_human_review is True
    assert stages["render"].output_artifact_types == ["motion_render_report"]
    assert stages["render"].required_capabilities == ["motion_graphics"]
    assert stages["publish"].requires_human_review is False
    # Keyless by construction: motion_graphics is local, everything paid is optional.
    assert "motion_graphics" in pipeline.required_capabilities
    assert "llm_generation" in pipeline.optional_capabilities
    assert "spoken_script" in stages["motion_script"].required_input_artifacts
    assert "motion_script" in stages["render"].required_input_artifacts
    assert "motion_render_report" in stages["publish"].required_input_artifacts


def test_the_runner_composes_the_storyboard_from_the_approved_words() -> None:
    from packages.agent_runner.models import AgentInput
    from packages.agent_runner.runner import RuleBasedAgentRunner

    pipeline = PipelineLoader().get_pipeline("animation")
    definition = next(stage for stage in pipeline.stages if stage.stage_key == "motion_script")
    output = RuleBasedAgentRunner().run_stage(
        AgentInput(
            run_id="run_motion",
            pipeline_key="animation",
            stage_key="motion_script",
            stage_definition=definition.model_dump(),
            current_artifacts={
                "intake_brief": INTAKE,
                "spoken_script": {
                    "version": "1.0",
                    "segments": [{"segment_id": "seg_1", "text": RAW_SCRIPT}],
                },
            },
        )
    )
    assert output.artifact_type == "motion_script"
    assert output.review_required is True
    assert output.next_action == "request_review"
    assert output.risk_flags == []
    assert [scene["template"] for scene in output.artifact_payload["scenes"]] == [
        "title",
        "stat",
        "list",
        "outro",
    ]


def test_the_runner_refuses_to_fabricate_a_render_report() -> None:
    from packages.agent_runner.models import AgentInput
    from packages.agent_runner.runner import RuleBasedAgentRunner

    pipeline = PipelineLoader().get_pipeline("animation")
    definition = next(stage for stage in pipeline.stages if stage.stage_key == "render")
    unrendered = RuleBasedAgentRunner().run_stage(
        AgentInput(
            run_id="run_motion",
            pipeline_key="animation",
            stage_key="render",
            stage_definition=definition.model_dump(),
            current_artifacts={"motion_script": _tiny_script()},
        )
    )
    assert unrendered.artifact_type is None
    assert unrendered.artifact_payload is None
    assert "motion_render_report_missing" in unrendered.risk_flags
    assert "motion-render" in unrendered.summary

    rendered = RuleBasedAgentRunner().run_stage(
        AgentInput(
            run_id="run_motion",
            pipeline_key="animation",
            stage_key="render",
            stage_definition=definition.model_dump(),
            current_artifacts={
                "motion_render_report": {
                    "status": "rendered",
                    "output": {"frame_count": 58, "duration_seconds": 2.4},
                    "timeline": {"scene_count": 2, "transitions": [{"kind": "dissolve"}]},
                }
            },
        )
    )
    assert rendered.artifact_type is None
    assert rendered.risk_flags == []
    assert "58 frame(s)" in rendered.summary


# --------------------------------------------------------------------------- #
# Template rendering (pixels, no encoder)
# --------------------------------------------------------------------------- #


def _probe_content(template: str, tmp_path) -> dict:
    if template == "image":
        path = tmp_path / "probe.png"
        _solid_png(path, (200, 120, 60), 320, 640)
        return {"image_asset_id": "asset_probe", "headline": "现场", "caption": "现场照片"}
    return {
        "title": {"eyebrow": "动效短片", "headline": "标题在这里", "subhead": "副标题一行"},
        "statement": {"text": "一句话说清楚一件事。", "emphasis": ["一件事"]},
        "stat": {"value": 38, "decimals": 0, "suffix": "%", "label": "平均交付周期缩短"},
        "bars": {
            "title": "交付周期",
            "items": [{"label": "甲", "value": 3}, {"label": "乙", "value": 7}],
            "highlight_index": 1,
        },
        "list": {"items": ["脚本一次过", "素材自动归档"], "numbered": True},
        "compare": {
            "left": {"title": "过去", "items": ["12 天", "人工剪辑"]},
            "right": {"title": "现在", "items": ["7 天", "自动合成"]},
        },
        "quote": {"quote": "成片可复算。", "attribution": "制作团队", "role": "制片人"},
        "steps": {
            "title": "三步出片",
            "steps": [
                {"title": "写脚本", "detail": "一次过"},
                {"title": "生成素材"},
                {"title": "合成"},
            ],
        },
        "chapter": {"index": 2, "title": "角色一致性", "subtitle": "同一张脸"},
        "outro": {"brand": "动效短片", "headline": "下一期见", "subline": "感谢观看"},
    }[template]


def _solid_png(path, color, width: int, height: int) -> None:
    from PIL import Image

    Image.new("RGB", (width, height), color).save(path)


def test_every_template_draws_something_over_the_backdrop(tmp_path, cjk_faces) -> None:
    from packages.motion_kit import canvas
    from packages.motion_kit.templates import TEMPLATE_RENDERERS, RenderContext
    from packages.motion_kit.theme import resolve_palette

    asset_path = tmp_path / "probe-asset.png"
    _solid_png(asset_path, (200, 120, 60), 320, 640)
    palette = resolve_palette("midnight")
    context = RenderContext(
        width=480,
        height=480,
        palette=palette,
        family=None,
        assets={"asset_probe": str(asset_path)},
    )
    bare = canvas.backdrop("midnight", 480, 480).convert("RGB")

    assert set(TEMPLATE_RENDERERS) == set(TEMPLATE_KEYS)
    for template, renderer in TEMPLATE_RENDERERS.items():
        scene = {
            "scene_id": "scene_probe",
            "order": 1,
            "start_seconds": 0.0,
            "end_seconds": 3.0,
            "template": template,
            "transition": "cut",
            "content": _probe_content(template, tmp_path),
        }
        script = _script(
            width=480,
            height=480,
            duration_seconds=3.0,
            scenes=[scene],
        )
        validate_payload = MotionScriptPayload.model_validate(script)
        content = validate_payload.scenes[0].content
        frame = renderer(context, content, 2.4, 3.0, seed=0)
        assert frame.size == (480, 480), template
        drawn = frame.convert("RGB")
        assert drawn.tobytes() != bare.tobytes(), f"{template} drew nothing"


# --------------------------------------------------------------------------- #
# Rendering through FFmpeg
# --------------------------------------------------------------------------- #


def _probe(path) -> dict:
    completed = subprocess.run(
        [
            FFPROBE or "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


@needs_ffmpeg
def test_a_render_produces_the_promised_geometry_and_no_audio_by_default(tmp_path) -> None:
    from packages.motion_kit.renderer import MotionRenderer, MotionRenderOptions

    output = tmp_path / "tiny.mp4"
    result = MotionRenderer().render(
        MotionScriptPayload.model_validate(_tiny_script()),
        output_path=output,
        options=MotionRenderOptions(preset="veryfast", crf=30),
    )
    assert output.exists() and output.stat().st_size > 0
    probe = _probe(output)
    streams = {entry["codec_type"]: entry for entry in probe["streams"]}
    assert set(streams) == {"video"}, "no audio was supplied, so none is encoded"
    video = streams["video"]
    assert (video["width"], video["height"]) == (480, 854)
    assert video["codec_name"] == "h264"
    assert video["pix_fmt"] == "yuv420p"
    assert video["r_frame_rate"] == "24/1"
    assert float(probe["format"]["duration"]) == pytest.approx(2.4, abs=0.1)
    assert result.has_audio is False
    assert result.frame_count == sum(entry.frame_count for entry in result.scenes)


@needs_ffmpeg
def test_narration_and_music_are_mixed_into_one_audio_track(tmp_path) -> None:
    from packages.motion_kit.renderer import MotionRenderer, MotionRenderOptions

    narration = tmp_path / "narration.wav"
    music = tmp_path / "music.wav"
    for path, frequency, rate in ((narration, 440, 24000), (music, 110, 44100)):
        subprocess.run(
            [
                FFMPEG or "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={frequency}:duration=2.4",
                "-ar",
                str(rate),
                str(path),
            ],
            check=True,
        )
    output = tmp_path / "sounded.mp4"
    result = MotionRenderer().render(
        MotionScriptPayload.model_validate(_tiny_script()),
        output_path=output,
        options=MotionRenderOptions(
            preset="veryfast",
            crf=30,
            narration_path=narration,
            music_path=music,
        ),
    )
    assert result.has_audio is True
    streams = {entry["codec_type"]: entry for entry in _probe(output)["streams"]}
    assert set(streams) == {"video", "audio"}
    assert streams["audio"]["codec_name"] == "aac"


@needs_ffmpeg
def test_the_same_script_renders_to_the_same_bytes(tmp_path) -> None:
    from packages.motion_kit.renderer import MotionRenderer, MotionRenderOptions

    script = MotionScriptPayload.model_validate(_tiny_script())
    options = MotionRenderOptions(preset="veryfast", crf=30)
    digests = []
    for name in ("first.mp4", "second.mp4"):
        target = tmp_path / name
        MotionRenderer().render(script, output_path=target, options=options)
        digests.append(hashlib.sha256(target.read_bytes()).hexdigest())
    assert digests[0] == digests[1]


@needs_ffmpeg
def test_an_image_scene_without_its_asset_fails_before_encoding(tmp_path) -> None:
    from packages.motion_kit.renderer import MotionRenderer
    from packages.motion_kit.templates import MotionAssetError

    payload = _script(
        width=480,
        height=480,
        duration_seconds=1.2,
        scenes=[
            {
                "scene_id": "scene_01",
                "order": 1,
                "start_seconds": 0.0,
                "end_seconds": 1.2,
                "template": "image",
                "transition": "cut",
                "content": {"image_asset_id": "asset_missing"},
            }
        ],
    )
    with pytest.raises(MotionAssetError, match="asset_missing"):
        MotionRenderer().render(
            MotionScriptPayload.model_validate(payload),
            output_path=tmp_path / "never.mp4",
        )


# --------------------------------------------------------------------------- #
# Store: the render is recorded, and the gate cannot be approved before it
# --------------------------------------------------------------------------- #


@needs_ffmpeg
def test_render_motion_records_the_invocation_asset_and_report(store_env) -> None:
    _session, store, run = store_env
    artifact = _append_motion_script(store, run.run_id)
    invocation, asset, report = store.render_motion(
        run.run_id,
        MotionRenderRequest(
            motion_script_artifact_id=artifact.artifact_id,
            filename="motion.mp4",
            preset="veryfast",
            crf=30,
        ),
    )
    assert invocation.tool_key == "local_motion_renderer"
    assert invocation.provider == "local"
    assert asset.asset_type == "rendered_video"
    assert asset.mime_type == "video/mp4"
    assert (asset.width, asset.height) == (480, 854)
    assert report.artifact_type == "motion_render_report"
    assert report.stage_key == "render"
    assert report.payload["motion_script_artifact_id"] == artifact.artifact_id
    assert report.payload["output"]["asset_id"] == asset.asset_id
    assert report.payload["settings"]["crf"] == 30
    assert report.payload["settings"]["preset"] == "veryfast"
    assert report.payload["settings"]["grain"] is False
    assert report.payload["audio"]["has_audio"] is False

    timeline = report.payload["timeline"]
    assert timeline["scene_count"] == 2
    assert [entry["scene_id"] for entry in timeline["scenes"]] == ["scene_01", "scene_02"]
    assert sum(entry["frame_count"] for entry in timeline["scenes"]) == (
        report.payload["output"]["frame_count"]
    )
    MotionRenderReportPayload.model_validate(report.payload)
    # The stored report is validated again by the registry on later reads.
    ArtifactSchemaRegistry().validate(
        artifact_type="motion_render_report",
        payload=report.payload,
    )


@needs_ffmpeg
def test_render_motion_refuses_a_script_that_belongs_to_another_run(store_env, tmp_path) -> None:
    _session, store, run = store_env
    other_project = store.create_project(ProjectCreate(title="Other"))
    other_run = store.create_run(
        project_id=other_project.project_id,
        payload=RunCreate(raw_script="另一支片子的稿子。", target_platform="douyin"),
        pipeline=PipelineLoader().get_pipeline("animation"),
    )
    foreign = _append_motion_script(store, other_run.run_id)
    with pytest.raises(ValueError, match="does not belong to this run"):
        store.render_motion(
            run.run_id,
            MotionRenderRequest(
                motion_script_artifact_id=foreign.artifact_id,
                preset="veryfast",
                crf=30,
            ),
        )
    with pytest.raises(ValueError, match="does not belong to this run"):
        store.render_motion(
            run.run_id,
            MotionRenderRequest(
                motion_script_artifact_id=foreign.artifact_id,
                narration_audio_asset_id="asset_nope",
                preset="veryfast",
                crf=30,
            ),
        )


@needs_ffmpeg
def test_the_render_gate_waits_for_the_film_and_can_then_be_approved(store_env) -> None:
    _session, store, run = store_env
    started = store.start_run(run.run_id)
    assert started.current_stage_key == "script"

    store.review_stage(
        run.run_id,
        "script",
        ApprovalRequest(decision="approved", comment="words are right"),
    )
    advanced = store.review_stage(
        run.run_id,
        "motion_script",
        ApprovalRequest(decision="approved", comment="storyboard is right"),
    )
    assert advanced.current_stage_key == "render"

    # No report exists yet: the gate must have opened with nothing to show for
    # itself, and must not have fabricated one.
    current = store.artifacts.list_artifacts(run.run_id, current_only=True)
    assert not any(
        artifact.artifact_type == "motion_render_report" for artifact in current
    )
    # ...and a gate with nothing to show cannot be approved into a finished run:
    # approving render before the render call is refused, and the run stays put.
    with pytest.raises(ReviewGateError) as premature:
        store.review_stage(
            run.run_id,
            "render",
            ApprovalRequest(decision="approved", comment="approve nothing"),
        )
    assert premature.value.code == "stage_outputs_missing"
    assert premature.value.details["missing_artifact_types"] == ["motion_render_report"]
    assert store.runs.get_run(run.run_id).status != "completed"

    script_artifact = next(
        artifact for artifact in current if artifact.artifact_type == "motion_script"
    )
    store.render_motion(
        run.run_id,
        MotionRenderRequest(
            motion_script_artifact_id=script_artifact.artifact_id,
            preset="veryfast",
            crf=30,
        ),
    )
    # Rendering re-snapshots the open gate request, so the approval below is
    # recorded against the report the reviewer actually saw.
    finished = store.review_stage(
        run.run_id,
        "render",
        ApprovalRequest(decision="approved", comment="cut is clean"),
    )
    assert finished.status == "completed"
    assert finished.current_stage_key is None
    types = [
        artifact.artifact_type
        for artifact in store.artifacts.list_artifacts(run.run_id, current_only=True)
    ]
    assert "motion_render_report" in types
    assert "publish_package" in types


@needs_ffmpeg
def test_the_motion_render_endpoint_returns_the_invocation_asset_and_report(tmp_path) -> None:
    client = build_client(tmp_path / "motion-http.db")
    try:
        client.store.ensure_default_seat(
            ActorContext(
                actor_id="system",
                tenant_id=DEFAULT_TENANT_ID,
                display_name="Internal System",
                source="default",
            )
        )
        project = client.store.create_project(ProjectCreate(title="Motion HTTP"))
        run = client.store.create_run(
            project_id=project.project_id,
            payload=RunCreate(
                raw_script=RAW_SCRIPT,
                target_platform="douyin",
                aspect_ratio="9:16",
                target_duration_seconds=6,
            ),
            pipeline=PipelineLoader().get_pipeline("animation"),
        )
        artifact = _append_motion_script(client.store, run.run_id)
        client.store.session.commit()

        status, _headers, body = client.request(
            "POST",
            f"/api/runs/{run.run_id}/motion-render",
            json_body={
                "motion_script_artifact_id": artifact.artifact_id,
                "filename": "http.mp4",
                "preset": "veryfast",
                "crf": 30,
            },
            actor_id="system",
        )
        assert status == 200, body
        assert body["invocation"]["tool_key"] == "local_motion_renderer"
        assert body["asset"]["asset_type"] == "rendered_video"
        assert body["artifact"]["artifact_type"] == "motion_render_report"
        assert body["artifact"]["payload"]["output"]["asset_id"] == body["asset"]["asset_id"]

        status, _headers, body = client.request(
            "POST",
            f"/api/runs/{run.run_id}/motion-render",
            json_body={"motion_script_artifact_id": "artifact_nowhere"},
            actor_id="system",
        )
        assert status == 400
        assert "does not belong to this run" in body["detail"]["message"]

        status, _headers, body = client.request(
            "POST",
            "/api/runs/run_nowhere/motion-render",
            json_body={"motion_script_artifact_id": "artifact_nowhere"},
            actor_id="system",
        )
        assert status == 404
    finally:
        client.close()
