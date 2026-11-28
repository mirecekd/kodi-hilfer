# proxy/version.py
"""Version YYYYMMDD.X of this build. scripts/release.py --write rewrites __version__; the image build sets the env instead."""
import os

__version__ = "dev"


def get_version():
    return os.environ.get("KODI_HILFER_VERSION", "").strip() or __version__
