"""
Build, bundle, sign, verify and run a SwiftPM macOS app without Xcode.

SwiftPM produces a bare Mach-O executable and nothing else, so the .app is
assembled by hand:

    <output>/<product>.app/Contents/
        Info.plist      <- info_plist, $(KEY) placeholders expanded
        PkgInfo
        MacOS/<product> <- the SwiftPM binary (lipo-merged when universal)
        Resources/      <- compiled asset catalog (actool) or AppIcon.icns (iconutil),
                           plus SwiftPM resource bundles (<package>_<target>.bundle)
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import ConfigError, MacAppConfig

CLT_DIR = Path("/Library/Developer/CommandLineTools")
_PLACEHOLDER = re.compile(r"\$\((\w+)\)")


class BuildError(Exception):
    pass


def log(message: str) -> None:
    print(f"\033[1;34m[dpcommon-macapp]\033[0m {message}", file=sys.stderr)


def warn(message: str) -> None:
    print(f"\033[1;33m[dpcommon-macapp]\033[0m {message}", file=sys.stderr)


def _run(cmd: list[str | Path], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], check=True, **kwargs)


def _output(cmd: list[str | Path], **kwargs) -> str:
    return _run(cmd, capture_output=True, text=True, **kwargs).stdout.strip()


# ---------------------------------------------------------------------------
# Toolchain
# ---------------------------------------------------------------------------


SWIFTUI_MACROS_PLUGIN = "libSwiftUIMacros.dylib"
_PLUGIN_DIRS = (
    "usr/lib/swift/host/plugins",
    "Platforms/MacOSX.platform/Developer/usr/lib/swift/host/plugins",
)


def has_swiftui_macros(developer_dir: Path) -> bool:
    return any((developer_dir / d / SWIFTUI_MACROS_PLUGIN).exists() for d in _PLUGIN_DIRS)


def sdk_uses_swiftui_macros(sdk: Path) -> bool:
    """Whether the SDK's SwiftUI declares macros implemented by the SwiftUIMacros plugin."""
    modules = sdk / "System/Library/Frameworks/SwiftUICore.framework"
    return any(
        'module: "SwiftUIMacros"' in interface.read_text(errors="ignore")
        for interface in modules.glob("**/*-apple-macos.swiftinterface")
    )


def xcode_candidates() -> list[Path]:
    """Developer dirs of installed Xcodes: the xcode-select one first."""
    found: list[Path] = []
    try:
        selected = Path(_output(["xcode-select", "-p"]))
        if str(selected).endswith(".app/Contents/Developer"):  # not the CLT
            found.append(selected)
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    for app in sorted(Path("/Applications").glob("Xcode*.app")):
        developer = app / "Contents/Developer"
        if developer not in found:
            found.append(developer)
    return found


def choose_developer_dir(
    env: dict[str, str],
    clt_dir: Path = CLT_DIR,
    xcodes: list[Path] | None = None,
) -> tuple[str | None, str | None]:
    """
    Return (DEVELOPER_DIR to use, warning to show).

    Defaults to the standalone Command Line Tools, not Xcode: they ship swiftc,
    the macOS SDK and SwiftPM, so an app builds on a Mac with no Xcode.app. An
    explicit DEVELOPER_DIR or SDKROOT is always used as is.

    The exception: since CLT 27.2, the SDK's SwiftUI implements macros such as
    @State in a compiler plugin (libSwiftUIMacros) that ships only in
    Xcode.app, so a SwiftUI app can't build on the CLT alone. When the CLT
    lacks the plugin its SDK needs, use an installed Xcode that has it.
    """
    if env.get("DEVELOPER_DIR"):
        return env["DEVELOPER_DIR"], None
    if not (clt_dir / "usr/bin/swift").exists():
        return None, None  # no CLT: let `swift` on PATH decide
    if env.get("SDKROOT") or has_swiftui_macros(clt_dir) or not sdk_uses_swiftui_macros(clt_dir / "SDKs/MacOSX.sdk"):
        return str(clt_dir), None

    for xcode in xcode_candidates() if xcodes is None else xcodes:
        if has_swiftui_macros(xcode):
            return str(xcode), (
                f"The Command Line Tools lack {SWIFTUI_MACROS_PLUGIN}, which their SDK's SwiftUI "
                f"needs (for @State and other macros); using Xcode at {xcode} instead. "
                f"Set DEVELOPER_DIR={clt_dir} to force the Command Line Tools."
            )
    return str(clt_dir), (
        f"The Command Line Tools lack {SWIFTUI_MACROS_PLUGIN}, which their SDK's SwiftUI needs, "
        "and no installed Xcode has it, so SwiftUI code using @State will fail to compile "
        "(\"cannot find '$name' in scope\"). Install Xcode, or build against an older SDK "
        f"with SDKROOT={clt_dir}/SDKs/MacOSX26.5.sdk if your code allows it."
    )


