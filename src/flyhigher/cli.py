import argparse
import math
import sys
from pathlib import Path

from . import __version__
from .batch import DEFAULT_CM, FACES_CM, default_output, find_files, run


def positive(text):
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be more than 0")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="flyhigher",
        description="Lower the resolution of drone maps and photos before sharing them. "
        "Originals are never changed.",
    )
    parser.add_argument("source", type=Path, help="a GeoTIFF, a JPEG, or a folder of them")
    parser.add_argument("-o", "--output", type=Path, help="new folder for the results")
    parser.add_argument("-r", "--resolution", type=positive, default=DEFAULT_CM, metavar="CM",
                        help="ground covered by one pixel, in cm (default: %(default)g)")
    parser.add_argument("--height", type=positive, metavar="M",
                        help="lowest height above the ground in metres, for all photos "
                        "(default: the height each photo recorded)")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    if not args.source.exists():
        parser.error(f"{args.source} doesn't exist")
    if not find_files(args.source):
        parser.error(f"no maps or photos found in {args.source}")
    if args.resolution < FACES_CM:
        print(f"Warning: below about {FACES_CM:g} cm per pixel, faces can become recognizable.",
              file=sys.stderr)

    output = args.output or default_output(args.source.resolve(), args.resolution)
    done, problems = 0, []
    try:
        for result in run(args.source, output, args.resolution, args.height):
            if result.problem:
                problems.append(result)
                print(f"NOT PROCESSED  {result.source}: {result.problem}", file=sys.stderr)
            else:
                done += 1
                print(f"{result.source.name}: {result.before_cm:.1f} -> {result.after_cm:.1f} cm per pixel")
    except ValueError as exc:
        parser.error(str(exc))
    print(f"\n{done} saved in {output}" if done else "\nNothing was saved.")
    if problems:
        print(f"{len(problems)} not processed. Don't share those originals without checking them.",
              file=sys.stderr)
    return 1 if problems else 0
