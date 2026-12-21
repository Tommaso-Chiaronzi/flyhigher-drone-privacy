"""Shrink finished maps (GeoTIFF), which know where on Earth each pixel is."""

import math

import rasterio
from rasterio.enums import ColorInterp, MaskFlags, Resampling
from rasterio.shutil import copy as copy_raster
from rasterio.transform import Affine
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform as convert_coordinates

from .errors import CannotProcess

# Shape of the Earth (WGS 84)
EARTH_RADIUS_M = 6378137.0
EARTH_ECCENTRICITY_SQUARED = 6.69437999014e-3


def reduce_map(source, destination, target_cm):
    """Write a coarser copy. Returns its ground size per pixel (before, after) in cm."""
    # Maps can contain smaller previews ("overviews"). Ignore them and use the real pixels.
    with rasterio.open(source, OVERVIEW_LEVEL="NONE") as original:
        width_cm, height_cm = pixel_size_cm(original)

        columns = reduced_count(original.width, width_cm, target_cm)
        rows = reduced_count(original.height, height_cm, target_cm)
        bigger_pixels = Affine.scale(original.width / columns, original.height / rows)

        # Write to a brand-new file rather than copying the original's structure, which
        # would bring along its notes, names and other tags. Then convert that file to a
        # Cloud Optimized GeoTIFF, the format mapping websites expect.
        draft = destination.with_name(destination.name + ".draft")
        try:
            with WarpedVRT(
                original,
                crs=original.crs,
                transform=original.transform @ bigger_pixels,
                width=columns,
                height=rows,
                resampling=Resampling.average,
                add_alpha=has_separate_mask(original),
            ) as smaller:
                write_pixels(smaller, original, draft)
            copy_raster(
                draft, destination, driver="COG", compress="DEFLATE", predictor="YES",
                bigtiff="IF_SAFER", overview_resampling="AVERAGE",
            )
        finally:
            draft.unlink(missing_ok=True)

    with rasterio.open(destination) as result:
        after_cm = min(pixel_size_cm(result))
    return min(width_cm, height_cm), after_cm


def pixel_size_cm(dataset):
    """Real width and height of a pixel on the ground, in centimetres.

    We measure the distance between neighbouring pixels because the size written in the
    file can mislead: a "4 cm" pixel in Web Mercator covers only 2 cm at 60 degrees
    latitude, and some files use degrees. The size can also vary across a map, so we
    measure at nine points and return the smallest.
    """
    if dataset.crs is None or dataset.transform == Affine.identity():
        raise CannotProcess("it has no map coordinates, so its resolution is unknown")
    if ColorInterp.palette in dataset.colorinterp:
        raise CannotProcess("it uses a colour table; convert it to RGB first")

    pixels = []
    for x_share in (0, 0.5, 1):
        for y_share in (0, 0.5, 1):
            column = x_share * (dataset.width - 1)
            row = y_share * (dataset.height - 1)
            pixels += [(column, row), (column + 1, row), (column, row + 1)]

    points = longitudes_latitudes(dataset, pixels)
    here, right, below = points[0::3], points[1::3], points[2::3]
    width_m = min(map(ground_distance_m, here, right))
    height_m = min(map(ground_distance_m, here, below))
    return width_m * 100, height_m * 100


def longitudes_latitudes(dataset, pixels):
    xs, ys = zip(*(dataset.transform @ pixel for pixel in pixels))
    try:
        longitudes, latitudes = convert_coordinates(dataset.crs, "EPSG:4326", xs, ys)[:2]
    except Exception as exc:
        raise CannotProcess("its coordinate system is not tied to a place on Earth") from exc
    if not all(map(math.isfinite, longitudes + latitudes)):
        raise CannotProcess("its coordinates fall outside its coordinate system")
    return list(zip(longitudes, latitudes))


def ground_distance_m(start, end):
    """Distance between two very close (longitude, latitude) points."""
    latitude = math.radians(start[1])
    longitude_change = (end[0] - start[0] + 180) % 360 - 180  # also works across the date line

    # The Earth is slightly flattened, so its curvature differs east-west and north-south.
    flattening = math.sqrt(1 - EARTH_ECCENTRICITY_SQUARED * math.sin(latitude) ** 2)
    east_west_radius = EARTH_RADIUS_M / flattening
    north_south_radius = EARTH_RADIUS_M * (1 - EARTH_ECCENTRICITY_SQUARED) / flattening**3

    east = math.radians(longitude_change) * east_west_radius * math.cos(latitude)
    north = math.radians(end[1] - start[1]) * north_south_radius
    return math.hypot(east, north)


def reduced_count(count, size_cm, target_cm):
    """How many rows or columns remain once each covers at least `target_cm`."""
    # The tolerance stops a map that is already at the target from being resampled again.
    if size_cm >= target_cm * 0.999:
        return count
    reduced = math.floor(count * size_cm / target_cm)
    if reduced < 1:
        raise CannotProcess("it is smaller than a single pixel at this resolution")
    return reduced


def has_separate_mask(dataset):
    """True if transparent areas are stored apart from the colours.

    These need an extra transparency band in the copy, or they would turn black.
    """
    return (
        MaskFlags.per_dataset in dataset.mask_flag_enums[0]
        and ColorInterp.alpha not in dataset.colorinterp
    )


def write_pixels(smaller, original, path):
    """Save the pixels and what is needed to interpret them, and nothing else."""
    with rasterio.open(
        path, "w", driver="GTiff", crs=smaller.crs, transform=smaller.transform,
        width=smaller.width, height=smaller.height, count=smaller.count,
        dtype=smaller.dtypes[0], nodata=smaller.nodata, tiled=True, blockxsize=512,
        blockysize=512, compress="DEFLATE", bigtiff="IF_SAFER",
    ) as result:
        result.colorinterp = smaller.colorinterp
        # Elevation maps may store numbers that need scaling to become metres.
        added_bands = smaller.count - original.count
        result.scales = original.scales + (1.0,) * added_bands
        result.offsets = original.offsets + (0.0,) * added_bands
        # One tile at a time, so huge maps don't have to fit in memory.
        for _, window in result.block_windows():
            result.write(smaller.read(window=window), window=window)
