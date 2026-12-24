import base64
import io
import time

import numpy as np
import pytest
from PIL import Image
from rasterio.transform import from_origin
from test_flyhigher import UTM, make_map, make_photo

from flyhigher import preview
from flyhigher.batch import run
from flyhigher.gui import Api


def picture(data_url):
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",")[1])))


def test_files_are_sorted_by_what_they_need(tmp_path):
    make_map(tmp_path / "map.tif")
    make_photo(tmp_path / "with height.jpg")
    make_photo(tmp_path / "without height.jpg", xmp=b"")
    make_photo(tmp_path / "no lens.jpg", FocalLengthIn35mmFilm=0)
    make_map(tmp_path / "nowhere.tif", crs=None)
    (tmp_path / "broken.jpg").write_bytes(b"x")
    (tmp_path / "video.mp4").write_bytes(b"x")
    ready, need_height, refused = ([p.name for p in group] for group in preview.examine(tmp_path))
    assert ready == ["map.tif", "with height.jpg"]
    assert need_height == ["without height.jpg"]
    assert sorted(refused) == ["broken.jpg", "no lens.jpg", "nowhere.tif", "video.mp4"]


def test_closeup_shows_the_same_ground_at_any_resolution(tmp_path):
    for name, pixel_m, width in (("fine", 0.01, 800), ("coarse", 0.02, 400)):
        path = make_map(tmp_path / f"{name}.tif", from_origin(500000, 5000000, pixel_m, pixel_m),
                        data=np.full((3, 900, 1200), 90, "uint8"))
        image, size_cm = preview.closeup(path, 0.5, 0.5)
        assert picture(image).width == pytest.approx(width, abs=2)
        assert size_cm == pytest.approx(pixel_m * 100, rel=0.01)


def test_closeup_near_an_edge_stays_inside(tmp_path):
    for path in (make_map(tmp_path / "map.tif"), make_photo(tmp_path / "photo.jpg")):
        for x, y in ((0, 0), (1, 1)):
            image, _ = preview.closeup(path, x, y)
            assert picture(image).width > 1


def test_overview_starts_where_the_map_has_content(tmp_path):
    data = np.zeros((1, 400, 400), "uint8")
    data[:, 300:, 300:] = 200
    _, (x, y) = preview.overview(make_map(tmp_path / "map.tif", data=data, nodata=0))
    assert x > 0.75 and y > 0.75


def test_overview_starts_in_the_middle_of_a_full_map(tmp_path):
    _, spot = preview.overview(make_map(tmp_path / "map.tif"))
    assert spot == pytest.approx((0.5, 0.5), abs=0.01)


def test_elevation_map_can_be_previewed(tmp_path):
    data = np.linspace(200, 300, 160000, dtype="float32").reshape(1, 400, 400)
    data[0, :10] = np.nan
    image, _ = preview.overview(make_map(tmp_path / "dem.tif", UTM, data=data, nodata=np.nan))
    shades = np.asarray(picture(image).convert("L"))
    assert shades[-1].mean() > shades[60].mean() + 100


def test_missing_height_only_applies_to_photos_without_one(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    make_photo(folder / "a.jpg")
    make_photo(folder / "b.jpg", xmp=b"")
    a, b = run(folder, tmp_path / "out", missing_height_m=60)
    assert b.before_cm == pytest.approx(2 * a.before_cm)  # 60 m and its own 30 m


def test_a_recorded_height_can_be_corrected(tmp_path):
    path = make_photo(tmp_path / "a.jpg")  # recorded 30 m
    assert preview.closeup(path, 0.5, 0.5, 15)[1] == pytest.approx(preview.closeup(path, 0.5, 0.5)[1] / 2)


def test_window_applies_the_corrected_height_to_the_copies(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    make_photo(folder / "a.jpg")
    make_photo(folder / "b.jpg", xmp=b"")
    make_map(folder / "map.tif")
    api = Api()
    found = api.examine(folder)
    assert (found["ready"], found["haveHeight"], found["needHeight"]) == (2, 1, 1)
    widths = {}
    for heights in ((None, 30), (15, None)):
        api.start(4, *heights)
        while not api.progress()["finished"]:
            time.sleep(0.01)
        assert api.progress()["saved"] == 3
        widths[heights] = [Image.open(api._output / name).width for name in ("a.jpg", "b.jpg")]
    assert widths[None, 30][0] == widths[None, 30][1]
    assert widths[15, None][0] == widths[15, None][1] < 0.6 * widths[None, 30][0]


def test_stopping_the_window_leaves_the_rest_alone(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for n in range(30):
        make_photo(folder / f"{n}.jpg", size=(400, 300))
    api = Api()
    api.examine(folder)
    api._stop.clear = lambda: None  # stop is already pressed when the first photo finishes
    api.stop()
    api.start(4, None, None)
    while not api.progress()["finished"]:
        time.sleep(0.01)
    assert api.progress()["saved"] == 1
