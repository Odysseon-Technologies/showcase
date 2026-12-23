"""CLI script to generate synthetic data for ATLAS."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.synth import generate, write_to_files


def main() -> None:
    """Main entry point for synthetic data generation."""
    parser = argparse.ArgumentParser(
        description="Generate deterministic synthetic supply-chain data"
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducibility (default: 42)",
    )
    parser.add_argument(
        "--out",
        type=str,
        default=str(Path(__file__).resolve().parents[3] / "fixtures" / "synthetic"),
        help="Output directory for generated files (default: <repo>/fixtures/synthetic)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=450,
        help="Number of days to generate (default: 450)",
    )
    parser.add_argument(
        "--skus",
        type=int,
        default=60,
        help="Number of SKUs per tenant (default: 60)",
    )

    args = parser.parse_args()

    # Generate data
    data = generate(seed=args.seed, days=args.days, skus=args.skus)

    # Write to files
    manifest = write_to_files(
        data=data,
        output_dir=args.out,
        seed=args.seed,
        days=args.days,
        skus=args.skus,
    )

    # Print summary
    print(f"Generated synthetic data with seed={args.seed}, days={args.days}, skus={args.skus}")
    print(f"Output written to: {args.out}")
    print(f"Files: {sum(len(f) for f in manifest['files'].values())}, hashes in manifest.json")


if __name__ == "__main__":
    main()
