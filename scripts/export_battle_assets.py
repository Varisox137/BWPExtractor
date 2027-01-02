import argparse
import json
from pathlib import Path
import subprocess

from imageio_ffmpeg import get_ffmpeg_exe

from bwp_extractor.battle_assets import (
    SAMPLES,
    build_battle_index,
    export_sample,
    write_contact_sheet,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Export confirmed battle asset samples")
    parser.add_argument("--gui-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fps", type=int, default=24)
    args = parser.parse_args(argv)

    ffmpeg = get_ffmpeg_exe()

    def run_ffmpeg(command: list[str]) -> None:
        subprocess.run([ffmpeg, *command[1:]], check=True)

    results = []
    for sample in SAMPLES:
        try:
            result = export_sample(
                sample, args.gui_root, args.output, run_ffmpeg, fps=args.fps
            )
        except Exception as exc:
            result = {
                "status": "failed",
                "category": sample.category,
                "name": sample.name,
                "frame_count": 0,
                "fps": args.fps,
                "loop": sample.loop,
                "error": f"{type(exc).__name__}: {exc}",
            }
        results.append(result)

    exported = sum(result["status"] == "exported" for result in results)
    failed = len(results) - exported
    reports_dir = args.output / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "exported": exported,
        "failed": failed,
        "results": results,
    }
    (reports_dir / "export.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not failed:
        write_contact_sheet(results, reports_dir / "contact-sheet.png")
    index = build_battle_index(
        args.gui_root,
        {result["name"] for result in results if result["status"] == "exported"},
    )
    (args.output / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
