<img src="src/flyhigher/window/logo.svg" width="96" alt="">

# flyhigher: drone photo privacy

**Share drone maps and photos without sharing people's faces.**

flyhigher makes copies of your drone images that look as if the drone had flown higher: still good for tracing buildings and roads, too coarse for faces. It runs on your computer, never uploads anything, and never changes your originals.

![The flyhigher window: a drone photo, original on the left and coarser copy on the right, beside a scale from 2 to 20 cm per pixel](docs/window.png)

## Who it's for

Anyone about to give drone images to someone else:

- **Humanitarian and community mappers** publishing imagery of a village, camp or flood on a public site such as OpenAerialMap.
- **Researchers, journalists and local authorities** releasing survey flights as open data.
- **Drone pilots** handing photos to a client or posting them online.

The people below rarely agreed to be photographed, and some are at real risk if they are found. Once an image is public, it can't be taken back.

## Why not just resize the images?

- **Resizing by 50% doesn't tell you if it's enough.** What matters is how much ground each pixel covers, which depends on height, lens and map projection. flyhigher works that out and gives every image the same, stated level of detail.
- **Ordinary image editors can lose the location**, which makes a map useless as a map. flyhigher keeps it.
- **Photos carry hidden extras.** Some cameras embed a second copy of the picture inside each photo, and some record serial numbers. A tool that keeps those can undo your work. flyhigher removes them.

You may not need it if you make maps yourself: tools such as OpenDroneMap let you choose the map's resolution when you create it. flyhigher is for maps that already exist, for raw photos, and for people who don't use those tools.

## Use it

**With a window:**

1. Open a folder of maps or photos, or drag it onto the window.
2. Move the marker on the scale. Your own image shows the original and the copy side by side, and a drawn face shows what is left of a person.
3. Save. The copies go in a new folder next to the original, and any file that could not be copied is listed with the reason.

