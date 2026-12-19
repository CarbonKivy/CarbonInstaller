"""Metadata schema and bundle discovery for CarbonInstaller.

Matches the ``metadata.toml`` produced by ``ksproject windows build --format payload``.
"""

from __future__ import annotations

import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

try:
    from root import ROOT
except ImportError:
    ROOT = str(Path(__file__).resolve().parent.parent)

_PERCENT_VAR_RE = re.compile(r"%([^%]+)%")


def expand_win_vars(value: str) -> str:
    """Expand ``%VAR%`` placeholders using the process environment."""
    env_ci = {k.upper(): v for k, v in os.environ.items()}

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in os.environ:
            return os.environ[key]
        return env_ci.get(key.upper(), match.group(0))

    return _PERCENT_VAR_RE.sub(_replace, value)


def format_size(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


@dataclass(frozen=True)
class RegistryKeySpec:
    root: str = "HKCU"
    key: str = ""
    value_name: str = ""
    value_type: str = "REG_SZ"
    value_data: str = ""


@dataclass(frozen=True)
class AppInfo:
    name: str
    version: str = "1.0.0"
    description: str = ""
    author: str = ""
    entrypoint: str = ""


@dataclass(frozen=True)
class EnvironmentInfo:
    python_version: str = "3.13.5"
    architecture: str = "amd64"
    include_tkinter: bool = False


@dataclass(frozen=True)
class InstallerSettings:
    install_dir: str = "%LOCALAPPDATA%\\Programs\\App"
    extract_dir: str = "."
    create_desktop_shortcut: bool = True
    create_start_menu_shortcut: bool = True
    privacy_agreement_required: bool = False
    license_file: str = "LICENSE.txt"
    privacy_file: str = ""
    terms_file: str = ""
    require_admin: bool = False
    payload_file: str = "payload.zip"
    icon_file: str = ""
    launcher_exe: str = ""
    registry_keys: tuple[RegistryKeySpec, ...] = field(default_factory=tuple)


@dataclass
class InstallerBundle:
    """Resolved bundle ready to inspect and install."""

    bundle_dir: Path
    metadata_path: Path
    payload_path: Path
    app: AppInfo
    environment: EnvironmentInfo
    installer: InstallerSettings
    license_path: Path | None = None
    privacy_path: Path | None = None
    terms_path: Path | None = None
    icon_path: Path | None = None
    launcher_path: Path | None = None
    uninstall_path: Path | None = None

    @property
    def default_install_dir(self) -> str:
        expanded = expand_win_vars(self.installer.install_dir)
        # On non-Windows or missing %PROGRAMFILES%, keep a safe normalized string.
        return expanded.replace("/", os.sep).replace("\\", os.sep)

    @property
    def payload_exists(self) -> bool:
        return self.payload_path.is_file()

    @property
    def payload_size_bytes(self) -> int:
        try:
            return self.payload_path.stat().st_size
        except OSError:
            return 0

    @property
    def payload_size_display(self) -> str:
        return format_size(self.payload_size_bytes) if self.payload_exists else "Missing"

    @property
    def needs_license_screen(self) -> bool:
        return (
            self.installer.privacy_agreement_required
            or any(
                p is not None and p.is_file()
                for p in (self.license_path, self.privacy_path, self.terms_path)
            )
        )

    def read_license_text(self) -> str:
        if self.license_path is not None and self.license_path.is_file():
            try:
                return self.license_path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return f"Could not read license file: {exc}"
        return (
            f"End User License Agreement for {self.app.name} ({self.app.version}).\n\n"
            "No separate license file was bundled with this installer package."
        )

    def read_agreements(self) -> list[tuple[str, str]]:
        """Return ordered ``(title, text)`` entries for bundled legal documents."""
        docs: list[tuple[str, str]] = []
        for title, path in (
            ("License", self.license_path),
            ("Privacy Policy", self.privacy_path),
            ("Terms", self.terms_path),
        ):
            if path is not None and path.is_file():
                try:
                    content = path.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    content = f"Could not read {title.lower()} file: {exc}"
                docs.append((title, content))
        if not docs and self.installer.privacy_agreement_required:
            docs.append(("License", self.read_license_text()))
        return docs


class MetadataError(Exception):
    pass


def _resolve_optional_file(bundle_dir: Path, candidates: list[str]) -> Path | None:
    for rel in candidates:
        if not rel:
            continue
        p = Path(rel)
        candidate = p if p.is_absolute() else bundle_dir / p
        if candidate.is_file():
            return candidate
    return None


def load_bundle(
    metadata_path: Path, payload_override: Path | None = None
) -> InstallerBundle:
    """Parse ``metadata.toml`` and resolve all companion bundle files."""
    metadata_path = Path(metadata_path).resolve()
    if not metadata_path.is_file():
        raise MetadataError(f"metadata.toml not found at: {metadata_path}")

    try:
        with metadata_path.open("rb") as f:
            raw = tomllib.load(f)
    except Exception as exc:
        raise MetadataError(f"Failed to parse {metadata_path.name}: {exc}") from exc

    app_raw = raw.get("app")
    if not isinstance(app_raw, dict) or not app_raw.get("name"):
        raise MetadataError("metadata.toml is missing required [app].name")

    env_raw = raw.get("environment") if isinstance(raw.get("environment"), dict) else {}
    inst_raw = raw.get("installer") if isinstance(raw.get("installer"), dict) else {}

    app_name = str(app_raw["name"]).strip()
    entrypoint = str(
        app_raw.get("entrypoint")
        or re.sub(r"[-. ]", "_", app_name).lower().strip()
    )
    app = AppInfo(
        name=app_name,
        version=str(app_raw.get("version", "1.0.0")),
        description=str(app_raw.get("description", "")),
        author=str(app_raw.get("author", "")),
        entrypoint=entrypoint,
    )

    environment = EnvironmentInfo(
        python_version=str(env_raw.get("python_version", "3.13.5")),
        architecture=str(env_raw.get("architecture", "amd64")),
        include_tkinter=bool(env_raw.get("include_tkinter", False)),
    )

    reg_specs: list[RegistryKeySpec] = []
    for entry in inst_raw.get("registry_keys", []) or []:
        if not isinstance(entry, dict) or not entry.get("key"):
            continue
        reg_specs.append(
            RegistryKeySpec(
                root=str(entry.get("root", "HKCU")).upper(),
                key=str(entry["key"]),
                value_name=str(entry.get("value_name", "")),
                value_type=str(entry.get("value_type", "REG_SZ")).upper(),
                value_data=str(entry.get("value_data", "")),
            )
        )

    default_dir = (
        f"%PROGRAMFILES%\\{entrypoint}"
        if bool(inst_raw.get("require_admin", False))
        else f"%LOCALAPPDATA%\\Programs\\{entrypoint}"
    )

    installer = InstallerSettings(
        install_dir=str(inst_raw.get("install_dir", default_dir)),
        extract_dir=str(inst_raw.get("extract_dir", ".")),
        create_desktop_shortcut=bool(inst_raw.get("create_desktop_shortcut", True)),
        create_start_menu_shortcut=bool(
            inst_raw.get("create_start_menu_shortcut", True)
        ),
        privacy_agreement_required=bool(
            inst_raw.get("privacy_agreement_required", False)
        ),
        license_file=str(inst_raw.get("license_file", "LICENSE.txt")),
        privacy_file=str(inst_raw.get("privacy_file", "")),
        terms_file=str(inst_raw.get("terms_file", "")),
        require_admin=bool(inst_raw.get("require_admin", False)),
        payload_file=str(inst_raw.get("payload_file", "payload.zip")),
        icon_file=str(inst_raw.get("icon_file", "")),
        launcher_exe=str(inst_raw.get("launcher_exe", "")),
        registry_keys=tuple(reg_specs),
    )

    bundle_dir = metadata_path.parent
    payload_path = (
        Path(payload_override).resolve()
        if payload_override is not None
        else (
            Path(installer.payload_file)
            if Path(installer.payload_file).is_absolute()
            else bundle_dir / installer.payload_file
        )
    )

    license_path = _resolve_optional_file(
        bundle_dir,
        [installer.license_file, "LICENSE.txt", "LICENSE", "LICENSE.md", "LICENSE.rst"],
    )
    privacy_path = _resolve_optional_file(
        bundle_dir,
        [
            installer.privacy_file,
            "PRIVACY.txt",
            "PRIVACY",
            "PRIVACY.md",
            "PRIVACY.rst",
            "PRIVACY_POLICY.txt",
            "PRIVACY_POLICY.md",
            "PRIVACY_POLICY",
        ],
    )
    terms_path = _resolve_optional_file(
        bundle_dir,
        [
            installer.terms_file,
            "TERMS.txt",
            "TERMS",
            "TERMS.md",
            "TERMS.rst",
            "TERMS_OF_SERVICE.txt",
            "TERMS_OF_SERVICE.md",
            "TERMS_OF_SERVICE",
            "EULA.txt",
            "EULA",
            "EULA.md",
        ],
    )
    icon_path = _resolve_optional_file(
        bundle_dir, [installer.icon_file, "icon.ico", "icon.png"]
    )
    launcher_path = _resolve_optional_file(
        bundle_dir,
        [installer.launcher_exe, f"{app.name}.exe", f"{app.entrypoint}.exe"],
    )
    uninstall_path = _resolve_optional_file(bundle_dir, ["uninstall.exe"])

    return InstallerBundle(
        bundle_dir=bundle_dir,
        metadata_path=metadata_path,
        payload_path=payload_path,
        app=app,
        environment=environment,
        installer=installer,
        license_path=license_path,
        privacy_path=privacy_path,
        terms_path=terms_path,
        icon_path=icon_path,
        launcher_path=launcher_path,
        uninstall_path=uninstall_path,
    )


def discover_bundle(
    explicit_metadata: Path | None = None,
    explicit_payload: Path | None = None,
    bundle_dir: Path | None = None,
    search_dirs: list[Path] | None = None,
) -> InstallerBundle | None:
    """Locate and load an installer bundle using explicit args or standard paths."""
    if explicit_metadata is not None:
        return load_bundle(explicit_metadata, payload_override=explicit_payload)

    if bundle_dir is not None:
        meta = Path(bundle_dir) / "metadata.toml"
        return load_bundle(meta, payload_override=explicit_payload)

    candidates = (
        search_dirs
        if search_dirs is not None
        else [
            Path(sys.executable).resolve().parent,
            Path(ROOT) / "data",
            Path.cwd(),
        ]
    )

    for directory in candidates:
        meta = Path(directory) / "metadata.toml"
        if meta.is_file():
            return load_bundle(meta, payload_override=explicit_payload)

    return None


def parse_installer_args(argv: list[str] | None = None):
    """Parse CarbonInstaller CLI arguments without interfering with Kivy."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="carboninstaller",
        description="Install a ksproject Windows payload bundle.",
    )
    parser.add_argument(
        "bundle",
        nargs="?",
        default=None,
        help="Optional bundle directory containing metadata.toml and payload.zip",
    )
    parser.add_argument(
        "--metadata",
        type=Path,
        default=None,
        help="Explicit path to metadata.toml",
    )
    parser.add_argument(
        "--payload",
        type=Path,
        default=None,
        help="Explicit path to payload.zip",
    )
    parser.add_argument(
        "--bundle-dir",
        type=Path,
        default=None,
        help="Explicit directory containing metadata.toml and payload.zip",
    )
    ns, _ = parser.parse_known_args(argv)
    if ns.bundle_dir is None and ns.bundle is not None:
        ns.bundle_dir = Path(ns.bundle)
    return ns

