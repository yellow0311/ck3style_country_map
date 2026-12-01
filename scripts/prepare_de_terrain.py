"""Build terrain for Germany from Mapzen and Natural Earth."""
import argparse
import json
from pathlib import Path

from prepare_terrain import areas, load_height, save_grid, water_vectors


def project(lon, lat):
    return (lon - 5.5) * 68, (55.3 - lat) * 108


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--output", type=Path, default=Path("shanhe-atlas-github/dist/data/de/terrain"))
    args = parser.parse_args()
    bounds = (5, 47, 16, 56)
    samples = 120
    args.cache.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    heights = load_height(bounds, samples, 7, args.cache)
    save_grid(args.output / "overview.hgt.gz", heights, bounds[0], bounds[3], samples,
              areas("land", args.cache, bounds), areas("lakes", args.cache, bounds))
    vectors = water_vectors(args.cache, bounds, project)
    (args.output / "water.json").write_text(json.dumps(vectors, separators=(",", ":")), encoding="utf-8")
    print(f"Saved Germany terrain & water to {args.output}", flush=True)


if __name__ == "__main__":
    main()