On Windows, download [flyhigher.exe](https://github.com/Tommaso-Chiaronzi/flyhigher-drone-privacy/releases/latest/download/flyhigher.exe). It isn't signed, so Windows may warn you the first time. On any system with [uv](https://docs.astral.sh/uv/), run this from a copy of this repository:

```
uv run flyhigher-app
```

On Linux, use `uv run --extra linux-window flyhigher-app`. On Windows, the window needs Microsoft's WebView2, which Windows 11 includes.

**From the command line:**

```
uv run flyhigher my-flight/                     # 4 cm per pixel
uv run flyhigher map.tif -r 10 -o public/       # 10 cm per pixel, into a chosen folder
uv run flyhigher photos/ --height 60            # photos that don't record their height
```

Anything it can't handle is listed as **NOT PROCESSED** and left out of the new folder. That includes any kind of file it doesn't know; only text files and flight logs are left out without a mention. The command then exits with status 1.

## What this does not do

**Lower resolution reduces the risk. It does not make an image anonymous.** Someone can still be identified by their home, their vehicle, or where they are standing. Look at the result before you publish it, and leave out sensitive places altogether.

- **Photo resolution is an estimate.** It comes from the drone's recorded height above *take-off*. If the ground rises during the flight, or people are on rooftops, they are closer than the drone thinks and will appear in more detail. In hilly places, choose **Correct the height** in the window, or `--height` on the command line, and enter the smallest distance between the drone and whatever is below it.
- **Photo positions and times are kept**, because map-making software needs them. The first photo may show where the pilot took off.
- **You are still responsible** for following the drone, privacy and data protection laws where you fly and publish. flyhigher does not make an image legal to share.
- **Not supported:** video, RAW/DNG, PNG, 3D models, maps with a colour table, and photos that don't describe their lens.

## Tested on

20 maps from OpenAerialMap, and photos from 19 published flights by DJI, Autel, Hasselblad, Parrot, Canon, Nikon and Sony cameras.

- All 20 maps worked and stayed in place.
- 5 flights worked automatically: DJI, Autel and Hasselblad photos that record their height.
- 11 more worked once given the flight height.
- 3 flights with a Sony WX220 were refused, because its photos don't describe the lens.

### Can you still build a map from the smaller photos?

Yes, in the three flights tested. Each was mapped twice with [OpenDroneMap](https://github.com/OpenDroneMap/ODM) 3.6.2 at 4 cm per pixel: once from the original photos and once from flyhigher's copies.

| Flight (all DJI) | Photos used: originals / copies | Typical shift between the two maps |
|---|---|---|
| [Sheffield Park](https://github.com/pierotofy/drone_dataset_sheffield_park_1), 77 photos | 77 / 77 | 0.07 m |
| [Brighton Beach](https://github.com/pierotofy/drone_dataset_brighton_beach), 18 photos | 18 / 18 | 0.25 m |
| [Mygla](https://github.com/merkato/odm_mygla_dataset), 29 photos | 27 / 27 | 0.57 m |

Mapping the same originals twice already gives shifts of 0.02 to 0.10 m. Mygla differs most because its height varied from 7 to 34 m, so its copies have many different sizes. Keep the originals for survey-grade work. The test can be repeated with [map-test.yml](.github/workflows/map-test.yml).

## Why 4 cm?

The [responsible drone usage guide](https://github.com/responsible-usage-guides/drone) suggests around 4 cm per pixel as a good default for mapping. A face is then only 4 to 5 pixels wide. Below about 3 cm, it warns, faces can start to become recognizable.

That is a cautious limit. At 4 cm per pixel, a person's eyes are less than 2 pixels apart. In [one study](https://arxiv.org/abs/2503.20108), software comparing two photos could tell whether they showed the same person 95% of the time with 10 pixels between the eyes, but only 27% with 5. People may still recognize someone they know from less, and clothes, cars and places can identify a person without a face.

This project answers a need raised by the humanitarian mapping community in [drone#3](https://github.com/responsible-usage-guides/drone/issues/3) and [openaerialmap#382](https://github.com/hotosm/openaerialmap/issues/382). It is independent and not endorsed by either project.

## How it works

- **Maps:** pixel size is measured on the ground in several places, because the size written in the file can be misleading (a "4 cm" Web Mercator pixel covers only 2 cm at 60° latitude). Pixels are averaged, then written to a new Cloud Optimized GeoTIFF.
- **Photos:** resolution is worked out from flight height, 35 mm-equivalent focal length and image size. When the details are ambiguous, flyhigher assumes the sharper case. Photos are shrunk in steps of 10%, so that those taken from similar heights keep the same size, which map-making software needs. A copy can therefore be up to 10% coarser than you asked, but not sharper.
- Every result is checked against the resolution you asked for. If it falls short, it isn't saved.

## Help

The most useful contribution is **trying it on photos from your drone** and reporting the model and what happened. Please don't attach photos that show people.

The code is small, and each file does one thing:

| File | What it does |
|---|---|
| `maps.py` | Shrinks one map |
| `photos.py` | Shrinks one photo |
| `batch.py` | Goes through a folder and reports what happened |
| `preview.py` | Prepares the before-and-after pictures |
| `gui.py` and `window/` | The window: Python does the work, a web page draws it |
| `cli.py` | The command line |

To run the tests: `uv run pytest`

The photo in the screenshot is from the [Brighton Beach dataset](https://github.com/pierotofy/drone_dataset_brighton_beach) ([BSD 2-Clause](docs/window-photo-license.txt)). The one on the opening screen is from [Garfield](https://github.com/OpenDroneMap/odm_data_garfield_msp) (CC0).

flyhigher is under the [MIT license](LICENSE). The Windows app also contains other open-source libraries, including GEOS and libiconv, which are covered by the LGPL. Their licences and source code are on the [release page](https://github.com/Tommaso-Chiaronzi/flyhigher-drone-privacy/releases).
