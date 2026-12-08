"""Loads config.yaml from the project root."""

from pathlib import Path

import yaml

settings = yaml.safe_load((Path(__file__).parent.parent / "config.yaml").read_text())


def audio_mode() -> str:
    if settings["noise_suppression"] == "auto":
        return "voxlock" if Path(settings["speaker_reference"]).is_file() else "gtcrn"
    return settings["noise_suppression"]
