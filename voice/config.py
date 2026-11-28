"""Loads config.yaml from the project root."""

from pathlib import Path

import yaml

settings = yaml.safe_load((Path(__file__).parent.parent / "config.yaml").read_text())
