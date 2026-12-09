#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

UNIFIED_MARKER = ".$(git rev-parse --short HEAD)"
GIT_SOURCE_RE = re.compile(r"git\+http[^\s\"'#)]+\.git")
PIN_RE = re.compile(r"#(branch|commit)=[^\s\"'#)]+")
SKIP_DIRS = {".git", "tools", "infra", ".github"}


def log(*a, **kw) -> None:
    print(*a, flush=True, **kw)


def git(args: list[str], cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True
    ).stdout.strip()


def discover_package_dirs(repo: Path) -> list[Path]:
    out = []
    for entry in sorted(repo.iterdir()):
        if not entry.is_dir() or entry.name in SKIP_DIRS:
            continue
        if (entry / "PKGBUILD").exists():
            out.append(entry)
    return out


def is_bump_target(pkgbuild: str) -> bool:
    return UNIFIED_MARKER in pkgbuild and GIT_SOURCE_RE.search(pkgbuild)


def resolve_source(pkgbuild: str) -> tuple[str, str] | None:
    """Return (git_url, current_pin_fragment) for the git source entry."""
    m = GIT_SOURCE_RE.search(pkgbuild)
    if not m:
        return None
    pm = PIN_RE.search(pkgbuild)
    return m.group(0).removeprefix("git+"), (pm.group(0) if pm else "")


def clone_source(workdir: Path, cache: dict[str, Path], url: str) -> Path:
    name = url.rsplit("/", 1)[-1].removesuffix(".git")
    if name in cache:
        return cache[name]
    dest = workdir / name
    git(["clone", "--quiet", url, str(dest)], cwd=workdir)
    cache[name] = dest
    return dest


def apply_pin(text: str, full: str) -> str:
    """Pin a git+http source to an exact commit: replace an existing branch/
    commit fragment, or append #commit=<full> when the source has none."""
    if PIN_RE.search(text):
        return PIN_RE.sub(f"#commit={full}", text, count=1)
    g = GIT_SOURCE_RE.search(text)
    return text[: g.end()] + f"#commit={full}" + text[g.end():]


def sync_srcinfo(pkg_dir, full, newver, old_pin) -> str:
    si_path = pkg_dir / ".SRCINFO"
    si_new, n_si = "", 0
    if si_path.exists():
        si = si_path.read_text(encoding="utf-8")
        if GIT_SOURCE_RE.search(si):
            si = apply_pin(si, full)
        si_new, n_si = re.subn(
            r"(?m)^\tpkgver = \S+", f"\tpkgver = {newver}", si, count=1
        )

    if n_si:
        si_path.write_text(si_new, encoding="utf-8")
    log(
        f"  {pkg_dir.name}: {old_pin or '(no pin)'} -> "
        f"#commit={full}, pkgver={newver}"
    )
    return newver


def get_versions(workdir, cache, url) -> tuple[str, str]:
    clone = clone_source(workdir, cache, url)
    full = git(["rev-parse", "HEAD"], cwd=clone)
    short = git(["rev-parse", "--short", "HEAD"], cwd=clone)
    # Hashes alone don't order: prefix the commit time so pacman and Gitea both see newer builds as newer.
    ts = int(git(["show", "-s", "--format=%ct", "HEAD"], cwd=clone))
    stamp = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y%m%d%H%M%S")
    newver = f".{stamp}.{short}"
    return full, newver


def bump_package(
    pkg_dir: Path, workdir: Path, cache: dict[str, Path]
) -> str | None:
    pb_path = pkg_dir / "PKGBUILD"
    pkgbuild = pb_path.read_text(encoding="utf-8")
    if not is_bump_target(pkgbuild):
        return None

    src = resolve_source(pkgbuild)
    if src is None:
        log(f"  {pkg_dir.name}: no git+http source; skipping")
        return None
    url, old_pin = src

    full, newver = get_versions(workdir, cache, url)

    pkgbuild_new = apply_pin(pkgbuild, full)
    pkgbuild_new, n_pb = re.subn(
        r"(?m)^pkgver=\S+", f"pkgver={newver}", pkgbuild_new, count=1
    )
    if n_pb == 0:
        log(f"  {pkg_dir.name}: no static pkgver= to sync; skipping version")
        return None
    pb_path.write_text(pkgbuild_new, encoding="utf-8")
    newver = sync_srcinfo(pkg_dir, full, newver, old_pin)
    return newver


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True, help="path to the aur-builds checkout")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        log(f"error: repo not found: {repo}", file=sys.stderr)
        return 2

    workdir = Path(tempfile.mkdtemp(prefix="bump-"))

    cache: dict[str, Path] = {}
    bumped: list[str] = []
    for pkg_dir in discover_package_dirs(repo):
        try:
            result = bump_package(pkg_dir, workdir, cache)
            if result:
                bumped.append(f"{pkg_dir.name}={result}")
        except subprocess.CalledProcessError as e:
            err = (e.stderr or e.stdout or "").strip()
            log(f"  error {pkg_dir.name}: {err}", file=sys.stderr)

    log(f"[bump] {len(bumped)} package(s): {', '.join(bumped) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
