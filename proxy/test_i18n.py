# proxy/test_i18n.py
"""Run: python3 test_i18n.py (plain asserts, prints PASS)."""
import json
import os
import re
import shutil
import subprocess
import tempfile

import state
import stats

HERE = os.path.dirname(os.path.abspath(__file__))
DIACRITICS = set("áčďéěíňóřšťúůýž")
DIACRITICS |= {c.upper() for c in DIACRITICS}

# verdict texts: same keys in both languages
assert set(stats.TEXT_EN) == set(stats.TEXT_CS) and stats.TEXT_EN

# set_lang switches the verdict text and the reported language
state.conns.clear()
state.closed.clear()
state.events.clear()
stats.set_lang("cs")
s = stats.snapshot()
assert s["lang"] == "cs" and s["verdict"]["text"] == stats.TEXT_CS["no_playback"]
stats.set_lang("en")
s = stats.snapshot()
assert s["lang"] == "en" and s["verdict"]["text"] == stats.TEXT_EN["no_playback"]
assert stats.TEXT_EN["no_playback"] != stats.TEXT_CS["no_playback"]

# an invalid language falls back to English
for bad in ("xx", "", None, "CS"):
    stats.set_lang("cs")
    stats.set_lang(bad)
    assert stats.snapshot()["lang"] == "en", bad

# per-connection text follows the language too
state.open_conn(1, "10.0.0.2", "h.example", 80, 100 << 20)  # new connections start lazy
stats.set_lang("cs")
assert stats.snapshot()["conns"][0]["text"] == stats.TEXT_CS["lazy"]
stats.set_lang("en")
assert stats.snapshot()["conns"][0]["text"] == stats.TEXT_EN["lazy"]
state.conns.clear()

# snapshot(lang) and /stats.json?lang= override the configured language for one response
stats.set_lang("cs")
assert stats.snapshot("en")["verdict"]["text"] == stats.TEXT_EN["no_playback"]
assert stats.snapshot("xx")["lang"] == "cs"
assert json.loads(stats.handle("/stats.json?lang=en")[2])["lang"] == "en"
assert json.loads(stats.handle("/stats.json")[2])["lang"] == "cs"
stats.set_lang("en")

# page.html: I18N key sets match, Czech text stays inside the cs block
with open(os.path.join(HERE, "page.html"), encoding="utf-8") as f:
    html = f.read()
lines = html.split("\n")
start = next(i for i, ln in enumerate(lines) if ln.startswith("var I18N"))
cs_start = next(i for i, ln in enumerate(lines) if i > start and ln.startswith("cs: {"))
end = next(i for i, ln in enumerate(lines) if i > cs_start and ln.startswith("};"))
keys = {"en": [], "cs": []}
for i in range(start + 1, end):
    m = re.match(r"\s*(\w+): \"", lines[i])
    if m:
        keys["en" if i < cs_start else "cs"].append(m.group(1))
assert keys["en"] and set(keys["en"]) == set(keys["cs"]), set(keys["en"]) ^ set(keys["cs"])
assert len(keys["en"]) == len(set(keys["en"])) and len(keys["cs"]) == len(set(keys["cs"]))
assert 'lang="en"' in html
for i, ln in enumerate(lines):
    if any(ch in DIACRITICS for ch in ln):
        assert cs_start < i < end, f"Czech text outside the cs block, line {i + 1}: {ln[:60]}"
assert any(any(ch in DIACRITICS for ch in ln) for ln in lines[cs_start:end])
assert len(html.encode("utf-8")) < 12 * 1024

# the page script is valid JavaScript (checked only when node is installed)
if shutil.which("node"):
    found = re.search(r"<script>(.*)</script>", html, re.S)
    assert found, "no script block in page.html"
    script = found.group(1)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tmp:
        tmp.write(script)
    try:
        subprocess.run(["node", "--check", tmp.name], check=True)
    finally:
        os.unlink(tmp.name)
print("PASS")