def select_swift() -> Path:
    """Pick the toolchain (see choose_developer_dir) and check that swift runs."""
    developer_dir, warning = choose_developer_dir(dict(os.environ))
    if warning:
        warn(warning)
    if developer_dir:
        os.environ["DEVELOPER_DIR"] = developer_dir
    if developer_dir and (Path(developer_dir) / "usr/bin/swift").exists():
        swift = Path(developer_dir) / "usr/bin/swift"
    else:
        found = shutil.which("swift")
        if not found:
            raise BuildError("No swift found. Install the Command Line Tools: xcode-select --install")
        swift = Path(found)

    result = subprocess.run([str(swift), "--version"], capture_output=True, text=True)
    if result.returncode != 0:
        if "license" in (result.stdout + result.stderr):
            raise BuildError(
                f"The toolchain at {swift} needs the Xcode license accepted.\n"
                "  Run: sudo xcodebuild -license accept\n"
                "  Or use the Command Line Tools instead: xcode-select --install"
            )
        raise BuildError(f"swift is not usable:\n{result.stdout}{result.stderr}")
    log(f"Toolchain: {result.stdout.splitlines()[0]}")
    log(f"DEVELOPER_DIR={developer_dir or '<default>'}")
    return swift


# ---------------------------------------------------------------------------
# Compile
# ---------------------------------------------------------------------------


def compile_binary(
    config: MacAppConfig,
    swift: Path,
    *,
    archs: tuple[str, ...],
    debug: bool = False,
    previews: bool = False,
) -> Path:
    """
    Build one slice per architecture and merge them with lipo.

    One --arch per invocation on purpose: passing --arch twice hands the build
    to xcbuild, which ships only inside Xcode.app. The output directory comes
    from --show-bin-path because it differs by build system (Swift 6.4's
    swift-build backend shares one directory across architectures), so each
    slice is copied out before the next one builds.
    """
    configuration = "debug" if debug else "release"
    slice_dir = config.package / ".build" / "slices"
    shutil.rmtree(slice_dir, ignore_errors=True)
    slice_dir.mkdir(parents=True)

    slices: list[Path] = []
    for arch in archs:
        flags = ["-c", configuration, "--arch", arch]
        if previews:
            flags += ["-Xswiftc", "-DPREVIEWS"]
        log(f"Building {config.product} ({configuration}, {arch})")
        _run([swift, "build", *flags], cwd=config.package)
        bin_dir = Path(_output([swift, "build", *flags, "--show-bin-path"], cwd=config.package))
        built = bin_dir / config.product
        if not os.access(built, os.X_OK):
            raise BuildError(f"swift build did not produce {built}")
        target = slice_dir / f"{config.product}-{arch}"
        shutil.copy2(built, target)
        slices.append(target)
        _collect_resource_bundles(bin_dir, slice_dir)

    if len(slices) == 1:
        return slices[0]
    merged = slice_dir / config.product
    log(f"Merging {len(slices)} architecture slices with lipo")
    _run(["lipo", "-create", "-output", merged, *slices])
    return merged


# ---------------------------------------------------------------------------
# Bundle
# ---------------------------------------------------------------------------


RESOURCE_BUNDLES = "resource-bundles"


def _collect_resource_bundles(bin_dir: Path, slice_dir: Path) -> None:
    """
    Keep the SwiftPM resource bundles (one per target with resources, such
    as DPUI's fonts) beside the slices, for assemble_bundle to copy into
    Contents/Resources. They hold no code, so one architecture's copy does.
    """
    out = slice_dir / RESOURCE_BUNDLES
    for bundle in sorted(bin_dir.glob("*.bundle")):
        if bundle.is_dir() and not (out / bundle.name).exists():
            shutil.copytree(bundle, out / bundle.name, symlinks=True)


