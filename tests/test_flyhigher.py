import hashlib

import numpy as np
import pytest
import rasterio
from PIL import Image
from PIL.ExifTags import GPS, IFD, Base
from rasterio.enums import ColorInterp, Resampling
from rasterio.transform import Affine, from_origin

from flyhigher import batch
from flyhigher.batch import default_output, run
from flyhigher.cli import main
from flyhigher.maps import pixel_size_cm
from flyhigher.photos import shared_scale

rng = np.random.default_rng(1)
UTM = from_origin(500000, 5000000, 0.01, 0.01)  # 1 cm pixels


def make_map(path, transform=UTM, crs="EPSG:32632", data=None, **extra):
    data = rng.integers(1, 255, (3, 400, 600), "uint8") if data is None else data
    profile = dict(driver="GTiff", count=data.shape[0], height=data.shape[1], width=data.shape[2],
                   dtype=data.dtype, crs=crs, transform=transform)
    with rasterio.open(path, "w", **(profile | extra)) as ds:
        ds.write(data)
    return path


XMP = b"""<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description
 drone-dji:RelativeAltitude="+30.00" drone-dji:GimbalPitchDegree="-90.00"
 drone-dji:DroneSerialNumber="SECRET123"/></rdf:RDF></x:xmpmeta>"""


def make_photo(path, xmp=XMP, size=(4032, 3024), **details):
    exif = Image.Exif()
    exif[Base.Make] = "DJI"
    exif[Base.Artist] = "SECRET NAME"
    exif[IFD.Exif] = {
        Base.FocalLengthIn35mmFilm: 24, Base.ExifImageWidth: size[0], Base.ExifImageHeight: size[1],
        Base.FocalPlaneXResolution: 4000.0, Base.BodySerialNumber: "SECRET456",
        Base.MakerNote: b"SECRET789",
    } | {getattr(Base, k): v for k, v in details.items()}
    exif[IFD.GPSInfo] = {
        GPS.GPSLatitudeRef: "N", GPS.GPSLatitude: (45.0, 30.0, 15.5),
        GPS.GPSLongitudeRef: "E", GPS.GPSLongitude: (9.0, 10.0, 20.25),
    }
    image = Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), "uint8"))
    image.save(path, exif=exif.tobytes(), xmp=xmp, comment=b"SECRET comment")
    return path


def one(source, tmp_path, *args, **kwargs):
    (result,) = run(source, tmp_path / "out", *args, **kwargs)
    return result


def run_one_cm(source, output):
    (result,) = run(source, output)
    return result.before_cm


# Maps

@pytest.mark.parametrize("crs, transform", [
    ("EPSG:32632", UTM),
    ("EPSG:3857", from_origin(1000000, 8399737, 0.03, 0.03)),  # 60 N: really 1.5 cm
    ("EPSG:4326", from_origin(9, 60, 2e-7, 2e-7)),
    ("EPSG:2263", from_origin(980000, 200000, 0.05, 0.05)),  # US feet
    ("EPSG:32632", Affine.translation(500000, 5000000) @ Affine.rotation(30) @ Affine.scale(0.01, -0.01)),
])
def test_map_is_coarse_enough_and_stays_in_place(tmp_path, crs, transform):
    source = make_map(tmp_path / "map.tif", transform, crs)
    result = one(source, tmp_path)
    assert result.problem is None
    with rasterio.open(source) as a, rasterio.open(result.output) as b:
        sizes = pixel_size_cm(b)
        assert min(sizes) >= 4 * 0.999 and max(sizes) < 4.2
        assert a.crs == b.crs
        for corner in ((0, 0), (1, 0), (0, 1), (1, 1)):
            old = a.transform @ (corner[0] * a.width, corner[1] * a.height)
            new = b.transform @ (corner[0] * b.width, corner[1] * b.height)
            assert new == pytest.approx(old, abs=a.res[0] / 10)


def test_mercator_size_is_measured_on_the_ground(tmp_path):
    path = make_map(tmp_path / "m.tif", from_origin(1000000, 8399737, 0.03, 0.03), "EPSG:3857")
    with rasterio.open(path) as ds:
        assert min(pixel_size_cm(ds)) == pytest.approx(1.5, rel=0.01)


