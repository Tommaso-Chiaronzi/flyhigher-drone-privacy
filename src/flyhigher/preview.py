"""Look at images without changing them, so the window can show what will happen."""

import base64
import io
import math

import numpy as np
import rasterio
from PIL import Image, ImageFilter, ImageOps
from rasterio.windows import Window

from . import maps, photos
from .batch import MAPS, PHOTOS, find_files
from .errors import CannotProcess, NeedsHeight

OVERVIEW_PX = 480
CLOSEUP_WIDTH_CM = 800  # 8 metres of ground: enough to see people and cars
CLOSEUP_SHAPE = 3 / 2
CLOSEUP_MAX_PX = 1800


def examine(source):
    """Sort the files in `source` by whether we can process them."""
    ready, need_height, refused = [], [], []
    for path in find_files(source):
        try:
            if path.suffix.lower() in PHOTOS:
                with Image.open(path) as photo:
                    photos.pixel_size_cm(photo)
            elif path.suffix.lower() in MAPS:
                with rasterio.open(path) as dataset:
                    maps.pixel_size_cm(dataset)
            else:
                raise CannotProcess("not supported")
            ready.append(path)
        except NeedsHeight:
            need_height.append(path)
        except Exception:  # the full reason is reported when the files are processed
            refused.append(path)
    return ready, need_height, refused


def overview(path):
    """The whole image, small. Also returns a good place to look first, as (x, y) shares."""
    if path.suffix.lower() in PHOTOS:
        with Image.open(path) as photo:
            photo.draft("RGB", (OVERVIEW_PX, OVERVIEW_PX))  # decodes large JPEGs faster
            small = ImageOps.exif_transpose(photo).convert("RGB")
        small.thumbnail((OVERVIEW_PX, OVERVIEW_PX))
        return as_data_url(small), (0.5, 0.5)

    with rasterio.open(path) as dataset:
        scale = min(1, OVERVIEW_PX / max(dataset.width, dataset.height))
        shape = (max(1, round(dataset.height * scale)), max(1, round(dataset.width * scale)))
        small, filled = read_map(dataset, None, shape)
    return as_data_url(small), fullest_spot(filled)


def fullest_spot(filled):
    """Where a map has the most around it, as (x, y) shares. Prefers the middle.

    Maps are often irregular shapes with empty corners, and sometimes an empty middle.
    """
    fullness = Image.fromarray(filled.astype("uint8") * 255).filter(ImageFilter.BoxBlur(20))
    height, width = filled.shape
    x = (np.arange(width) + 0.5) / width
    y = (np.arange(height)[:, None] + 0.5) / height
    off_centre = np.hypot(x - 0.5, y - 0.5)
    row, column = divmod(int(np.argmax(np.asarray(fullness) / 255 - 0.2 * off_centre)), width)
    return float(x[column]), float(y[row, 0])


def closeup(path, x, y, height_m=None, missing_height_m=None):
    """A few metres of ground around (x, y) in full detail, and its cm per pixel.

    See photos.pixel_size_cm for the two heights.
    """
    if path.suffix.lower() in PHOTOS:
        with Image.open(path) as photo:
            size_cm = photos.pixel_size_cm(photo, height_m, missing_height_m)
            upright = ImageOps.exif_transpose(photo).convert("RGB")
        left, top, width, height = area_around(x, y, upright.size, size_cm)
        return as_data_url(upright.crop((left, top, left + width, top + height))), size_cm

    with rasterio.open(path) as dataset:
        size_cm = min(maps.pixel_size_cm(dataset))
        left, top, width, height = area_around(x, y, (dataset.width, dataset.height), size_cm)
        image, _ = read_map(dataset, Window(left, top, width, height), (height, width))
    return as_data_url(image), size_cm


def area_around(x, y, image_size, size_cm):
    """Pixel box (left, top, width, height) centred on (x, y), kept inside the image."""
    width = min(math.ceil(CLOSEUP_WIDTH_CM / size_cm), CLOSEUP_MAX_PX)
    width = max(1, min(width, image_size[0], int(image_size[1] * CLOSEUP_SHAPE)))
    height = max(1, round(width / CLOSEUP_SHAPE))
    left = min(max(0, round(x * image_size[0] - width / 2)), image_size[0] - width)
    top = min(max(0, round(y * image_size[1] - height / 2)), image_size[1] - height)
    return left, top, width, height


def read_map(dataset, window, shape):
    """Part of a map as an ordinary picture, and which of its pixels contain anything."""
    bands = [1, 2, 3] if dataset.count >= 3 else [1]
    pixels = dataset.read(bands, window=window, out_shape=(len(bands), *shape))
    filled = dataset.read_masks(1, window=window, out_shape=shape) > 0
    if pixels.dtype != np.uint8:
        pixels = stretch(pixels.astype("float64"), filled)
    pixels = np.where(filled, pixels, 235).astype("uint8")
    if len(bands) == 1:
        pixels = np.repeat(pixels, 3, axis=0)
    return Image.fromarray(np.moveaxis(pixels, 0, 2)), filled


def stretch(pixels, filled):
    """Elevation and other measurements have no natural colours: show them dark to light."""
    values = pixels[:, filled]
    values = values[np.isfinite(values)]
    if not values.size:
        return np.zeros_like(pixels)
    low, high = np.percentile(values, (2, 98))
    return np.nan_to_num(np.clip((pixels - low) / ((high - low) or 1), 0, 1) * 255)


def as_data_url(image):
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
