"""
App config, read from `[tool.dpcommon.macapp]` in the repo's pyproject.toml.

    [tool.dpcommon.macapp]
    package = "app/Composer"               # dir holding Package.swift
    product = "Composer"                   # SwiftPM executable = bundle name
    info_plist = "app/Composer/Composer/Info.plist"
    plist_vars_file = "app/Composer/project.yml"   # optional: fills $(KEY)
    entitlements = "app/Composer/Composer/Composer.entitlements"
    icon = { catalog = "app/Composer/Composer/Assets.xcassets", method = "actool" }
    output = "app/Composer/builds"
    run = "open"                           # "open" (LaunchServices) or "exec"
    archs = ["arm64"]                      # default slices
    min_sdk = 27                           # optional, for `verify`

    [tool.dpcommon.macapp.plist_set]       # optional: keys added after expansion
    ComposerProjectRoot = "{repo_root}"
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ICON_METHODS = ("actool", "iconutil")
RUN_MODES = ("open", "exec")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class MacAppConfig:
    repo_root: Path
    package: Path
    product: str
    info_plist: Path
    entitlements: Path
    output: Path
    icon_catalog: Path | None = None
    icon_method: str = "iconutil"
    plist_vars_file: Path | None = None
    plist_set: dict[str, str] = field(default_factory=dict)
    run: str = "exec"
    archs: tuple[str, ...] = ("arm64",)
    min_sdk: int | None = None

    @property
    def app_bundle(self) -> Path:
        return self.output / f"{self.product}.app"


def find_pyproject(start: Path) -> Path:
    for directory in (start, *start.parents):
        candidate = directory / "pyproject.toml"
        if candidate.is_file():
            return candidate
    raise ConfigError(f"No pyproject.toml found in {start} or any parent directory")


def load_config(start: Path | None = None) -> MacAppConfig:
    pyproject = find_pyproject((start or Path.cwd()).resolve())
    root = pyproject.parent
    data = tomllib.loads(pyproject.read_text())
    try:
        raw = data["tool"]["dpcommon"]["macapp"]
    except KeyError:
        raise ConfigError(f"{pyproject} has no [tool.dpcommon.macapp] table") from None

    def path(key: str, *, required: bool = True) -> Path | None:
        value = raw.get(key)
        if value is None:
            if required:
                raise ConfigError(f"[tool.dpcommon.macapp] needs `{key}`")
            return None
        return root / value

    icon = raw.get("icon") or {}
    icon_method = icon.get("method", "iconutil")
    if icon_method not in ICON_METHODS:
        raise ConfigError(f"icon.method must be one of {ICON_METHODS}, not {icon_method!r}")
    run = raw.get("run", "exec")
    if run not in RUN_MODES:
        raise ConfigError(f"run must be one of {RUN_MODES}, not {run!r}")

    config = MacAppConfig(
        repo_root=root,
        package=path("package"),
        product=raw.get("product") or "",
        info_plist=path("info_plist"),
        entitlements=path("entitlements"),
        output=path("output"),
        icon_catalog=root / icon["catalog"] if icon.get("catalog") else None,
        icon_method=icon_method,
        plist_vars_file=path("plist_vars_file", required=False),
        plist_set={str(k): str(v) for k, v in (raw.get("plist_set") or {}).items()},
        run=run,
        archs=tuple(raw.get("archs") or ("arm64",)),
        min_sdk=raw.get("min_sdk"),
    )
    if not config.product:
        raise ConfigError("[tool.dpcommon.macapp] needs `product`")
    for label, p in (
        ("package", config.package / "Package.swift"),
        ("info_plist", config.info_plist),
        ("entitlements", config.entitlements),
    ):
        if not p.exists():
            raise ConfigError(f"{label}: {p} does not exist")
    return config
