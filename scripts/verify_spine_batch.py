import argparse
from pathlib import Path
import sys

from bwp_extractor.spine_verify import SpineVerifier


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify extracted Spine animation resources")
    parser.add_argument("batch", type=Path)
    parser.add_argument("--npk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--spine-viewer", type=Path)
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = SpineVerifier(
            args.batch, args.npk, args.output, args.spine_viewer, args.reuse,
        ).run()
    except (OSError, ValueError) as error:
        print(f"spine-verify: {error}", file=sys.stderr)
        return 1
    return 1 if result["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
