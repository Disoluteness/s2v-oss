"""The reference stage: measure a reference video, or say what was not measured.

Two things are being pinned here. First, the brief is a *measurement*: shot
count, hard-cut rate, sections at audio pauses and the technical facts FFmpeg
can see, with the threshold that produced the cuts. Second, every way of not
having that measurement — no reference, an unreadable one, one continuous
shot — is a different answer, and none of them is a rhythm.
"""

import base64
import itertools
import json
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api.app import db_models  # noqa: F401
from apps.api.app.db import Base
from apps.api.app.db_store import DatabaseStore
from apps.api.app.models import AssetUpload, ProjectCreate, RunCreate
from packages.agent_runner.models import AgentInput
from packages.agent_runner.runner import ReferenceResolution, RuleBasedAgentRunner
from packages.artifact_kit import ArtifactSchemaRegistry, ArtifactValidationError
from packages.pipeline_kit.loader import PipelineLoader
from packages.reference_kit import (
    MIN_SECTION_SECONDS,
    NOT_MEASURED,
    ReferenceVideoAnalyzer,
)

FFMPEG = shutil.which("ffmpeg")
requires_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required to measure a reference video",
)


# --- fixtures ---------------------------------------------------------------


def _run(args: list[str]) -> None:
    subprocess.run(
        [FFMPEG or "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        check=True,
        capture_output=True,
    )


def _shot(tmp_path: Path, name: str, graph: str, *, seconds: float = 2.0) -> Path:
    """Render one shot from a complete lavfi graph (``color=`` needs ``:s=``).

    The graph is passed whole because ``color=c=0x334455`` cannot be appended
    with ``=s=...``: FFmpeg reads the colour value up to the next ``:``, so
    appending silently produces an unparseable colour.
    """

    target = tmp_path / f"{name}.mp4"
    _run(
        [
            "-f",
            "lavfi",
            "-i",
            f"{graph}:d={seconds}",
            "-t",
            f"{seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ]
    )
    return target


def _concat(tmp_path: Path, shots: list[Path], *, name: str = "reference") -> Path:
    listing = tmp_path / f"{name}.txt"
    listing.write_text("\n".join(f"file '{shot}'" for shot in shots), encoding="utf-8")
    target = tmp_path / f"{name}.mp4"
    _run(
        [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ]
    )
    return target


def _textured_reference(tmp_path: Path) -> Path:
    """Three shots that look nothing alike: the cuts score well above 0.30."""

    return _concat(
        tmp_path,
        [
            _shot(tmp_path, "shot_a", "testsrc2=s=320x180:r=25"),
            _shot(tmp_path, "shot_b", "smptebars=s=320x180:r=25"),
            _shot(tmp_path, "shot_c", "testsrc=s=320x180:r=25"),
        ],
    )


def _flat_reference(tmp_path: Path) -> Path:
    """Three flat-colour cards: real cuts that score below FFmpeg's example 0.30."""

    return _concat(
        tmp_path,
        [
            _shot(tmp_path, "flat_a", "color=c=0x334455:s=320x180:r=25"),
            _shot(tmp_path, "flat_b", "color=c=0x884422:s=320x180:r=25"),
            _shot(tmp_path, "flat_c", "color=c=0x225588:s=320x180:r=25"),
        ],
    )


def _reference_with_a_pause(tmp_path: Path) -> Path:
    """Three shots, tone only in the first and last: the middle is a pause."""

    silent_video = _textured_reference(tmp_path)
    target = tmp_path / "reference_with_pause.mp4"
    _run(
        [
            "-i",
            str(silent_video),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=660:duration=2",
            "-filter_complex",
            "[1:a][2:a][3:a]concat=n=3:v=0:a=1[a]",
            "-map",
            "0:v",
            "-map",
            "[a]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(target),
        ]
    )
    return target


def _stage_definition(stage_key: str = "reference") -> dict:
    pipeline = PipelineLoader().get_pipeline("cinematic")
    return next(stage for stage in pipeline.stages if stage.stage_key == stage_key).model_dump()


def _agent_input(artifacts: dict | None = None) -> AgentInput:
    return AgentInput(
        run_id="run_reference",
        pipeline_key="cinematic",
        stage_key="reference",
        stage_definition=_stage_definition(),
        current_artifacts=artifacts or {},
    )


def _reference_entry(asset_id: str = "asset_ref", *, role: str | None = "reference", label: str = "mood reel") -> dict:
    entry = {"asset_id": asset_id, "asset_type": "source_video", "media_type": "video", "label": label}
    if role is not None:
        entry["role"] = role
    return entry


def _source_review(*entries: dict) -> dict:
    return {"source_media_review": {"version": "1.0", "source_assets": list(entries)}}


@contextmanager
def _resolved(path: Path | None = None, *, reason: str | None = None):
    yield ReferenceResolution(path=path, reason=reason)


# --- the measurement --------------------------------------------------------


def test_no_reference_is_unavailable_and_says_so() -> None:
    brief = ReferenceVideoAnalyzer().analyze(None)

    assert brief["reference_status"] == "unavailable"
    assert brief["sections"] == []
    assert brief["rhythm"] is None
    assert "no reference video was supplied" in brief["reason"]
    assert brief["not_measured"] == list(NOT_MEASURED)


def test_an_unreadable_reference_is_failed_not_silent(tmp_path: Path) -> None:
    brief = ReferenceVideoAnalyzer().analyze(tmp_path / "missing.mp4")

    assert brief["reference_status"] == "failed"
    assert "not readable" in brief["reason"]
    assert brief["sections"] == []


def test_a_corrupt_file_is_recorded_rather_than_raised(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"this is not a video")

    brief = ReferenceVideoAnalyzer().analyze(corrupt)

    assert brief["reference_status"] == "failed"
    assert "ffprobe could not read" in brief["reason"]


@requires_ffmpeg
def test_a_textured_reference_reports_shots_and_rhythm(tmp_path: Path) -> None:
    brief = ReferenceVideoAnalyzer().analyze(_textured_reference(tmp_path))

    assert brief["reference_status"] == "ok"
    assert brief["duration_seconds"] == pytest.approx(6.0, abs=0.2)
    assert brief["rhythm"]["shot_count"] == 3
    assert brief["rhythm"]["cut_count"] == 2
    assert brief["rhythm"]["median_shot_seconds"] == pytest.approx(2.0, abs=0.2)
    # 2 cuts in 6 s is 20 per minute: the label must carry the rule that made it.
    assert brief["rhythm"]["cuts_per_minute"] == pytest.approx(20.0, abs=2.0)
    assert brief["rhythm"]["label"] == "fast"
    assert "12" in brief["rhythm"]["label_rule"]
    assert brief["rhythm"]["cut_density_trend"] == "steady"
    # The threshold that produced the cuts travels in the brief.
    assert brief["visual"]["scene_threshold"] == pytest.approx(0.30)
    assert brief["visual"]["hard_cuts_only"] is True
    assert brief["visual"]["aspect_ratio"] == "16:9"
    assert brief["visual"]["has_audio"] is False


@requires_ffmpeg
def test_the_sections_tile_the_reference_and_partition_its_shots(tmp_path: Path) -> None:
    brief = ReferenceVideoAnalyzer().analyze(_textured_reference(tmp_path))

    sections = brief["sections"]
    assert sections[0]["start_seconds"] == 0.0
    assert sections[-1]["end_seconds"] == pytest.approx(brief["duration_seconds"], abs=0.001)
    for previous, current in itertools.pairwise(sections):
        assert current["start_seconds"] == pytest.approx(previous["end_seconds"], abs=0.001)
    assert sum(section["shot_count"] for section in sections) == brief["rhythm"]["shot_count"]
    # No audio at all: one section, and the reason names the missing track
    # instead of inventing acts.
    assert [section["split_reason"] for section in sections] == ["no_audio_track"]


@requires_ffmpeg
def test_a_single_continuous_shot_is_flat_not_ok(tmp_path: Path) -> None:
    source = _shot(tmp_path, "continuous", "testsrc2=s=320x180:r=25", seconds=4.0)

    brief = ReferenceVideoAnalyzer().analyze(source)

    assert brief["reference_status"] == "flat"
    assert brief["rhythm"]["shot_count"] == 1
    assert len(brief["sections"]) == 1
    assert "one continuous shot" in " ".join(brief["notes"])


@requires_ffmpeg
def test_a_low_contrast_reference_names_the_threshold_that_found_its_cuts(tmp_path: Path) -> None:
    """Flat colour cards score ~0.17, below FFmpeg's documented 0.30.

    Under-detecting would report "one continuous shot" for a three-shot
    reference, so the second pass runs lower — and says that it did.
    """

    brief = ReferenceVideoAnalyzer().analyze(_flat_reference(tmp_path))

    assert brief["reference_status"] == "ok"
    assert brief["visual"]["scene_threshold"] < 0.30
    assert any("confirm them against the reference" in note for note in brief["notes"])


@requires_ffmpeg
def test_audio_pauses_split_the_reference_into_sections(tmp_path: Path) -> None:
    brief = ReferenceVideoAnalyzer().analyze(_reference_with_a_pause(tmp_path))

    sections = brief["sections"]
    assert len(sections) >= 2
    assert sections[0]["split_reason"] == "start"
    assert sections[1]["split_reason"] == "audio_pause"
    # The pause sits in the middle shot, so the boundary is the pause's midpoint
    # rather than a cut: sections describe periods, they do not re-cut the piece.
    assert sections[1]["start_seconds"] == pytest.approx(3.0, abs=0.6)
    assert sum(section["shot_count"] for section in sections) == brief["rhythm"]["shot_count"]
    assert any("pause(s) of at least" in note for note in brief["notes"])
    assert MIN_SECTION_SECONDS == 1.0


# --- the contract -----------------------------------------------------------


def _valid_brief(tmp_path: Path) -> dict:
    return ReferenceVideoAnalyzer().analyze(_textured_reference(tmp_path))


def _validate(payload: dict) -> None:
    ArtifactSchemaRegistry().validate(artifact_type="reference_video_brief", payload=payload)


@requires_ffmpeg
def test_a_measured_brief_passes_its_own_contract(tmp_path: Path) -> None:
    _validate(_valid_brief(tmp_path))


@requires_ffmpeg
def test_a_status_that_contradicts_the_measurement_is_rejected(tmp_path: Path) -> None:
    brief = _valid_brief(tmp_path)

    no_measurement = dict(brief, reference_status="unavailable")
    with pytest.raises(Exception, match="cannot carry a measurement"):
        _validate(no_measurement)

    flat_with_three_shots = dict(brief, reference_status="flat")
    with pytest.raises(Exception, match="one continuous shot"):
        _validate(flat_with_three_shots)

    ok_without_sections = dict(brief, sections=[])
    with pytest.raises(Exception, match="must carry sections"):
        _validate(ok_without_sections)

    failed_without_reason = dict(
        brief,
        reference_status="failed",
        sections=[],
        rhythm=None,
        visual=None,
        duration_seconds=None,
        reason="  ",
    )
    with pytest.raises(ArtifactValidationError, match="must say why"):
        _validate(failed_without_reason)


@requires_ffmpeg
def test_sections_that_do_not_tile_are_rejected(tmp_path: Path) -> None:
    brief = _valid_brief(tmp_path)
    broken = json.loads(json.dumps(brief))
    broken["sections"][0]["end_seconds"] = broken["duration_seconds"] - 1.0

    with pytest.raises(Exception, match="last section must end"):
        _validate(broken)


@requires_ffmpeg
def test_shot_counts_must_add_up_across_sections(tmp_path: Path) -> None:
    brief = _valid_brief(tmp_path)
    broken = json.loads(json.dumps(brief))
    broken["sections"][0]["shot_count"] += 1

    with pytest.raises(Exception, match="sections account for"):
        _validate(broken)


def test_the_brief_does_not_accept_a_placeholder() -> None:
    """A placeholder would let "nobody measured this" look like a measurement."""

    with pytest.raises(ArtifactValidationError):
        _validate({"stage_key": "reference", "status": "placeholder"})


# --- the pipeline -----------------------------------------------------------


def test_cinematic_asks_for_the_reference_before_it_selects_clips() -> None:
    pipeline = PipelineLoader().get_pipeline("cinematic")
    stages = {stage.stage_key: stage for stage in pipeline.stages}

    assert pipeline.version == "0.2.0"
    reference = stages["reference"]
    assert reference.order == 4
    assert reference.output_artifact_types == ["reference_video_brief"]
    assert reference.requires_human_review is True
    assert reference.required_capabilities == []
    assert reference.optional_capabilities == ["media_analysis"]
    assert "reference_video_brief" in pipeline.artifact_contracts

    clip_selection = stages["clip_selection"]
    assert clip_selection.depends_on_stage_keys == ["analysis", "reference"]
    assert "reference_video_brief" in clip_selection.required_input_artifacts


# --- the stage --------------------------------------------------------------


def test_a_run_without_a_reference_records_that_instead_of_a_rhythm() -> None:
    output = RuleBasedAgentRunner().run_stage(_agent_input())

    assert output.artifact_type == "reference_video_brief"
    assert output.artifact_payload["reference_status"] == "unavailable"
    assert "no asset marked as a reference" in output.artifact_payload["reason"]
    assert output.risk_flags == ["reference_not_measured"]
    assert output.review_required is True
    assert output.next_action == "request_review"


@requires_ffmpeg
def test_an_unmarked_video_is_not_promoted_to_a_reference(tmp_path: Path) -> None:
    """A run full of footage is not a run with a reference."""

    artifacts = _source_review(_reference_entry(role="footage"), _reference_entry("asset_b", role="music"))
    output = RuleBasedAgentRunner(
        reference_source=lambda run_id, asset_id: _resolved(_textured_reference(tmp_path))
    ).run_stage(_agent_input(artifacts))

    assert output.artifact_payload["reference_status"] == "unavailable"


@requires_ffmpeg
def test_the_asset_marked_as_reference_is_measured(tmp_path: Path) -> None:
    reference = _textured_reference(tmp_path)
    output = RuleBasedAgentRunner(
        reference_source=lambda run_id, asset_id: _resolved(reference)
    ).run_stage(_agent_input(_source_review(_reference_entry())))

    brief = output.artifact_payload
    assert brief["reference_status"] == "ok"
    assert brief["source_label"] == "mood reel"
    assert brief["rhythm"]["shot_count"] == 3
    assert output.risk_flags == []
    _validate(brief)


@requires_ffmpeg
def test_a_second_reference_is_reported_not_silently_ignored(tmp_path: Path) -> None:
    reference = _textured_reference(tmp_path)
    artifacts = _source_review(_reference_entry(), _reference_entry("asset_ref2", label="alt"))
    output = RuleBasedAgentRunner(
        reference_source=lambda run_id, asset_id: _resolved(reference)
    ).run_stage(_agent_input(artifacts))

    assert any("2 assets are marked as references" in note for note in output.artifact_payload["notes"])


@requires_ffmpeg
def test_a_reference_that_cannot_be_opened_keeps_the_reason(tmp_path: Path) -> None:
    output = RuleBasedAgentRunner(
        reference_source=lambda run_id, asset_id: _resolved(
            reason="asset 'asset_ref' does not belong to this run"
        )
    ).run_stage(_agent_input(_source_review(_reference_entry())))

    brief = output.artifact_payload
    assert brief["reference_status"] == "unavailable"
    assert "does not belong to this run" in brief["reason"]
    assert output.risk_flags == ["reference_not_measured"]


def test_a_runtime_without_asset_access_says_so() -> None:
    output = RuleBasedAgentRunner().run_stage(
        _agent_input(_source_review(_reference_entry()))
    )

    brief = output.artifact_payload
    assert brief["reference_status"] == "unavailable"
    assert "this runtime cannot open run assets" in brief["reason"]
    # The label still names the asset the run meant, so the gap is traceable.
    assert brief["source_label"] == "mood reel"


@requires_ffmpeg
def test_a_flat_reference_is_a_risk_flag_not_a_pass(tmp_path: Path) -> None:
    continuous = _shot(tmp_path, "continuous", "testsrc2=s=320x180:r=25", seconds=4.0)
    output = RuleBasedAgentRunner(
        reference_source=lambda run_id, asset_id: _resolved(continuous)
    ).run_stage(_agent_input(_source_review(_reference_entry())))

    assert output.artifact_payload["reference_status"] == "flat"
    assert output.risk_flags == ["reference_has_no_cuts"]
    assert "one continuous shot" in output.summary


# --- the store's resolver ---------------------------------------------------


def _store(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'p7.db'}")
    Base.metadata.create_all(engine)
    session = Session(engine)
    store = DatabaseStore(session)
    store.storage.root = tmp_path / "storage"
    project = store.create_project(ProjectCreate(title="Reference"))
    run = store.create_run(
        project_id=project.project_id,
        payload=RunCreate(pipeline_key="cinematic", raw_script="用这支参考片的节奏剪。"),
        pipeline=PipelineLoader().get_pipeline("cinematic"),
    )
    return session, store, run


def test_the_store_turns_a_reference_asset_into_a_readable_file(tmp_path: Path) -> None:
    session, store, run = _store(tmp_path)
    payload = b"reference bytes, probed by nothing in this test"
    asset = store.upload_asset(
        run.run_id,
        AssetUpload(
            asset_type="reference_video",
            filename="mood-reel.mp4",
            content_base64=base64.b64encode(payload).decode(),
            mime_type="video/mp4",
        ),
    )

    with store._reference_source(run.run_id, asset.asset_id) as resolved:
        assert resolved.reason is None
        assert resolved.path is not None
        assert resolved.path.read_bytes() == payload
    # The temporary copy is gone once the stage is done with it.
    assert not Path(resolved.path).exists()
    session.close()


def test_the_store_refuses_another_runs_reference_asset(tmp_path: Path) -> None:
    session, store, run = _store(tmp_path)
    other_project = store.create_project(ProjectCreate(title="Other"))
    other_run = store.create_run(
        project_id=other_project.project_id,
        payload=RunCreate(pipeline_key="cinematic", raw_script="另一个项目"),
        pipeline=PipelineLoader().get_pipeline("cinematic"),
    )
    asset = store.upload_asset(
        other_run.run_id,
        AssetUpload(
            asset_type="reference_video",
            filename="not-yours.mp4",
            content_base64=base64.b64encode(b"other run").decode(),
            mime_type="video/mp4",
        ),
    )

    with store._reference_source(run.run_id, asset.asset_id) as resolved:
        assert resolved.path is None
        assert "does not belong to this run" in resolved.reason
    session.close()
