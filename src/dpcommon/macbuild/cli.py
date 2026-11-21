"""
dpcommon-macapp: build, sign and run a SwiftPM macOS app without Xcode.

    dpcommon-macapp app [--run]   build + sign (the usual entry point)
    dpcommon-macapp build         compile and assemble the unsigned bundle
    dpcommon-macapp sign          sign an assembled bundle
    dpcommon-macapp verify        check the signature (and min_sdk, if set)
    dpcommon-macapp run [ARGS]    launch the built app

Config comes from [tool.dpcommon.macapp] in the nearest pyproject.toml; see
dpcommon.macbuild.config. Environment: CODESIGN_IDENTITY (same as --sign),
DEVELOPER_DIR (toolchain), ARCHS (space-separated, same as --arch).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

from . import steps
from .config import ConfigError, load_config


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dpcommon-macapp", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def build_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--debug", action="store_true", help="debug configuration (default: release)")
        p.add_argument("--arch", action="append", dest="archs", metavar="ARCH",
                       help="slice to build; repeat for a universal binary")
        p.add_argument("--universal", action="store_true", help="shorthand for --arch arm64 --arch x86_64")
        p.add_argument("--previews", action="store_true",
                       help="compile #Preview blocks (-DPREVIEWS; needs Xcode's toolchain)")

    def sign_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--sign", dest="identity", metavar="IDENTITY",
                       default=os.environ.get("CODESIGN_IDENTITY"),
                       help='"-" for ad-hoc, a SHA-1 hash, or part of an identity name')

    app = sub.add_parser("app", help="build and sign")
    build_flags(app)
    sign_flags(app)
    app.add_argument("--run", action="store_true", help="launch after signing")

    build_flags(sub.add_parser("build", help="compile and assemble the unsigned bundle"))
    sign_flags(sub.add_parser("sign", help="sign the assembled bundle"))
    sub.add_parser("verify", help="verify the signature")
    run = sub.add_parser("run", help="launch the built app")
    run.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the app")
    return parser


def _archs(args, config) -> tuple[str, ...]:
    if args.universal:
        return ("arm64", "x86_64")
    if args.archs:
        return tuple(args.archs)
    if os.environ.get("ARCHS"):
        return tuple(os.environ["ARCHS"].split())
    return config.archs


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config()
        if args.command in ("app", "build"):
            if args.previews and os.environ.get("DEVELOPER_DIR", str(steps.CLT_DIR)) == str(steps.CLT_DIR):
                steps.warn("--previews needs libPreviewsMacros.dylib, which ships only inside Xcode.app.")
                steps.warn("Set DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer if this fails.")
            swift = steps.select_swift()
            binary = steps.compile_binary(
                config, swift, archs=_archs(args, config), debug=args.debug, previews=args.previews
            )
            steps.assemble_bundle(config, binary)
        if args.command in ("app", "sign"):
            steps.sign_bundle(config, steps.resolve_identity(args.identity))
        if args.command == "verify":
            steps.verify_bundle(config)
        if args.command == "run" or (args.command == "app" and args.run):
            steps.run_app(config, getattr(args, "args", []) or [])
        if args.command == "app" and not args.run:
            steps.log(f"Built and signed {config.app_bundle}")
    except (ConfigError, steps.BuildError) as exc:
        print(f"\033[1;31m[dpcommon-macapp]\033[0m {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"\033[1;31m[dpcommon-macapp]\033[0m command failed ({exc.returncode}): "
              f"{' '.join(map(str, exc.cmd))}", file=sys.stderr)
        return exc.returncode or 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
