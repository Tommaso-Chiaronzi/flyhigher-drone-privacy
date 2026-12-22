"""Shrink raw drone photos (JPEG).

A photo doesn't record how much ground a pixel covers, so we work it out from the
flight height and the camera's lens. Where the photo leaves room for doubt, we
assume the sharper case: the copy may then be slightly coarser than requested,
which is the safe mistake to make.
"""

import math
import re

from PIL import Image
from PIL.ExifTags import GPS, IFD, Base

from .errors import CannotProcess, NeedsHeight

# Allow large mapping cameras, but still refuse absurdly large images.
Image.MAX_IMAGE_PIXELS = 500_000_000

# "35 mm equivalent" focal lengths refer to a 36 x 24 mm film frame.
FILM_DIAGONAL_MM = math.hypot(36, 24)
SENSOR_SHAPES = (4 / 3, 3 / 2)  # width / height of the sensors drones use
MM_PER_RESOLUTION_UNIT = {2: 25.4, 3: 10, 4: 1}  # EXIF codes for inch, cm, mm

# Only the details listed here are copied. Everything else is left behind: serial
# numbers, owner names, comments, maker notes and embedded full-size previews.
CAMERA_TAGS = (Base.Make, Base.Model, Base.Orientation, Base.DateTime)
EXPOSURE_TAGS = (
    Base.ExposureTime, Base.FNumber, Base.ISOSpeedRatings, Base.DateTimeOriginal,
    Base.DateTimeDigitized, Base.SubsecTimeOriginal, Base.OffsetTimeOriginal,
    Base.FocalLength, Base.FocalLengthIn35mmFilm, Base.DigitalZoomRatio,
    Base.FocalPlaneResolutionUnit, Base.ColorSpace,
)
GPS_TAGS = (
    GPS.GPSVersionID, GPS.GPSLatitudeRef, GPS.GPSLatitude, GPS.GPSLongitudeRef,
    GPS.GPSLongitude, GPS.GPSAltitudeRef, GPS.GPSAltitude, GPS.GPSMapDatum,
    GPS.GPSDOP, GPS.GPSHPositioningError, GPS.GPSTimeStamp, GPS.GPSDateStamp,
)
# Higher than any drone photo. A damaged height would make a sharp photo look coarse enough.
MAX_RECORDED_M = 10_000
SCALE_STEP = 1 / 1.1  # each step is 10% coarser than the one before

# Height and camera angle, which drones store separately and mapping software uses.
FLIGHT_FIELDS = (
    "AbsoluteAltitude", "RelativeAltitude",
    "GimbalRollDegree", "GimbalYawDegree", "GimbalPitchDegree",
    "FlightRollDegree", "FlightYawDegree", "FlightPitchDegree",
    "RtkFlag", "RtkStdLon", "RtkStdLat", "RtkStdHgt",
)


def reduce_photo(source, destination, target_cm, height_m=None, missing_height_m=None):
    """Write a coarser copy. Returns its ground size per pixel (before, after) in cm.

    See pixel_size_cm for the two heights.
    """
    with Image.open(source) as photo:
        before_cm = pixel_size_cm(photo, height_m, missing_height_m)

        new_size = photo.size
        if before_cm < target_cm:
            scale = shared_scale(before_cm / target_cm)
            new_size = tuple(math.floor(side * scale) for side in photo.size)
            if min(new_size) < 1:
                raise CannotProcess("it is smaller than a single pixel at this resolution")
        copy = photo.resize(new_size, Image.Resampling.BOX)  # BOX averages the old pixels

        copy.info = {}  # otherwise Pillow would save the original's comments
        copy.save(
            destination,
            "JPEG",
            quality=92,
            exif=essential_exif(photo.getexif(), photo.size, new_size),
            xmp=write_flight_fields(read_flight_fields(photo)),
            icc_profile=photo.info.get("icc_profile"),
        )
        after_cm = before_cm * min(photo.width / copy.width, photo.height / copy.height)
    return before_cm, after_cm


def shared_scale(scale):
    """Round a scale down to a fixed step, so photos from similar heights get the same size.

    Map-making software treats every image size as a different camera. If each photo had
    its own size, the software would have to work out the lens again for each one.
    """
    steps = math.ceil(round(math.log(scale) / math.log(SCALE_STEP), 9))
    return SCALE_STEP**steps


