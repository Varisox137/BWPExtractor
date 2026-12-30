import argparse
import json
from pathlib import Path

from bwp_extractor.bwpro_export import export_all


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Export saved and exact Spine animations for BWPro")
    parser.add_argument("--output-root", type=Path, default=Path("output"))
    parser.add_argument("--output", type=Path, default=Path("output/bwpro-animations")
    )
    parser.add_argument("--atlas", action="append", default=[])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-unpremultiply", action="store_true")
    parser.add_argument("--viewer", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    if args.limit < 0:
        parser.error("--limit must be non-negative")
    summary = export_all(
        args.output_root,
        args.output,
        atlases=tuple(args.atlas),
        limit=args.limit,
        force=args.force,
        unpremultiply=not args.no_unpremultiply,
        viewer=args.viewer,
        workers=args.workers,
    )
    print(json.dumps({key: value for key, value in summary.items() if key != "results"}, ensure_ascii=False))
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
