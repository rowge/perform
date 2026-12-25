"""Watch the inbox where a cron job drops new videos.

The cron job is separate. It downloads one channel into the inbox and
exits. This program stays running. A video already in the inbox is
handled first. After that, each file that lands is moved into the
library under a clean name and transcoded to MP4.

Run it with: pip install watchfiles
"""

import re
import subprocess
import time
from pathlib import Path

from watchfiles import Change, watch

INBOX = Path("incoming")
LIBRARY = Path("library")
VIDEO_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
PARTIAL_MARKERS = (".part", ".ytdl", ".temp", ".crdownload")


def clean_name(path: Path) -> str:
    stem = re.sub(r"[^\w.\- ]+", "", path.stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    return stem or "video"


def ready(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.suffix.lower() not in VIDEO_SUFFIXES:
        return False
    lowered = path.name.lower()
    if any(marker in lowered for marker in PARTIAL_MARKERS):
        return False
    size = path.stat().st_size
    time.sleep(1)
    return path.is_file() and path.stat().st_size == size and size > 0


def handle(path: Path) -> None:
    if not ready(path):
        return
    name = clean_name(path)
    target = LIBRARY / f"{name}.mp4"
    if target.exists():
        return
    held = LIBRARY / f".{name}{path.suffix.lower()}.incoming"
    partial = LIBRARY / f".{name}.mp4.part"
    path.rename(held)
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(held),
        "-c:v",
        "libx264",
        "-crf",
        "20",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        str(partial),
    ]
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError:
        return
    partial.rename(target)
    if held.exists():
        held.unlink()


def files_already_there():
    for path in INBOX.iterdir():
        if path.is_file():
            yield path


def main() -> None:
    INBOX.mkdir(parents=True, exist_ok=True)
    LIBRARY.mkdir(parents=True, exist_ok=True)
    for path in files_already_there():
        handle(path)
    for changes in watch(INBOX, recursive=False):
        for change, raw in changes:
            if change is Change.deleted:
                continue
            handle(Path(raw))


if __name__ == "__main__":
    main()
