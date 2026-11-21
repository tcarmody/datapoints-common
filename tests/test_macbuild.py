import plistlib
from types import SimpleNamespace

import pytest

from dpcommon.macbuild import steps
from dpcommon.macbuild.config import ConfigError, load_config

PLIST_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>$(EXECUTABLE_NAME)</string>
  <key>CFBundleIdentifier</key><string>$(PRODUCT_BUNDLE_IDENTIFIER)</string>
  <key>CFBundleShortVersionString</key><string>$(MARKETING_VERSION)</string>
  <key>LSMinimumSystemVersion</key><string>$(MACOSX_DEPLOYMENT_TARGET)</string>
  <key>CFBundleDevelopmentRegion</key><string>$(DEVELOPMENT_LANGUAGE)</string>
</dict></plist>
"""

PROJECT_YML = """\
targets:
  Demo:
    settings:
      PRODUCT_BUNDLE_IDENTIFIER: com.example.Demo
      MARKETING_VERSION: "1.4"
      MACOSX_DEPLOYMENT_TARGET: "26.0"
"""


def _repo(tmp_path, *, macapp: str, plist: str = PLIST_TEMPLATE, yml: str | None = PROJECT_YML):
    (tmp_path / "app").mkdir()
    (tmp_path / "app/Package.swift").write_text("// swift-tools-version:6.0\n")
    (tmp_path / "app/Info.plist").write_text(plist)
    (tmp_path / "app/Demo.entitlements").write_text("<plist><dict/></plist>")
    if yml is not None:
        (tmp_path / "app/project.yml").write_text(yml)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0"\n\n[tool.dpcommon.macapp]\n' + macapp
    )
    return tmp_path


BASE = """\
package = "app"
product = "Demo"
info_plist = "app/Info.plist"
entitlements = "app/Demo.entitlements"
output = "app/builds"
"""


def test_config_defaults_and_bundle_path(tmp_path):
    config = load_config(_repo(tmp_path, macapp=BASE + 'plist_vars_file = "app/project.yml"\n'))
    assert config.app_bundle == tmp_path / "app/builds/Demo.app"
    assert (config.run, config.icon_method, config.archs) == ("exec", "iconutil", ("arm64",))


def test_config_found_from_subdirectory(tmp_path):
    _repo(tmp_path, macapp=BASE)
    assert load_config(tmp_path / "app").product == "Demo"


def test_config_rejects_unknown_run_mode(tmp_path):
    with pytest.raises(ConfigError, match="run must be"):
        load_config(_repo(tmp_path, macapp=BASE + 'run = "launchd"\n'))


def test_config_requires_existing_paths(tmp_path):
    repo = _repo(tmp_path, macapp=BASE)
    (repo / "app/Demo.entitlements").unlink()
    with pytest.raises(ConfigError, match="entitlements"):
        load_config(repo)


def test_plist_placeholders_and_extra_keys(tmp_path):
    macapp = BASE + (
        'plist_vars_file = "app/project.yml"\n\n'
        "[tool.dpcommon.macapp.plist_set]\n"
        'DemoProjectRoot = "{repo_root}"\n'
    )
    info = steps.render_info_plist(load_config(_repo(tmp_path, macapp=macapp)))
    assert info["CFBundleExecutable"] == "Demo"
    assert info["CFBundleIdentifier"] == "com.example.Demo"
    assert info["CFBundleShortVersionString"] == "1.4"
    assert info["LSMinimumSystemVersion"] == "26.0"
    assert info["CFBundleDevelopmentRegion"] == "en"
    assert info["DemoProjectRoot"] == str(tmp_path)


def test_plist_missing_placeholder_value(tmp_path):
    config = load_config(_repo(tmp_path, macapp=BASE, yml=None))
    with pytest.raises(ConfigError, match="MARKETING_VERSION"):
        steps.render_info_plist(config)


def test_static_plist_needs_no_vars_file(tmp_path):
    static = plistlib.dumps({"CFBundleIdentifier": "com.example.Static"}).decode()
    config = load_config(_repo(tmp_path, macapp=BASE, plist=static, yml=None))
    assert steps.render_info_plist(config) == {"CFBundleIdentifier": "com.example.Static"}


IDENTITIES = """\
  1) AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA "Apple Development: dev@example.com (TEAM1)"
  2) BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB "Developer ID Application: Example (TEAM1)"
  3) CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC "Apple Development: old@example.com (TEAM1)" (CSSMERR_TP_CERT_REVOKED) REVOKED
     3 valid identities found
"""


@pytest.fixture
def identities(monkeypatch):
    def fake(listing):
        monkeypatch.setattr(steps, "_output", lambda cmd, **kw: listing)

    return fake


def test_identity_prefers_developer_id(identities):
    identities(IDENTITIES)
    assert steps.resolve_identity(None) == "B" * 40


def test_identity_by_name_resolves_to_hash(identities):
    identities(IDENTITIES)
    assert steps.resolve_identity("dev@example.com") == "A" * 40


def test_identity_skips_revoked(identities):
    identities(IDENTITIES)
    with pytest.raises(steps.BuildError):
        steps.resolve_identity("old@example.com")


def test_identity_hash_and_adhoc_pass_through(identities):
    identities("")
    assert steps.resolve_identity("-") == "-"
    assert steps.resolve_identity("D" * 40) == "D" * 40


def test_identity_falls_back_to_adhoc(identities):
    identities("     0 valid identities found\n")
    assert steps.resolve_identity(None) == "-"


def test_compile_builds_one_slice_per_arch(tmp_path, monkeypatch):
    config = load_config(_repo(tmp_path, macapp=BASE))
    bin_dir = tmp_path / "out"
    bin_dir.mkdir()
    calls = []

    def fake_run(cmd, **kw):
        calls.append([str(c) for c in cmd])
        if cmd[0] == "lipo":
            (tmp_path / "app/.build/slices/Demo").write_text("fat")
        return SimpleNamespace(stdout="")

    def fake_output(cmd, **kw):
        # Same directory for every arch, as with Swift 6.4's swift-build backend
        binary = bin_dir / "Demo"
        binary.write_text(f"slice for {cmd[cmd.index('--arch') + 1]}")
        binary.chmod(0o755)
        return str(bin_dir)

    monkeypatch.setattr(steps, "_run", fake_run)
    monkeypatch.setattr(steps, "_output", fake_output)
    merged = steps.compile_binary(config, tmp_path / "swift", archs=("arm64", "x86_64"))

    builds = [c for c in calls if c[1] == "build"]
    assert [b[b.index("--arch") + 1] for b in builds] == ["arm64", "x86_64"]
    assert all(b.count("--arch") == 1 for b in builds)
    slices = tmp_path / "app/.build/slices"
    assert (slices / "Demo-arm64").read_text() == "slice for arm64"
    assert (slices / "Demo-x86_64").read_text() == "slice for x86_64"
    assert merged == slices / "Demo"
    assert calls[-1][:3] == ["lipo", "-create", "-output"]
