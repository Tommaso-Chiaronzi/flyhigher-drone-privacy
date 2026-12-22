"""Process a file or folder: find the images, shrink each one, report what happened.

Originals are only ever read. Results go to a separate, new folder.
"""

from dataclasses import dataclass
from pathlib import Path

from .errors import CannotProcess
from .maps import reduce_map
from .photos import reduce_photo

# From https://github.com/responsible-usage-guides/drone
DEFAULT_CM = 4.0  # a good default for mapping
FACES_CM = 3.0  # below this, faces can start to become recognizable
PHOTOS = {".jpg", ".jpeg"}
MAPS = {".tif", ".tiff"}
# Text and flight logs, which can't show anyone. Every other kind of file is named in the
# report, even one we have never heard of, so nobody shares it by mistake.
NO_PICTURES = {
    ".txt", ".md", ".log", ".csv", ".json", ".geojson", ".xml", ".kml", ".gpx", ".prj",
    ".tfw", ".tifw", ".jgw", ".srt", ".mrk", ".nav", ".obs", ".rtk",
}
SYSTEM_FILES = {"thumbs.db", "desktop.ini", ".ds_store"}


@dataclass
class Result:
    """What happened to one file. Either `output` or `problem` is set."""

    source: Path
    output: Path | None = None
    before_cm: float | None = None
    after_cm: float | None = None
    problem: str | None = None


def find_files(source):
    """Every file in `source` that could hold a picture, including those we will have to refuse."""
    if source.is_file():
        return [source]
    return sorted(
        path for path in source.rglob("*")
        if path.is_file()
        and path.suffix.lower() not in NO_PICTURES
        and path.name.lower() not in SYSTEM_FILES
    )


def default_output(source, target_cm):
    """A new folder next to the original, never one that already exists."""
    base = source.parent / f"{source.stem if source.is_file() else source.name}_{target_cm:g}cm"
    folder, n = base, 2
    while folder.exists():
        folder, n = base.with_name(f"{base.name}-{n}"), n + 1
    return folder


def run(source, output, target_cm=DEFAULT_CM, height_m=None, missing_height_m=None):
    """Yield a Result per file. `output` must be a new or empty folder.

    `height_m` applies to all photos, `missing_height_m` to those that recorded none.
    """
    source, output = Path(source).resolve(), Path(output).resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f"{output} already contains files. Choose a new folder.")
    if source.is_dir() and output.is_relative_to(source):
        raise ValueError("The output folder can't be inside the folder being processed.")
    root = source if source.is_dir() else source.parent
    for path in find_files(source):
        yield process_file(
            path, output / path.relative_to(root), target_cm, height_m, missing_height_m
        )


def process_file(path, target, target_cm, height_m=None, missing_height_m=None):
    """Shrink one image to `target`, or explain in the Result why that wasn't possible."""
    kind = path.suffix.lower()
    if kind not in PHOTOS | MAPS:
        return Result(path, problem=f"{kind or 'these'} files aren't supported")
    # Unfinished files keep a ".partial" name, so a crash can't leave a plausible one.
    partial = target.with_name(target.name + ".partial")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if kind in PHOTOS:
            before, after = reduce_photo(path, partial, target_cm, height_m, missing_height_m)
        else:
            before, after = reduce_map(path, partial, target_cm)
        if after < target_cm * 0.995:
            raise CannotProcess(f"the result was still {after:.1f} cm per pixel")
        partial.replace(target)
    except CannotProcess as exc:
        partial.unlink(missing_ok=True)
        return Result(path, problem=str(exc))
    except Exception as exc:  # one damaged file shouldn't stop the other 500
        partial.unlink(missing_ok=True)
        return Result(path, problem=f"it couldn't be read or written ({exc})")
    return Result(path, target, before, after)
