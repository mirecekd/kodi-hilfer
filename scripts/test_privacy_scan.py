# scripts/test_privacy_scan.py
"""Checks scripts/privacy_scan.py in a throwaway git repo outside this repo.  Run: python3 scripts/test_privacy_scan.py"""
from __future__ import annotations

import base64
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "privacy_scan.py"
HOME_IP = "192.168." + "192.7"  # assembled so this file itself stays clean
NAS_FILE = ".disk" + "station"
KEY_LIKE = "API_" + "KEY=" + "A1b2C3d4" * 5


def run(repo: Path, mode: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "scripts/privacy_scan.py", mode], cwd=repo, capture_output=True, text=True)


def stage(repo: Path, name: str, content: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "-f", name], cwd=repo, check=True)


def reset(repo: Path) -> None:
    subprocess.run(["git", "rm", "-rf", "--cached", "-q", "--ignore-unmatch", "."], cwd=repo, check=True)
    for item in repo.iterdir():
        if item.name not in (".git", "scripts", ".private-words"):
            shutil.rmtree(item) if item.is_dir() else item.unlink()


def expect(repo: Path, name: str, content: str, refused: bool) -> None:
    reset(repo)
    stage(repo, name, content)
    for mode in ("--staged", "--tree"):
        result = run(repo, mode)
        assert (result.returncode != 0) == refused, f"{mode} {name!r}: rc={result.returncode} {result.stderr}"
        if refused:
            assert HOME_IP not in result.stderr and KEY_LIKE not in result.stderr, "output must not echo the match"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / "scripts").mkdir()
        shutil.copy(SCRIPT, repo / "scripts" / "privacy_scan.py")

        expect(repo, "ok.txt", "hello world\n", refused=False)
        expect(repo, "docs.md", "ssh ssh.example.com 192.168.1.10 203.0.113.10 tls.example.com 10.0.0.0/8 192.168.0.0/16\n", False)
        expect(repo, "author.md", "Miroslav Dvorak - mirecekd@gmail.com\n", refused=False)
        expect(repo, "net.txt", f"host {HOME_IP}\n", refused=True)
        expect(repo, "key.txt", KEY_LIKE + "\n", refused=True)
        expect(repo, "other.md", "mail someone@" + "corp.com\n", refused=True)
        expect(repo, ".env", "A=1\n", refused=True)
        expect(repo, "prod.env", "A=1\n", refused=True)
        expect(repo, "server.pem", "x\n", refused=True)
        expect(repo, "server.key", "x\n", refused=True)
        expect(repo, ".env.example", "A=\n", refused=False)
        expect(repo, "memory-bank/n.md", "x\n", refused=True)
        for name in (NAS_FILE, ".socks", ".hex"):
            expect(repo, name, "x\n", refused=True)
        expect(repo, ".gitignore", f"# .gitignore\n{NAS_FILE}\n", refused=False)
        expect(repo, ".dockerignore", NAS_FILE + "\n", refused=False)
        expect(repo, "notes.txt", NAS_FILE + "\n", refused=True)

        # --staged looks at the index only, --tree only at tracked files
        reset(repo)
        (repo / "untracked.txt").write_text(HOME_IP + "\n", encoding="utf-8")
        assert run(repo, "--staged").returncode == 0 and run(repo, "--tree").returncode == 0
        (repo / ".private-words").write_text("zzz-local-word\n", encoding="utf-8")
        expect(repo, "local.txt", "has zzz-local-word in it\n", refused=True)

    source = SCRIPT.read_text(encoding="utf-8").lower()
    match = re.search(r"WORDS_B64 = \((.*?)\n\)", SCRIPT.read_text(encoding="utf-8"), re.S)
    assert match is not None, "WORDS_B64 block not found"
    words = base64.b64decode("".join(re.findall(r'"([^"]*)"', match.group(1)))).decode().split("\n")
    assert len(words) > 10
    for word in words:
        plain = word.replace("\\", "").lower()
        assert word.lower() not in source and plain not in source, "a word list entry is present in plain text in the script"
    print("PASS")


if __name__ == "__main__":
    main()
