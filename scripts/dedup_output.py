import json
from pathlib import Path
import sys

from bwp_extractor.dedup import dedup_outputs


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]) if args else Path("output")
    try:
        result = dedup_outputs(root)
    except (OSError, ValueError) as error:
        print(f"dedup: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
