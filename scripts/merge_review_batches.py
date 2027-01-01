import argparse
from datetime import datetime
from pathlib import Path

from bwp_extractor.review_merge import merge_numeric_batches


def main():
    parser = argparse.ArgumentParser(description="Merge numeric Spine review batches")
    parser.add_argument("--output-root", type=Path, default=Path("output"))
    parser.add_argument("--backup-root", type=Path)
    args = parser.parse_args()
    backup = args.backup_root or args.output_root / "review-progress-backups" / (
        "unified-numeric-" + datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    )
    for name, count in merge_numeric_batches(args.output_root, backup).items():
        print(f"{name}: {count} atlas")


if __name__ == "__main__":
    main()