def _plist_vars(config: MacAppConfig, keys: set[str]) -> dict[str, str]:
    values = {
        "DEVELOPMENT_LANGUAGE": "en",
        "EXECUTABLE_NAME": config.product,
        "PRODUCT_NAME": config.product,
    }
    source = config.plist_vars_file.read_text() if config.plist_vars_file else ""
    for key in keys:
        match = re.search(rf'^\s*{key}:\s*"?([^"\n]*?)"?\s*$', source, re.MULTILINE)
        if match:
            values[key] = match.group(1)
    missing = keys - values.keys()
    if missing:
        where = config.plist_vars_file or "plist_vars_file (not set)"
        raise ConfigError(f"Info.plist placeholders not found in {where}: {sorted(missing)}")
    return values


def render_info_plist(config: MacAppConfig) -> dict:
    template = config.info_plist.read_text()
    values = _plist_vars(config, set(_PLACEHOLDER.findall(template)))
    expanded = _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)
    try:
        info = plistlib.loads(expanded.encode())
    except Exception as exc:
        raise BuildError(f"{config.info_plist} is not a valid plist: {exc}") from exc
    for key, value in config.plist_set.items():
        info[key] = value.format(repo_root=config.repo_root)
    return info


def _compile_catalog_actool(config: MacAppConfig, resources: Path, info: dict) -> dict:
    target = info.get("LSMinimumSystemVersion")
    if not target:
        raise BuildError("actool needs LSMinimumSystemVersion in Info.plist")
    with tempfile.TemporaryDirectory() as tmp:
        partial = Path(tmp) / "partial.plist"
        _run(
            [
                "actool", config.icon_catalog,
                "--compile", resources,
                "--platform", "macosx",
                "--minimum-deployment-target", target,
                "--app-icon", "AppIcon",
                "--output-partial-info-plist", partial,
                "--output-format", "human-readable-text",
            ],
            stdout=subprocess.DEVNULL,
        )
        # CFBundleIconFile / CFBundleIconName, folded into the real Info.plist
        return plistlib.loads(partial.read_bytes())


def _render_icns_iconutil(config: MacAppConfig, resources: Path) -> dict:
    """
    actool-free icon: copy the catalog's mac AppIcon images into an .iconset
    and render AppIcon.icns. The mapping is read from Contents.json, so adding
    an icon size stays a one-file change.
    """
    iconset_src = config.icon_catalog / "AppIcon.appiconset"
    contents = iconset_src / "Contents.json"
    if not contents.exists():
        warn(f"No AppIcon set at {contents}; the bundle gets the generic icon")
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / f"{config.product}.iconset"
        iconset.mkdir()
        for image in json.loads(contents.read_text()).get("images", []):
            # iconutil rejects members it doesn't know, such as iOS sizes
            if image.get("idiom") != "mac" or not image.get("filename"):
                continue
            edge = image["size"].split("x")[0]
            suffix = "@2x" if image.get("scale") == "2x" else ""
            shutil.copy2(iconset_src / image["filename"], iconset / f"icon_{edge}x{edge}{suffix}.png")
        count = len(list(iconset.glob("*.png")))
        if count == 0:
            warn("The AppIcon set has no mac images; skipping the icon")
            return {}
        log(f"Rendering AppIcon.icns from {count} images")
        _run(["iconutil", "--convert", "icns", "--output", resources / "AppIcon.icns", iconset])
    return {"CFBundleIconFile": "AppIcon"}


def assemble_bundle(config: MacAppConfig, binary: Path) -> Path:
    app = config.app_bundle
    contents = app / "Contents"
    resources = contents / "Resources"
    log(f"Assembling {app}")
    shutil.rmtree(app, ignore_errors=True)
    (contents / "MacOS").mkdir(parents=True)
    resources.mkdir()
    shutil.copy2(binary, contents / "MacOS" / config.product)
    for bundle in sorted((binary.parent / RESOURCE_BUNDLES).glob("*.bundle")):
        log(f"Copying resources {bundle.name}")
        shutil.copytree(bundle, resources / bundle.name, symlinks=True)
    (contents / "PkgInfo").write_text("APPL????")

    info = render_info_plist(config)
    if config.icon_catalog:
        if config.icon_method == "actool":
            info.update(_compile_catalog_actool(config, resources, info))
        else:
            info.update(_render_icns_iconutil(config, resources))
    with (contents / "Info.plist").open("wb") as f:
        plistlib.dump(info, f)

    # Touch the bundle so Finder and LaunchServices drop a stale cached
    # icon/version for the same path.
    os.utime(app)
    archs = _output(["lipo", "-archs", contents / "MacOS" / config.product])
    log(f"Built {app.name} ({archs})")
    return app