def pixel_size_cm(photo, height_m=None, missing_height_m=None):
    """Ground covered by one pixel directly below the drone.

    By similar triangles:  ground size / height = size on sensor / focal length

    `height_m` replaces the height recorded in the photo. `missing_height_m` is used
    only if the photo has none.
    """
    lens = photo.getexif().get_ifd(IFD.Exif)
    pixel_per_focal = pixel_to_focal_ratio(photo.size, lens)
    recorded_m = positive_number(read_flight_fields(photo).get("RelativeAltitude"))
    if recorded_m and recorded_m > MAX_RECORDED_M:
        recorded_m = None
    height_m = height_m or recorded_m or missing_height_m
    if not height_m:
        raise NeedsHeight("the photo doesn't say how high the drone was; enter the flight height")

    # Cameras disagree on whether the focal length already includes digital zoom.
    # Assuming it doesn't is the sharper case.
    zoom = max(positive_number(lens.get(Base.DigitalZoomRatio)) or 1, 1)
    return height_m * 100 * pixel_per_focal / zoom


def pixel_to_focal_ratio(photo_size, lens):
    """Width of a pixel on the sensor, divided by the focal length."""
    film_focal_mm = positive_number(lens.get(Base.FocalLengthIn35mmFilm))
    if film_focal_mm:
        return FILM_DIAGONAL_MM / sensor_diagonal_px(photo_size, lens) / film_focal_mm

    # Some cameras, such as Canon's, give the sensor's pixel density instead.
    focal_mm = positive_number(lens.get(Base.FocalLength))
    density = positive_number(lens.get(Base.FocalPlaneXResolution))
    unit_mm = MM_PER_RESOLUTION_UNIT.get(lens.get(Base.FocalPlaneResolutionUnit, 2))
    if focal_mm and density and unit_mm:
        return unit_mm / density / focal_mm

    raise CannotProcess("the photo doesn't describe the camera's lens, so its resolution is unknown")


def sensor_diagonal_px(photo_size, lens):
    """Diagonal of the whole sensor in pixels, including parts cropped from the photo.

    A 16:9 photo is usually a 4:3 sensor with the top and bottom cut off. The lens
    figures describe the whole sensor, so ignoring the crop would make us believe
    the photo is less detailed than it is.
    """
    # An edited photo can still list its original size.
    original_size = (
        positive_number(lens.get(Base.ExifImageWidth)) or 0,
        positive_number(lens.get(Base.ExifImageHeight)) or 0,
    )
    long_side = max(*photo_size, *original_size)
    short_side = max(min(photo_size), min(original_size))

    diagonals = []
    for shape in SENSOR_SHAPES:
        width = max(long_side, short_side * shape)  # smallest such sensor the photo fits on
        diagonals.append(math.hypot(width, width / shape))
    return max(diagonals)


def essential_exif(exif, old_size, new_size):
    """The original's EXIF data, reduced to the allowed tags and updated for the new size."""
    result = Image.Exif()
    for tag in CAMERA_TAGS:
        if tag in exif:
            result[tag] = exif[tag]

    lens = exif.get_ifd(IFD.Exif)
    kept = {tag: lens[tag] for tag in EXPOSURE_TAGS if tag in lens}
    kept[Base.ExifImageWidth], kept[Base.ExifImageHeight] = new_size
    # Larger pixels mean fewer of them per millimetre of sensor.
    for axis, tag in enumerate((Base.FocalPlaneXResolution, Base.FocalPlaneYResolution)):
        if density := positive_number(lens.get(tag)):
            kept[tag] = density * new_size[axis] / old_size[axis]
    result[IFD.Exif] = kept

    location = exif.get_ifd(IFD.GPSInfo)
    if location:
        result[IFD.GPSInfo] = {tag: location[tag] for tag in GPS_TAGS if tag in location}
    return result.tobytes()


def read_flight_fields(photo):
    """Find height and camera angle in the photo's XMP, a block of XML text.

    Makers write them as name="value" or <name>value</name>, under various prefixes.
    """
    xmp = photo.info.get("xmp")
    text = xmp.decode("utf-8", "replace") if isinstance(xmp, bytes) else (xmp or "")
    fields = {}
    for name in FLIGHT_FIELDS:
        match = re.search(rf"\b[\w-]+:{name}\s*(?:=\s*[\"']|>)\s*([+-]?\d+(?:\.\d+)?)", text)
        if match:
            fields[name] = match.group(1)
    return fields


def write_flight_fields(fields):
    """The same fields as fresh XMP, using DJI's names, which other software understands."""
    attributes = " ".join(f'drone-dji:{name}="{value}"' for name, value in fields.items())
    return (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        f'<rdf:Description xmlns:drone-dji="http://www.dji.com/drone-dji/1.0/" {attributes}/>'
        "</rdf:RDF></x:xmpmeta>"
    ).encode()


def positive_number(value):
    """`value` as a number, or None if it is missing, damaged, zero or negative."""
    try:
        number = float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return number if math.isfinite(number) and number > 0 else None
