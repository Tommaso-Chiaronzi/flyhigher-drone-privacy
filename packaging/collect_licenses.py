"""Write THIRD-PARTY-LICENSES.txt: the licences of everything inside the Windows app."""

import sys
from importlib.metadata import distributions
from pathlib import Path

HERE = Path(__file__).parent
LICENCE_FILES = ("LICENSE", "LICENCE", "COPYING", "NOTICE")


def python_packages():
    # Every installed package is listed, including the few used only to build the app.
    for package in sorted(distributions(), key=lambda p: p.metadata["Name"].lower()):
        name = package.metadata["Name"]
        if name == "flyhigher":
            continue
        texts = [
            file.locate().read_text(encoding="utf-8", errors="replace").strip()
            for file in package.files or []
            if file.name.upper().startswith(LICENCE_FILES) and file.suffix != ".py"
        ]
        if not texts:
            author = package.metadata["Author"] or "its authors"
            licence = package.metadata["License"] or package.metadata["License-Expression"]
            texts = [f"Copyright {author}. Licence: {licence}."]
        yield f"{name} {package.version}", "\n\n".join(texts)


def main():
    python = (Path(sys.base_prefix) / "LICENSE.txt").read_text(encoding="utf-8", errors="replace")
    parts = [(HERE / "library-licenses.txt").read_text(encoding="utf-8")]
    for title, text in [("Python", python), *python_packages()]:
        line = "=" * 78
        parts.append(f"{line}\n{title}\n{line}\n\n{text}\n")
    Path("THIRD-PARTY-LICENSES.txt").write_text("\n".join(parts), encoding="utf-8")


if __name__ == "__main__":
    main()