# ---------------------------------------------------------------------------
# Sign and verify
# ---------------------------------------------------------------------------


def resolve_identity(requested: str | None) -> str:
    """
    Resolve a signing identity to a SHA-1 hash, never a name: several certs can
    share a name, and codesign refuses an ambiguous one.

    requested: "-" for ad-hoc, a hash, or part of an identity's name. Unset:
    a Developer ID identity, then Apple Development, then ad-hoc.
    """
    if requested == "-":
        return "-"
    listing = [
        line for line in _output(["security", "find-identity", "-v", "-p", "codesigning"]).splitlines()
        if '"' in line and "REVOKED" not in line
    ]

    def find(needle: str) -> str | None:
        for line in listing:
            if needle in line:
                return line.split()[1]
        return None

    if requested:
        if re.fullmatch(r"[0-9A-Fa-f]{40}", requested):
            return requested
        found = find(requested)
        if not found:
            raise BuildError(f"No valid signing identity matches {requested!r}")
        return found
    found = find("Developer ID Application") or find("Apple Development")
    if found:
        return found
    warn("No signing identity found; signing ad-hoc. Fine locally, won't run on another Mac.")
    return "-"


def sign_bundle(config: MacAppConfig, identity: str) -> None:
    """
    Two-step sign: the executable, then the bundle seal. The bundle has no
    nested frameworks or helpers, so nothing needs the inside-out walk.
    --options runtime is the hardened runtime (a codesign flag, not an
    entitlement).
    """
    app = config.app_bundle
    if not app.is_dir():
        raise BuildError(f"No bundle at {app}; build it first")
    with (app / "Contents" / "Info.plist").open("rb") as f:
        bundle_id = plistlib.load(f)["CFBundleIdentifier"]

    # A secure timestamp needs Apple's TSA over the network, and an ad-hoc
    # signature can never be notarized, so skip it there and stay offline.
    timestamp = "--timestamp=none" if identity == "-" else "--timestamp"
    log(f"Signing as {identity if identity != '-' else 'ad-hoc'}")
    for target in (app / "Contents" / "MacOS" / config.product, app):
        _run([
            "codesign", "--force", "--sign", identity,
            "--options", "runtime",
            "--entitlements", config.entitlements,
            "--identifier", bundle_id,
            timestamp,
            target,
        ])
    _run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])

    # Gatekeeper only accepts a Developer ID signature; ad-hoc builds launch
    # fine on this Mac but fail here by design.
    if subprocess.run(["spctl", "--assess", "--type", "execute", str(app)], capture_output=True).returncode == 0:
        log("Gatekeeper: accepted")
    else:
        warn("Gatekeeper: rejected (expected for an ad-hoc or Apple Development signature)")


def verify_bundle(config: MacAppConfig) -> None:
    app = config.app_bundle
    if not app.is_dir():
        raise BuildError(f"No bundle at {app}; build it first")
    if config.min_sdk is not None:
        sdk = _output(["xcrun", "--sdk", "macosx", "--show-sdk-version"])
        log(f"Active macOS SDK: {sdk}")
        if int(sdk.split(".")[0]) < config.min_sdk:
            raise BuildError(f"SDK {config.min_sdk} or newer is required (found {sdk})")
    _run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])
    details = subprocess.run(
        ["codesign", "-dv", "--verbose=4", str(app)], capture_output=True, text=True
    ).stderr
    for line in details.splitlines():
        if line.startswith(("Identifier=", "TeamIdentifier=", "Runtime Version=")):
            log(line)
    log(f"{app.name} verified")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def run_app(config: MacAppConfig, args: list[str]) -> None:
    app = config.app_bundle
    binary = app / "Contents" / "MacOS" / config.product
    if not os.access(binary, os.X_OK):
        raise BuildError(f"No built app at {app}; build it first")
    if config.run == "open":
        # -n forces this bundle: without it LaunchServices can hand the launch
        # to another copy with the same bundle id, such as one in /Applications.
        log(f"Opening {app}")
        _run(["open", "-n", app, *(["--args", *args] if args else [])])
    else:
        # Exec the binary so print()/NSLog stay in this terminal; `open` would
        # hand the process to launchd and swallow its output.
        log(f"Launching {config.product} (Ctrl-C to quit)")
        os.execv(binary, [str(binary), *args])
