import json
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api.app import db_models  # noqa: F401
from apps.api.app.db import Base
from apps.api.app.db_store import DatabaseStore
from apps.api.app.models import (
    EditOperation,
    EditSegmentRequest,
    EditToolRequest,
    FootageSearchRequest,
    ProjectCreate,
    RunCreate,
)
from packages.edit_kit import FfmpegEditWorker
from packages.footage_kit import FootageLibrary
from packages.pipeline_kit.loader import PipelineLoader
from packages.tool_kit.preflight import build_preflight_report
from packages.tool_kit.registry import ToolRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _two_entries() -> list[dict]:
    return [
        {
            "footage_id": "clip_a",
            "title": "Calm Dawn",
            "description": "A calm gradient",
            "tags": ["calm", "渐变"],
            "duration_seconds": 3.0,
            "aspect_ratio": "16:9",
            "license": "CC-BY-4.0",
            "attribution": "Credit the archive",
            "file": "clips/clip_a.mp4",
        },
        {
            "footage_id": "clip_b",
            "title": "Calm Night",
            "description": "A calm abstract plate",
            "tags": ["calm", "abstract"],
            "duration_seconds": 4.0,
            "aspect_ratio": "16:9",
            "license": "generated-sample",
            "attribution": "Made locally",
            "file": "clips/clip_b.mp4",
        },
    ]