def test_pixels_are_averaged_not_dropped(tmp_path):
    checkers = np.zeros((1, 400, 400), "uint8")
    checkers[:, ::2, ::2] = checkers[:, 1::2, 1::2] = 200
    source = make_map(tmp_path / "map.tif", data=checkers)
    with rasterio.open(source, "r+") as ds:  # overviews that dropped pixels must not leak in
        ds.build_overviews([2, 4], Resampling.nearest)
    with rasterio.open(one(source, tmp_path).output) as ds:
        assert ds.shape == (100, 100)
        assert np.all(ds.read() == 100)


def test_nodata_does_not_darken_edges(tmp_path):
    data = np.full((1, 400, 400), 200, "uint8")
    data[:, :, :202] = 0
    source = make_map(tmp_path / "map.tif", data=data, nodata=0)
    with rasterio.open(one(source, tmp_path).output) as ds:
        assert ds.nodata == 0
        assert set(np.unique(ds.read())) == {0, 200}


def test_alpha_and_separate_masks_survive(tmp_path):
    data = np.full((4, 400, 400), 200, "uint8")
    data[3], data[:, :, :200] = 255, 0
    alpha = make_map(tmp_path / "alpha.tif", data=data, photometric="RGB", alpha="YES")
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        masked = make_map(tmp_path / "masked.tif", data=data[:3], photometric="RGB")
        with rasterio.open(masked, "r+") as ds:
            ds.write_mask(data[3])
    for path in (alpha, masked):
        (result,) = run(path, tmp_path / path.stem)
        assert result.problem is None
        with rasterio.open(result.output) as ds:
            assert ds.colorinterp[-1] == ColorInterp.alpha
            assert np.all(ds.read(4)[:, :50] == 0) and np.all(ds.read(4)[:, 50:] == 255)
            assert np.all(ds.read(1)[:, 50:] == 200)


def test_personal_tags_are_dropped_from_maps(tmp_path):
    source = make_map(tmp_path / "map.tif")
    with rasterio.open(source, "r+") as ds:
        ds.update_tags(TIFFTAG_ARTIST="SECRET", TIFFTAG_IMAGEDESCRIPTION="SECRET", note="SECRET")
        ds.update_tags(1, who="SECRET")
        ds.set_band_description(1, "SECRET")
    result = one(source, tmp_path)
    assert b"SECRET" not in result.output.read_bytes()


def test_elevation_values_keep_their_scale(tmp_path):
    data = np.full((1, 400, 400), 1234, "int16")
    source = make_map(tmp_path / "dem.tif", data=data, nodata=-9999)
    with rasterio.open(source, "r+") as ds:
        ds.scales, ds.offsets = (0.1,), (5.0,)
    with rasterio.open(one(source, tmp_path).output) as ds:
        assert (ds.scales, ds.offsets, ds.nodata, ds.dtypes) == ((0.1,), (5.0,), -9999, ("int16",))
        assert np.all(ds.read() == 1234)


def test_already_coarse_map_keeps_its_pixels(tmp_path):
    source = make_map(tmp_path / "map.tif", from_origin(500000, 5000000, 0.1, 0.1))
    with rasterio.open(source) as a, rasterio.open(one(source, tmp_path).output) as b:
        assert np.array_equal(a.read(), b.read())


