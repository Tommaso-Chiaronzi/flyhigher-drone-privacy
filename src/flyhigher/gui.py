"""The window. The page in window/ draws it; this file does the work it asks for."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

from . import preview
from .batch import PHOTOS, default_output, find_files, run

PAGE = Path(__file__).parent / "window" / "index.html"


class Api:
    """Every method without an underscore can be called from window/app.js."""

    def __init__(self, first_source=None):
        self._first_source = first_source
        self._window = None
        self._source = None
        self._samples = []
        self._output = None
        self._stop = threading.Event()
        self._progress = {}

    def first_source(self):
        """A folder dropped on the app's icon, if any."""
        return self._first_source

    def choose_folder(self):
        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return chosen[0] if chosen else None

    def choose_file(self):
        kinds = ("Maps and photos (*.tif;*.tiff;*.jpg;*.jpeg)",)
        chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=kinds)
        return chosen[0] if chosen else None

    def examine(self, source):
        self._source = Path(source)
        ready, need_height, refused = preview.examine(self._source)
        # Photos without a height come last: they can't be previewed until we know it.
        self._samples = ready + need_height
        return {
            "name": self._source.name or str(self._source),
            "ready": len(ready),
            "needHeight": len(need_height),
            "haveHeight": sum(path.suffix.lower() in PHOTOS for path in ready),
            "refused": [path.name for path in refused],
        }

    def overview(self, index):
        path = self._samples[index]
        image, (x, y) = preview.overview(path)
        return {"name": path.name, "image": image, "x": x, "y": y}

    def closeup(self, index, x, y, height_m, missing_height_m):
        image, size_cm = preview.closeup(self._samples[index], x, y, height_m, missing_height_m)
        return {"image": image, "cm": size_cm}

    def start(self, target_cm, height_m, missing_height_m):
        """`height_m` replaces every recorded height, `missing_height_m` only fills gaps."""
        self._output = default_output(self._source.resolve(), target_cm)
        self._stop.clear()
        self._progress = {"total": 0, "saved": 0, "problems": [], "finished": False, "error": None}
        arguments = (target_cm, height_m, missing_height_m)
        threading.Thread(target=self._work, args=arguments, daemon=True).start()

    def _work(self, target_cm, height_m, missing_height_m):
        progress = self._progress
        try:
            progress["total"] = len(find_files(self._source))
            for result in run(
                self._source, self._output, target_cm, height_m, missing_height_m
            ):
                if result.problem:
                    progress["problems"].append({"name": result.source.name, "why": result.problem})
                else:
                    progress["saved"] += 1
                if self._stop.is_set():
                    break
        except Exception as exc:
            progress["error"] = str(exc)
        progress["finished"] = True

    def progress(self):
        return self._progress | {"folder": self._output.name, "stopped": self._stop.is_set()}

    def stop(self):
        """Stops after the current file."""
        self._stop.set()

    def open_output(self):
        if sys.platform == "win32":
            os.startfile(self._output)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", self._output])

    def _accept_drops(self):
        """Only Python learns the full path of a dropped folder, so pass it on to the page."""

        def dropped(event):
            files = event["dataTransfer"]["files"]
            path = files[0].get("pywebviewFullPath") if files else None
            self._window.evaluate_js(f"openSource({json.dumps(path)})")

        self._window.dom.document.events.drop += DOMEventHandler(dropped, prevent_default=True)


def create_window(first_source=None):
    api = Api(first_source)
    window = webview.create_window(
        "flyhigher", str(PAGE), js_api=api, width=1040, height=650, min_size=(900, 560),
        background_color="#ffffff",
    )
    api._window = window
    window.events.loaded += api._accept_drops
    window.events.closed += api.stop
    return window


def main():
    # Dropping a folder on the app's icon passes its path; anything more is a command.
    arguments = sys.argv[1:]
    if len(arguments) > 1:
        from .cli import main as command_line

        raise SystemExit(command_line(arguments))
    create_window(arguments[0] if arguments else None)
    webview.start()


if __name__ == "__main__":
    main()
