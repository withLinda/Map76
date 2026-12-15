"""Build and validate the two public pages from the isolated Astro project."""

import re
import subprocess
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1] / "feedback"
PAGES = {"index.html", "privacy/index.html"}
ASSET = re.compile(r"_astro/[\w.-]+\.[\w-]{8}\.(?:css|js)", re.ASCII)
ENTRIES = {"FeedbackBoard", "FeedbackForm"}


def public_files(directory: Path) -> set[str]:
    """Accept only ordinary pages and hashed bundles, including their imported chunks."""
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Missing or linked feedback build.")
    files = set()
    for path in directory.rglob("*"):
        name = path.relative_to(directory).as_posix()
        if path.is_symlink():
            raise ValueError(f"Linked feedback file: {name}")
        if name in {"_astro", "privacy"} and path.is_dir():
            continue
        if (name not in PAGES and not ASSET.fullmatch(name)) or not path.is_file():
            raise ValueError(f"Unexpected feedback file: {name}")
        info = path.stat()
        if info.st_nlink != 1 or not info.st_size:
            raise ValueError(f"Linked or empty feedback file: {name}")
        files.add(name)
    if not PAGES <= files:
        raise ValueError("Incomplete feedback pages.")

    # The pinned build emits two module entries and one stylesheet. The privacy
    # page is self-contained. Only follow imports from the actual board entries.
    html = (directory / "index.html").read_text(encoding="utf-8")
    modules = re.findall(r'<script type="module" src="/feedback/(_astro/[^"]+\.js)"', html)
    styles = re.findall(r'<link rel="stylesheet" href="/feedback/(_astro/index\.[\w-]+\.css)"', html)
    entries = {Path(name).name.partition(".")[0] for name in modules}
    if len(styles) != 1 or len(modules) != len(ENTRIES) or entries != ENTRIES:
        raise ValueError("Incomplete feedback entries.")
    required = PAGES.union(styles)
    while modules:
        name = modules.pop()
        if name not in files:
            raise ValueError(f"Missing feedback module: {name}")
        if name in required:
            continue
        required.add(name)
        script = (directory / name).read_text(encoding="utf-8")
        modules.extend("_astro/" + chunk for chunk in re.findall(r'["\']\./([^"\']+\.js)["\']', script))
    if required != files:
        raise ValueError("Missing or unexpected feedback assets.")
    return files


def build_feedback(destination: Path) -> None:
    """Build directly into a new export stage, never the local Flask preview."""
    try:
        subprocess.run(["npm", "run", "build", "--", "--outDir", str(destination.absolute())],
                       cwd=PROJECT, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Feedback build failed. Use Node 24 and run npm ci --prefix feedback.") from error
    public_files(destination)
    html = (destination / "index.html").read_text(encoding="utf-8")
    if 'data-endpoint="https://feedback.withlinda.dev"' not in html or 'data-site="map76"' not in html:
        raise ValueError("Expected the production Map76 feedback board.")