def _library(
    tmp_path: Path,
    entries: list[dict],
    *,
    real_clips: bool = False,
    library_key: str = "test_library",
) -> FootageLibrary:
    root = tmp_path / "footage_library"
    (root / "clips").mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "library_key": library_key,
                "display_name": "Test Library",
                "entries": entries,
            }
        ),
        encoding="utf-8",
    )
    for entry in entries:
        target = root / entry["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if real_clips:
            subprocess.run(
                [
                    shutil.which("ffmpeg") or "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=0x334455:s=320x180:d={entry['duration_seconds']}:r=25",
                    "-t",
                    f"{entry['duration_seconds']}",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(target),
                ],
                check=True,
                capture_output=True,
            )
        else:
            target.write_bytes(b"placeholder bytes; never probed in this test")
    return FootageLibrary.load(root)


def _write_colour_clip(path: Path, *, size: str, fps: int, seconds: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x334455:s={size}:d={seconds}:r={fps}",
            "-t",
            f"{seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _store(tmp_path: Path, *, library: FootageLibrary, edit_worker=None):
    engine = create_engine(f"sqlite:///{tmp_path / 'p6.db'}")
    Base.metadata.create_all(engine)
    session = Session(engine)
    store = DatabaseStore(
        session,
        edit_worker=edit_worker or FfmpegEditWorker(),
        footage_library=library,
    )
    store.storage.root = tmp_path / "storage"
    project = store.create_project(ProjectCreate(title="Documentary montage"))
    run = store.create_run(
        project_id=project.project_id,
        payload=RunCreate(raw_script="秋天城市的夜", target_platform="douyin"),
        pipeline=PipelineLoader().get_pipeline("documentary_montage"),
    )
    return session, store, run


def test_documentary_pipeline_promises_only_what_it_can_deliver() -> None:
    pipeline = PipelineLoader().get_pipeline("documentary_montage")
    stages = {stage.stage_key: stage for stage in pipeline.stages}

    assert [stage.stage_key for stage in pipeline.ordered_stages()] == [
        "intake",
        "footage_search",
        "analysis",
        "edit",
        "export_clips",
        "final_review",
        "publish",
    ]
    # The two gates are the two decisions a machine cannot make: which shots and
    # whether they may be used.
    assert stages["footage_search"].requires_human_review is True
    assert stages["final_review"].requires_human_review is True
    assert stages["footage_search"].required_capabilities == ["asset_search"]

    # No narration. The montage has no TTS stage, so declaring ``tts`` here would
    # be a promise the pipeline cannot keep — the exact failure P3 exists to stop.
    declared = {
        capability
        for stage in pipeline.stages
        for capability in stage.required_capabilities + stage.optional_capabilities
    }
    assert "tts" not in declared
    assert "avatar_video" not in declared


def test_preflight_sees_local_search_and_editing_as_available() -> None:
    registry = ToolRegistry(catalog_paths=[PROJECT_ROOT / "tool_catalog" / "default.json"], env={})
    report = build_preflight_report(
        pipeline=PipelineLoader().get_pipeline("documentary_montage"),
        tools=registry.list_tools(),
    )
    stages = {stage["stage_key"]: stage for stage in report["stages"]}
    search_cap = next(
        cap
        for cap in stages["footage_search"]["required_capabilities"]
        if cap["capability"] == "asset_search"
    )
    editing_cap = next(
        cap
        for cap in stages["export_clips"]["required_capabilities"]
        if cap["capability"] == "video_editing"
    )

    assert search_cap["status"] == "available"
    assert search_cap["recommended_tool_key"] == "local_footage_library"
    assert editing_cap["status"] == "available"


def test_footage_search_registers_assets_and_records_licences(tmp_path: Path) -> None:
    session, store, run = _store(tmp_path, library=_library(tmp_path, _two_entries()))

    invocation, assets, artifact, report = store.search_run_footage(
        run.run_id,
        FootageSearchRequest(query="calm", limit=2, target_duration_seconds=4),
    )

    assert invocation.tool_key == "local_footage_library"
    assert artifact.artifact_type == "footage_search_report"
    assert report["search_status"] == "ok"
    assert len(assets) == 2
    assert {asset.asset_type for asset in assets} == {"footage_clip"}
    assert {asset.asset_metadata["license"] for asset in assets} == {
        "CC-BY-4.0",
        "generated-sample",
    }
    # Media analysis probes on ``media_type``; a footage clip without it is
    # silently skipped there, so its presence is worth pinning.
    assert {asset.asset_metadata["media_type"] for asset in assets} == {"video"}
    # A CC-BY shot must be credited, and the report says which ones.
    assert report["attribution_required_for"] == ["clip_a"]
    assert report["licences"] == ["CC-BY-4.0", "generated-sample"]
    # The next stage can consume the report without re-listing asset ids.
    assert {entry["asset_type"] for entry in report["source_assets"]} == {"footage_clip"}
    # "Nothing matched" and "your filter excluded everything" are different
    # answers, and the report has to be able to tell them apart.
    assert report["filtered_out"] == []
    assert report["unmatched_entries"] == 0
    session.close()


def test_search_twice_reuses_the_imported_assets(tmp_path: Path) -> None:
    session, store, run = _store(tmp_path, library=_library(tmp_path, _two_entries()))

    _, first_assets, _, _ = store.search_run_footage(run.run_id, FootageSearchRequest(query="calm"))
    _, second_assets, _, second_report = store.search_run_footage(
        run.run_id, FootageSearchRequest(query="calm")
    )

    assert [asset.asset_id for asset in first_assets] == [
        asset.asset_id for asset in second_assets
    ]
    assert all(item["reused"] is True for item in second_report["items"])
    footage_assets = [
        asset for asset in store.list_assets(run.run_id) if asset.asset_type == "footage_clip"
    ]
    assert len(footage_assets) == 2
    session.close()


def test_search_reports_an_empty_library_instead_of_failing(tmp_path: Path) -> None:
    entries = _two_entries()
    library = _library(tmp_path, entries, real_clips=False)
    for entry in entries:  # remove the placeholder bytes: the clips do not exist
        (tmp_path / "footage_library" / entry["file"]).unlink()
    session, store, run = _store(tmp_path, library=library)

    _, assets, artifact, report = store.search_run_footage(
        run.run_id, FootageSearchRequest(query="calm")
    )

    assert assets == []
    assert report["search_status"] == "empty"
    assert len(report["skipped"]) == 2
    assert artifact.payload["skipped"]
    session.close()


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required for the montage",
)
def test_montage_cuts_a_finished_piece_from_approved_footage(tmp_path: Path) -> None:
    session, store, run = _store(
        tmp_path, library=_library(tmp_path, _two_entries(), real_clips=True)
    )
    _, assets, _, _ = store.search_run_footage(run.run_id, FootageSearchRequest(query="calm"))

    invocation, outputs, artifact = store.run_edit_tool(
        run.run_id,
        EditToolRequest(
            operation=EditOperation.MONTAGE,
            segments=[
                EditSegmentRequest(
                    source_asset_id=asset.asset_id, start_seconds=0.2, duration_seconds=1.5
                )
                for asset in assets
            ],
            width=320,
            height=180,
            fps=25,
        ),
    )
    events = store.list_events(run.run_id, event_type="run.edit_operation_completed")
    session.close()

    assert invocation.tool_key == "ffmpeg_edit_tools"
    assert [asset.asset_type for asset in outputs] == ["rendered_video"]
    rendered = outputs[0]
    assert rendered.duration_ms is not None
    # Two 1.5s windows; frame rounding is allowed, half a second is not.
    assert 2600 <= rendered.duration_ms <= 3400
    assert rendered.width == 320 and rendered.height == 180
    assert artifact.payload["operation"] == "montage"
    assert len(events) == 1


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required for the montage",
)
def test_montage_requires_windows(tmp_path: Path) -> None:
    session, store, run = _store(tmp_path, library=_library(tmp_path, _two_entries(), real_clips=True))

    with pytest.raises(ValueError, match="segments are required"):
        store.run_edit_tool(
            run.run_id,
            EditToolRequest(operation=EditOperation.MONTAGE),
        )
    session.close()


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required for the montage",
)
def test_montage_refuses_an_asset_from_another_run(tmp_path: Path) -> None:
    session, store, run = _store(tmp_path, library=_library(tmp_path, _two_entries(), real_clips=True))
    _, assets, _, _ = store.search_run_footage(run.run_id, FootageSearchRequest(query="calm"))
    other_project = store.create_project(ProjectCreate(title="Other"))
    other_run = store.create_run(
        project_id=other_project.project_id,
        payload=RunCreate(raw_script="另一种片子"),
        pipeline=PipelineLoader().get_pipeline("documentary_montage"),
    )

    with pytest.raises(ValueError, match="does not belong to this run"):
        store.run_edit_tool(
            other_run.run_id,
            EditToolRequest(
                operation=EditOperation.MONTAGE,
                segments=[
                    EditSegmentRequest(source_asset_id=assets[0].asset_id, duration_seconds=1.0)
                ],
            ),
        )
    session.close()


