# scripts/test_release.py
"""Run: python3 scripts/test_release.py (plain asserts, prints PASS)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release

D = "20261128"

assert release.next_version([], D) == D + ".1"                                   # first of the day
assert release.next_version([D + ".1", D + ".2"], D) == D + ".3"                 # next = max + 1
assert release.next_version([D + ".2", D + ".10", D + ".9"], D) == D + ".11"     # numeric, not lexical
assert release.next_version(["20261127.5", D + ".1"], D) == D + ".2"             # other days do not count
assert release.next_version(["20261127.5", "20261127.6"], D) == D + ".1"         # a new day restarts at .1
assert release.next_version(["v1.0", "2x", D + ".x", D + ".1-rc", D + "1.4", "", " " + D + ".3 "], D) == D + ".4"

with tempfile.TemporaryDirectory() as tmp:
    f = Path(tmp) / "version.py"
    f.write_text('# x\n__version__ = "dev"\n\ndef get_version():\n    return __version__\n', encoding="utf-8")
    release.write_version(D + ".3", f)
    assert '__version__ = "20261128.3"' in f.read_text(encoding="utf-8")
    release.write_version(D + ".4", f)
    text = f.read_text(encoding="utf-8")
    assert '__version__ = "20261128.4"' in text and "20261128.3" not in text and "def get_version" in text

print("PASS")
