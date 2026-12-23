import json
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).parent

needs_ruby = pytest.mark.skipif(shutil.which("ruby") is None, reason="ruby not installed")


def make_rgss_game(path: Path, ver: str) -> Path:
    subprocess.run(["ruby", str(HERE / "make_rgss_game.rb"), str(path), ver], check=True)
    return path


def ruby_dump(path: Path):
    out = subprocess.run(["ruby", str(HERE / "dump_rgss.rb"), str(path)], check=True,
                         capture_output=True, text=True).stdout
    return json.loads(out)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("RPGTL_HOME", str(tmp_path / "home"))