def test_maps_we_cannot_measure_are_refused(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    make_map(folder / "nowhere.tif", crs=None)
    make_map(folder / "colours.tif", data=np.ones((1, 9, 9), "uint8"), photometric="palette")
    with rasterio.open(folder / "colours.tif", "r+") as ds:
        ds.write_colormap(1, {1: (255, 0, 0, 255)})
    (folder / "broken.tif").write_bytes(b"not a tiff")
    results = list(run(folder, tmp_path / "out"))
    assert len(results) == 3 and all(r.problem for r in results)
    assert not [p for p in (tmp_path / "out").rglob("*") if p.is_file()]


# Photos

def test_photo_size_and_metadata(tmp_path):
    source = make_photo(tmp_path / "DJI_0001.JPG")
    result = one(source, tmp_path)
    # 30 m x 43.27 mm / (24 mm x 5451 px, the diagonal of the 3:2 sensor this could be cropped from)
    assert result.before_cm == pytest.approx(0.992, abs=0.001)
    assert 4 <= result.after_cm < 4.4
    assert b"SECRET" in source.read_bytes()
    assert b"SECRET" not in result.output.read_bytes()
    with Image.open(result.output) as image:
        exif = image.getexif()
        details, location = exif.get_ifd(IFD.Exif), exif.get_ifd(IFD.GPSInfo)
        assert exif[Base.Make] == "DJI"
        assert (details[Base.ExifImageWidth], details[Base.ExifImageHeight]) == image.size
        assert float(details[Base.FocalPlaneXResolution]) == pytest.approx(4000 * image.width / 4032, rel=1e-3)
        assert [float(v) for v in location[GPS.GPSLatitude]] == [45, 30, 15.5]
        assert [float(v) for v in location[GPS.GPSLongitude]] == [9, 10, 20.25]


def test_photos_from_similar_heights_get_the_same_size(tmp_path):
    sizes = set()
    for height in (29.6, 29.8, 30.0, 30.2, 30.4):
        xmp = f'<a drone-dji:RelativeAltitude="{height}"/>'.encode()
        folder = tmp_path / str(height)
        folder.mkdir()
        with Image.open(one(make_photo(folder / "a.jpg", xmp=xmp), folder).output) as image:
            sizes.add(image.size)
    assert len(sizes) == 1


@pytest.mark.parametrize("before_cm", [0.3, 1.0, 2.2, 3.63, 3.64, 3.99])
def test_photos_are_never_sharper_and_at_most_a_step_coarser(before_cm):
    after_cm = before_cm / shared_scale(before_cm / 4)
    assert 4 * 0.9999 <= after_cm <= 4.4 * 1.0001


def test_result_can_be_processed_again(tmp_path):
    first = one(make_photo(tmp_path / "a.jpg"), tmp_path)
    (second,) = run(first.output, tmp_path / "again", 8)
    assert second.before_cm == pytest.approx(first.after_cm, rel=0.01)


def test_height_can_be_given(tmp_path):
    source = make_photo(tmp_path / "a.jpg", xmp=b"")
    assert "height" in one(source, tmp_path).problem
    assert one(source, tmp_path, height_m=60).before_cm == pytest.approx(1.985, abs=0.001)


@pytest.mark.parametrize("altitude", ["-5.0", "+0.00", "nan", "99999999"])
def test_impossible_heights_are_refused(tmp_path, altitude):
    xmp = f'<a drone-dji:RelativeAltitude="{altitude}"/>'.encode()
    assert "height" in one(make_photo(tmp_path / "a.jpg", xmp=xmp), tmp_path).problem


def test_height_written_as_an_element(tmp_path):
    xmp = b"<drone-dji:RelativeAltitude>+30.0</drone-dji:RelativeAltitude>"
    assert one(make_photo(tmp_path / "a.jpg", xmp=xmp), tmp_path).before_cm == pytest.approx(0.992, abs=0.001)


def test_cropped_photo_uses_original_size(tmp_path):
    source = make_photo(tmp_path / "a.jpg", size=(1000, 750), ExifImageWidth=4032, ExifImageHeight=3024)
    assert one(source, tmp_path).before_cm == pytest.approx(0.992, abs=0.001)


def test_wide_photo_counts_the_cropped_part_of_the_sensor(tmp_path):
    # A real DJI flight at 40.1 m: 4000 x 2250 from a 6.16 x 4.62 mm sensor behind a
    # 3.61 mm lens. That is 1.71 cm per pixel, and matching photos measured 1.64 to 1.67.
    xmp = XMP.replace(b"+30.00", b"+40.10")
    source = make_photo(tmp_path / "a.jpg", xmp=xmp, size=(4000, 2250), FocalLengthIn35mmFilm=20)
    assert one(source, tmp_path).before_cm == pytest.approx(1.71, rel=0.02)


def test_edited_wide_photo_uses_its_original_width(tmp_path):
    source = make_photo(tmp_path / "a.jpg", size=(1000, 750), ExifImageWidth=4000, ExifImageHeight=2250)
    wide = make_photo(tmp_path / "b.jpg", size=(4000, 2250))
    assert one(source, tmp_path).before_cm == pytest.approx(run_one_cm(wide, tmp_path / "wide"))


def test_digital_zoom_makes_photos_sharper(tmp_path):
    source = make_photo(tmp_path / "a.jpg", DigitalZoomRatio=2)
    assert one(source, tmp_path).before_cm == pytest.approx(0.992 / 2, abs=0.001)


def test_photo_pixels_are_averaged_not_dropped(tmp_path):
    source = make_photo(tmp_path / "a.jpg")
    with Image.open(source) as photo:
        details = {"exif": photo.info["exif"], "xmp": XMP}
        stripes = np.zeros((3024, 4032, 3), "uint8")
        stripes[::2] = 200
        Image.fromarray(stripes).save(source, quality=100, **details)
    with Image.open(one(source, tmp_path).output) as copy:
        assert np.ptp(np.asarray(copy.convert("L")).astype(int)) < 60


def test_lens_described_by_pixel_density(tmp_path):
    # Canon S100: 1.86 micrometre pixels behind a 5.2 mm lens
    source = make_photo(tmp_path / "a.jpg", FocalLengthIn35mmFilm=0, FocalLength=5.2,
                        FocalPlaneXResolution=13651.877, FocalPlaneResolutionUnit=2)
    result = one(source, tmp_path)
    assert result.before_cm == pytest.approx(3000 * 0.00186 / 5.2, rel=0.001)
    (again,) = run(result.output, tmp_path / "again", 8)
    assert again.before_cm == pytest.approx(result.after_cm, rel=0.001)


def test_photo_without_lens_details_is_refused(tmp_path):
    source = make_photo(tmp_path / "a.jpg", FocalLengthIn35mmFilm=0)
    assert "lens" in one(source, tmp_path).problem


# Folders

@pytest.mark.parametrize("after_cm", [3.9, 1.0])
def test_a_copy_that_is_still_too_sharp_is_thrown_away(tmp_path, monkeypatch, after_cm):
    def too_sharp(source, destination, *args):
        destination.write_bytes(b"sharp")
        return 1.0, after_cm

    monkeypatch.setattr(batch, "reduce_photo", too_sharp)
    assert "still" in one(make_photo(tmp_path / "a.jpg"), tmp_path).problem
    assert not [p for p in (tmp_path / "out").rglob("*") if p.is_file()]


def test_command_line_height_reaches_the_photos(tmp_path):
    source = make_photo(tmp_path / "a.jpg")  # recorded 30 m
    for height in ("30", "15"):
        assert main([str(source), "-o", str(tmp_path / height), "--height", height]) == 0
    with Image.open(tmp_path / "30/a.jpg") as high, Image.open(tmp_path / "15/a.jpg") as low:
        assert low.width < 0.6 * high.width


def test_folder_is_mirrored_and_originals_untouched(tmp_path):
    folder = tmp_path / "flight"
    (folder / "day 2").mkdir(parents=True)
    make_map(folder / "map.tif")
    make_photo(folder / "day 2" / "a.jpg")
    (folder / "video.MP4").write_bytes(b"x")
    (folder / "notes.txt").write_text("x")
    before = {p: hashlib.sha256(p.read_bytes()).digest() for p in folder.rglob("*") if p.is_file()}
    out = tmp_path / "out"
    assert main([str(folder), "-o", str(out)]) == 1  # the video needs attention
    assert {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} == {"map.tif", "day 2/a.jpg"}
    assert before == {p: hashlib.sha256(p.read_bytes()).digest() for p in folder.rglob("*") if p.is_file()}


def test_every_file_that_could_hold_a_picture_is_reported(tmp_path):
    folder = tmp_path / "flight"
    folder.mkdir()
    make_map(folder / "map.tif")
    pictures = {"a.ARW", "b.cr2", "c.nef", "d.insv", "e.m4v", "f.bmp", "g.unheard-of", "no extension"}
    for name in pictures | {"notes.txt", "flight.SRT", "Thumbs.db"}:
        (folder / name).write_bytes(b"x")
    results = list(run(folder, tmp_path / "out"))
    assert {r.source.name for r in results if r.problem} == pictures
    assert [r.source.name for r in results if not r.problem] == ["map.tif"]


def test_existing_results_are_never_overwritten(tmp_path):
    source = make_map(tmp_path / "map.tif")
    folder = default_output(source, 4)
    assert folder.name == "map_4cm"
    list(run(source, folder))
    assert default_output(source, 4).name == "map_4cm-2"
    with pytest.raises(ValueError, match="already contains"):
        list(run(source, folder))


def test_output_inside_source_is_refused(tmp_path):
    make_map(tmp_path / "map.tif")
    with pytest.raises(ValueError, match="inside"):
        list(run(tmp_path, tmp_path / "out"))
