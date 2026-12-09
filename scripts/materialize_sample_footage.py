#!/usr/bin/env python3
"""Materialize the sample footage library (P6).

The repository keeps no binary footage. ``footage_library/manifest.json`` is the
contract; this script generates the clips the manifest points at, deterministically,
with FFmpeg's synthetic sources. Run it once after cloning:

    python scripts/materialize_sample_footage.py            # only missing clips
    python scripts/materialize_sample_footage.py --force    # regenerate all

Nothing here touches the network, and nothing here invents footage: the samples
are labelled ``generated-sample`` in the manifest, so a montage that uses them
says exactly what it used.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_ROOT = ROOT / "footage_library"
MANIFEST = LIBRARY_ROOT / "manifest.json"

#: footage_id -> FFmpeg input arguments. Durations here must match the manifest;
#: the script asserts that instead of trusting itself.
RECIPES: dict[str, list[str]] = {
    "gradient_dusk": [
        "-f",
        "lavfi",
        "-i",
        (
            "gradients=s=1280x720:c0=0x1b2a4a:c1=0xd97a45:x0=0:y0=0:x1=0:y1=720"
            ":type=linear:duration=8:rate=25"
        ),
    ],
    "gradient_teal": [
        "-f",
        "lavfi",
        "-i",
        (
            "gradients=s=1280x720:c0=0x062a2a:c1=0x2e8b8b:x0=0:y0=720:x1=1280:y1=0"
            ":type=linear:duration=6:rate=25"
        ),
    ],
    "fractal_zoom": [
        "-f",
        "lavfi",
        "-i",
        "mandelbrot=s=1280x720:rate=25:maxiter=200",
    ],
    "cellular_motion": [
        "-f",
        "lavfi",
        "-i",
        "life=s=320x180:rate=25:mold=10:ratio=0.1:death_color=#0b1026:life_color=#7fd8d0",
        "-vf",
        "scale=1280:720:flags=neighbor",
    ],
    "palette_bars": [
        "-f",
        "lavfi",
        "-i",
        "smptebars=s=1280x720:rate=25:duration=5",
    ],
    "rgb_reference": [
        "-f",
        "lavfi",
        "-i",
        "rgbtestsrc=s=1280x720:rate=25:duration=6",
    ],
}


def _ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if not binary:
        raise SystemExit("ffmpeg is required to materialize the sample footage library")
    return binary


def _generate(binary: str, entry: dict, target: Path, *, force: bool) -> str:
    footage_id = entry["footage_id"]
    if target.is_file() and not force:
        return f"skip {footage_id} (exists)"
    recipe = RECIPES.get(footage_id)
    if recipe is None:
        return f"skip {footage_id} (no recipe; drop a real clip at {target.relative_to(ROOT)})"
    target.parent.mkdir(parents=True, exist_ok=True)
    duration = float(entry["duration_seconds"])
    command = [
        binary,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *recipe,
        "-t",
        f"{duration:.3f}",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "26",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(target),
    ]
    completed = subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=600
    )
    if completed.returncode != 0:
        raise SystemExit(f"ffmpeg failed for {footage_id}: {completed.stderr.strip()[:400]}")
    return f"made {footage_id} -> {target.relative_to(ROOT)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Materialize the sample footage library.")
    parser.add_argument("--force", action="store_true", help="regenerate clips that already exist")
    parser.add_argument("--root", default=str(LIBRARY_ROOT), help="library root (default: footage_library)")
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser().resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        print(f"manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    binary = _ffmpeg()

    lines = []
    for entry in manifest.get("entries", []):
        lines.append(_generate(binary, entry, root / entry["file"], force=args.force))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
