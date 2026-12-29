import argparse
import json
from pathlib import Path
import sys

from bwp_extractor.spine_multi_match import SpineMultiBatch


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Match single-page multi-region Spine atlases")
    parser.add_argument("extract_root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--atlas", action="append", default=[])
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--max-regions", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        summary = SpineMultiBatch(args.extract_root, args.output).run(
            atlases=args.atlas,
            limit=args.limit,
            max_regions=args.max_regions,
        )
    except (OSError, ValueError) as error:
        print(f"spine-multi-match: {error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if summary["counts"]["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