def test_a_montage_cannot_ask_for_an_unbounded_number_of_windows() -> None:
    """N windows means N ffmpeg inputs and one filtergraph.

    An unbounded list turns a typo into a hung worker, and a 65-cut montage is
    not a rehearsal of a montage — it is a request that got away.
    """

    with pytest.raises(ValidationError):
        EditToolRequest(
            operation=EditOperation.MONTAGE,
            segments=[EditSegmentRequest(source_asset_id=f"asset_{i}") for i in range(65)],
        )


def test_a_search_must_state_what_it_is_looking_for() -> None:
    """The catalogue said ``query`` was required; the model accepted it empty.

    An empty search listed the whole library, which is the one answer that
    cannot be checked against a request. Tags-only searches stay legal.
    """

    with pytest.raises(ValidationError):
        FootageSearchRequest(query="   ")
    with pytest.raises(ValidationError):
        FootageSearchRequest(tags=["  "])

    assert FootageSearchRequest(tags=["calm"]).query == ""


def test_a_different_library_does_not_reuse_the_old_librarys_clip(tmp_path: Path) -> None:
    """Reuse is per (library, footage id), not per id.

    Two libraries may both call a shot ``clip_a``; reusing the first one's bytes
    because the ids collide is how the wrong footage, under the wrong licence,
    ends up in a cut.
    """

    session, store, run = _store(tmp_path, library=_library(tmp_path, _two_entries()))
    _, first_assets, _, _ = store.search_run_footage(
        run.run_id, FootageSearchRequest(query="calm")
    )
    store.footage_library = _library(
        tmp_path / "second", _two_entries(), library_key="second_library"
    )
    _, second_assets, _, second_report = store.search_run_footage(
        run.run_id, FootageSearchRequest(query="calm")
    )

    first_ids = {asset.asset_id for asset in first_assets}
    assert {asset.asset_id for asset in second_assets}.isdisjoint(first_ids)
    assert all(item["reused"] is False for item in second_report["items"])
    footage_assets = [
        asset for asset in store.list_assets(run.run_id) if asset.asset_type == "footage_clip"
    ]
    assert len(footage_assets) == 4
    session.close()


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required for the montage",
)
def test_a_window_longer_than_its_clip_is_clamped_and_reported(tmp_path: Path) -> None:
    """Asking for 5s of a 3s shot used to yield 1s of silence about it."""

    session, store, run = _store(
        tmp_path, library=_library(tmp_path, _two_entries(), real_clips=True)
    )
    _, assets, _, _ = store.search_run_footage(run.run_id, FootageSearchRequest(query="calm"))
    clip = next(asset for asset in assets if asset.asset_metadata["footage_id"] == "clip_a")

    _, outputs, report = store.run_edit_tool(
        run.run_id,
        EditToolRequest(
            operation=EditOperation.MONTAGE,
            segments=[
                EditSegmentRequest(
                    source_asset_id=clip.asset_id, start_seconds=2.0, duration_seconds=5.0
                )
            ],
            width=320,
            height=180,
            fps=25,
        ),
    )
    rendered = outputs[0]
    adjustments = rendered.asset_metadata["montage_window_adjustments"]
    session.close()

    # clip_a is 3s; from 2s in there is 1s left, and that is what was delivered.
    assert adjustments[0]["requested_duration_seconds"] == 5.0
    assert adjustments[0]["delivered_duration_seconds"] == 1.0
    assert rendered.duration_ms is not None and 850 <= rendered.duration_ms <= 1250
    assert any("clamped" in warning for warning in report.payload["warnings"])
    # The cut carries no sound, and says so, because the source may well have it.
    assert rendered.asset_metadata["montage_audio"] == "dropped"


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required for the montage",
)
def test_a_window_starting_past_the_end_of_a_clip_is_refused(tmp_path: Path) -> None:
    session, store, run = _store(
        tmp_path, library=_library(tmp_path, _two_entries(), real_clips=True)
    )
    _, assets, _, _ = store.search_run_footage(run.run_id, FootageSearchRequest(query="calm"))

    with pytest.raises(ValueError, match="is only"):
        store.run_edit_tool(
            run.run_id,
            EditToolRequest(
                operation=EditOperation.MONTAGE,
                segments=[
                    EditSegmentRequest(
                        source_asset_id=assets[0].asset_id,
                        start_seconds=9.0,
                        duration_seconds=1.0,
                    )
                ],
            ),
        )
    session.close()


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg and ffprobe are required for the montage",
)
def test_montage_normalises_mismatched_geometry_and_frame_rate(tmp_path: Path) -> None:
    """The whole point of the filter graph, and the thing demuxer concat gets wrong.

    A portrait 30fps shot and a wide 24fps shot must both arrive on one canvas at
    one frame rate. Concatenating by demuxer would silently keep the first clip's
    geometry instead.
    """

    root = tmp_path / "mixed_library"
    (root / "clips").mkdir(parents=True)
    _write_colour_clip(root / "clips" / "portrait.mp4", size="200x300", fps=30, seconds=2.0)
    _write_colour_clip(root / "clips" / "wide.mp4", size="640x360", fps=24, seconds=2.0)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "library_key": "mixed_library",
                "display_name": "Mixed Library",
                "entries": [
                    {
                        "footage_id": "portrait",
                        "title": "Portrait plate",
                        "tags": ["calm"],
                        "duration_seconds": 2.0,
                        "aspect_ratio": "9:16",
                        "license": "generated-sample",
                        "attribution": "Made locally",
                        "file": "clips/portrait.mp4",
                    },
                    {
                        "footage_id": "wide",
                        "title": "Wide plate",
                        "tags": ["calm"],
                        "duration_seconds": 2.0,
                        "aspect_ratio": "16:9",
                        "license": "generated-sample",
                        "attribution": "Made locally",
                        "file": "clips/wide.mp4",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    session, store, run = _store(tmp_path, library=FootageLibrary.load(root))
    _, assets, _, _ = store.search_run_footage(run.run_id, FootageSearchRequest(query="calm"))

    _, outputs, _ = store.run_edit_tool(
        run.run_id,
        EditToolRequest(
            operation=EditOperation.MONTAGE,
            segments=[
                EditSegmentRequest(source_asset_id=asset.asset_id, duration_seconds=1.0)
                for asset in assets
            ],
            width=320,
            height=180,
            fps=30,
        ),
    )
    rendered = outputs[0]
    session.close()

    assert (rendered.width, rendered.height) == (320, 180)
    # Two one-second windows: the canvas is one size, the length is still theirs.
    assert rendered.duration_ms is not None and 1700 <= rendered.duration_ms <= 2400
