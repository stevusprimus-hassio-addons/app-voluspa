"""Benchmark one or more local images against optional reference folders."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from .recognition import Engine


def read(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"Cannot decode {path}")
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, nargs="+")
    parser.add_argument("--references", type=Path)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--margin", type=float, default=0.05)
    args = parser.parse_args()
    if args.repeat < 1 or not 0 <= args.threshold <= 1 or not 0 <= args.margin <= 2:
        parser.error("Expected repeat >= 1, threshold in [0,1] and margin in [0,2]")
    engine = Engine()
    if args.references:
        for folder in sorted(args.references.iterdir()):
            if folder.is_dir():
                for path in sorted(folder.iterdir()):
                    if path.suffix.lower() in {".jpg", ".jpeg", ".png"}:
                        try:
                            engine.enroll(folder.name, read(path))
                        except ValueError as exc:
                            parser.error(f"{path}: {exc}")
        if not engine.gallery:
            parser.error("No reference images in person subdirectories")
    for path in args.images:
        image = read(path)
        times = []
        for _ in range(args.repeat):
            start = perf_counter()
            faces = engine.recognize(image, args.threshold, args.margin)
            times.append((perf_counter() - start) * 1000)
        print(json.dumps(dict(image=path.name, faces=faces, runs=args.repeat,
                              p50_ms=round(float(np.percentile(times, 50)), 2),
                              p95_ms=round(float(np.percentile(times, 95)), 2))))


if __name__ == "__main__":
    main()
