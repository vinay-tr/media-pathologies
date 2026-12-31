"""Command line: list, show, generate, verify."""

import argparse
import json
import shlex
import sys
from pathlib import Path

from . import __version__
from .engine import MediaPathologiesError, ffmpeg_args, find_tool, generate, sidecar_path, verify
from .recipes import RECIPES


def _parser():
    p = argparse.ArgumentParser(
        prog="media-pathologies",
        description="Generate small video files with known defects, each with a JSON sidecar of expected ffprobe facts.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list the fixtures")

    show = sub.add_parser("show", help="print what a fixture is, its trap, and the ffmpeg command behind it")
    show.add_argument("name")

    gen = sub.add_parser("generate", help="write fixtures and sidecars")
    gen.add_argument("names", nargs="*", metavar="name", help="fixtures to build (default: all)")
    gen.add_argument("-o", "--out", default="fixtures", help="output directory (default: fixtures)")
    gen.add_argument("--force", action="store_true", help="overwrite existing files")
    gen.add_argument("--ffmpeg", help="ffmpeg binary (default: $FFMPEG, then PATH)")

    ver = sub.add_parser("verify", help="check files against their sidecars with ffprobe")
    ver.add_argument("path", help="a media file, or a directory of them")
    ver.add_argument("--ffprobe", help="ffprobe binary (default: $FFPROBE, then PATH)")
    ver.add_argument("--json", action="store_true", dest="as_json", help="print results as a JSON array")
    return p


def _list():
    width = max(map(len, RECIPES))
    for r in RECIPES.values():
        print(f"{r.name:<{width}}  {r.summary}")
    return 0


def _show(name):
    if name not in RECIPES:
        raise MediaPathologiesError(f"unknown fixture: {name}. Known: {', '.join(RECIPES)}")
    r = RECIPES[name]
    print(f"{r.name}: {r.summary}\nTrap: {r.trap}\n\n{shlex.join(['ffmpeg', *ffmpeg_args(r, r.file)])}")
    if r.keep is not None:
        print(f"\nThen keep only the first {r.keep:.0%} of the bytes.")
    return 0


def _generate(args):
    for path in generate(args.out, args.names, ffmpeg=args.ffmpeg, force=args.force):
        print(f"{path}  {path.stat().st_size / 1000:.0f} kB")
    return 0


def _verify(args):
    path = Path(args.path)
    if path.is_dir():
        # Sidecars are the list of what should be there, so a deleted media file is noticed.
        media = [p.with_suffix("") for p in sorted(path.glob("*.json")) if p.with_suffix("").suffix]
        if not media:
            raise MediaPathologiesError(f"no sidecars in {path}")
    elif path.exists() or sidecar_path(path).exists():
        media = [path]
    else:
        raise MediaPathologiesError(f"no such file or directory: {path}")
    find_tool("ffprobe", args.ffprobe)
    failed = 0
    results = []
    for m in media:
        problems = verify(m, ffprobe=args.ffprobe)
        failed += bool(problems)
        if args.as_json:
            results.append({"file": m.name, "ok": not problems, "problems": problems})
        else:
            print(f"{'FAIL' if problems else 'ok  '}  {m.name}")
            for problem in problems:
                print(f"      {problem}")
    if args.as_json:
        print(json.dumps(results))
    else:
        print(f"{len(media) - failed}/{len(media)} match their sidecars")
    return 1 if failed else 0


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "list":
            return _list()
        if args.command == "show":
            return _show(args.name)
        if args.command == "generate":
            return _generate(args)
        return _verify(args)
    except MediaPathologiesError as e:
        print(f"media-pathologies: {e}", file=sys.stderr)
        return 2
