"""Unit tests for CarbonInstaller metadata loading, extraction, and safety guards."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from carboninstaller.libs.installer_engine import (
    InstallCancelledError,
    InstallError,
    InstallOptions,
    launch_installed_app,
    run_install,
)
from carboninstaller.libs.metadata import (
    MetadataError,
    discover_bundle,
    expand_win_vars,
    load_bundle,
    parse_installer_args,
)


def _write_sample_bundle(
    bundle_dir: Path,
    *,
    extract_dir: str = "env",
    with_license: bool = True,
    with_launcher: bool = True,
    unsafe_member: str | None = None,
) -> tuple[Path, Path]:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    metadata = bundle_dir / "metadata.toml"
    metadata.write_text(
        f"""[app]
name = "DemoApp"
version = "2.1.0"
description = "Sample desktop app"
author = "KivySchool"
entrypoint = "demo_app"

[environment]
python_version = "3.13.5"
architecture = "amd64"
include_tkinter = false

[installer]
install_dir = "%LOCALAPPDATA%\\\\Programs\\\\demo_app"
extract_dir = "{extract_dir}"
create_desktop_shortcut = false
create_start_menu_shortcut = false
privacy_agreement_required = {"true" if with_license else "false"}
license_file = "LICENSE.txt"
require_admin = false

[[installer.registry_keys]]
root = "HKCU"
key = "Software\\\\demo_app"
value_name = "InstallPath"
value_type = "REG_SZ"
value_data = "{{install_dir}}"
""",
        encoding="utf-8",
    )

    payload = bundle_dir / "payload.zip"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Lib/site-packages/demo_app/__init__.py", "")
        zf.writestr("Lib/site-packages/demo_app/__main__.py", "print('hello')\n")
        if unsafe_member is not None:
            zf.writestr(unsafe_member, "evil")

    if with_license:
        (bundle_dir / "LICENSE.txt").write_text("MIT License\n", encoding="utf-8")
    if with_launcher:
        (bundle_dir / "DemoApp.exe").write_bytes(b"MZ-stub")
    (bundle_dir / "icon.ico").write_bytes(b"ICO-stub")
    return metadata, payload


class TestCarbonInstallerCore(unittest.TestCase):
    def test_expand_win_vars(self) -> None:
        with mock.patch.dict(os.environ, {"CUSTOM_ROOT": r"C:\Apps"}, clear=False):
            self.assertEqual(
                expand_win_vars(r"%CUSTOM_ROOT%\Demo"), r"C:\Apps\Demo"
            )
            self.assertEqual(
                expand_win_vars(r"%custom_root%\Demo"), r"C:\Apps\Demo"
            )

    def test_parse_installer_args(self) -> None:
        args = parse_installer_args(
            ["--metadata", "a/metadata.toml", "--payload", "b/payload.zip"]
        )
        self.assertEqual(args.metadata, Path("a/metadata.toml"))
        self.assertEqual(args.payload, Path("b/payload.zip"))

        pos = parse_installer_args(["some/bundle"])
        self.assertEqual(pos.bundle_dir, Path("some/bundle"))

    def test_load_and_discover_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            meta, payload = _write_sample_bundle(bundle_dir)
            bundle = discover_bundle(search_dirs=[Path(tmp) / "empty", bundle_dir])
            self.assertIsNotNone(bundle)
            assert bundle is not None
            self.assertEqual(bundle.metadata_path, meta.resolve())
            self.assertEqual(bundle.payload_path, payload.resolve())
            self.assertEqual(bundle.app.name, "DemoApp")
            self.assertEqual(bundle.app.version, "2.1.0")
            self.assertEqual(bundle.environment.python_version, "3.13.5")
            self.assertTrue(bundle.needs_license_screen)
            self.assertIn("MIT License", bundle.read_license_text())
            self.assertIsNotNone(bundle.launcher_path)
            self.assertIsNotNone(bundle.icon_path)

    def test_load_bundle_falls_back_to_bare_license(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            meta, _ = _write_sample_bundle(bundle_dir, with_license=False)
            (bundle_dir / "LICENSE").write_text("BSD-3-Clause\n", encoding="utf-8")
            bundle = load_bundle(meta)
            self.assertEqual(bundle.license_path, (bundle_dir / "LICENSE").resolve())
            self.assertTrue(bundle.needs_license_screen)
            self.assertIn("BSD-3-Clause", bundle.read_license_text())

    def test_load_bundle_privacy_and_terms_agreements(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            meta, _ = _write_sample_bundle(bundle_dir, with_license=False)
            (bundle_dir / "PRIVACY.md").write_text("Privacy body\n", encoding="utf-8")
            (bundle_dir / "TERMS").write_text("Terms body\n", encoding="utf-8")
            bundle = load_bundle(meta)
            self.assertTrue(bundle.needs_license_screen)
            agreements = bundle.read_agreements()
            self.assertEqual([title for title, _ in agreements], ["Privacy Policy", "Terms"])
            self.assertIn("Privacy body", agreements[0][1])
            self.assertIn("Terms body", agreements[1][1])

    def test_load_bundle_missing_name_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "metadata.toml"
            meta.write_text("[app]\nversion = '1.0'\n", encoding="utf-8")
            with self.assertRaises(MetadataError):
                load_bundle(meta)

    def test_run_install_extracts_and_writes_uninstaller(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            target_dir = Path(tmp) / "install target"
            meta, _ = _write_sample_bundle(bundle_dir, extract_dir="env")
            bundle = load_bundle(meta)
            events = []

            with mock.patch(
                "carboninstaller.libs.installer_engine._write_registry_entries",
                return_value=(
                    [r"HKCU\Software\demo_app\InstallPath"],
                    [r"HKCU\Software\demo_app"],
                ),
            ):
                result = run_install(
                    bundle=bundle,
                    options=InstallOptions(
                        install_dir=target_dir,
                        create_desktop_shortcut=False,
                        create_start_menu_shortcut=False,
                    ),
                    callback=events.append,
                )

            self.assertEqual(result.install_dir, target_dir.resolve())
            self.assertEqual(result.extract_root, (target_dir / "env").resolve())
            self.assertTrue(
                (target_dir / "env" / "Lib" / "site-packages" / "demo_app" / "__main__.py").is_file()
            )
            self.assertTrue((target_dir / "DemoApp.exe").is_file())
            self.assertTrue((target_dir / "icon.ico").is_file())
            self.assertTrue((target_dir / "LICENSE.txt").is_file())
            self.assertTrue((target_dir / "metadata.toml").is_file())
            self.assertTrue((target_dir / "uninstall.cmd").is_file())
            uninstall_txt = (target_dir / "uninstall.cmd").read_text(encoding="utf-8")
            self.assertIn(r'reg delete "HKCU\Software\demo_app"', uninstall_txt)
            self.assertIn('cd /d "%TEMP%"', uninstall_txt)
            self.assertEqual(events[-1].percent, 100.0)

    def test_run_install_uses_native_uninstall_exe_and_dat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            target_dir = Path(tmp) / "install native"
            meta, _ = _write_sample_bundle(bundle_dir, extract_dir="env")
            (bundle_dir / "uninstall.exe").write_bytes(b"MZ-UNINST")
            bundle = load_bundle(meta)
            self.assertIsNotNone(bundle.uninstall_path)

            with mock.patch(
                "carboninstaller.libs.installer_engine._write_registry_entries",
                return_value=(
                    [
                        r"HKLM\Software\demo_app\InstallPath",
                        r"HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\demo_app",
                    ],
                    [
                        r"HKLM\Software\demo_app",
                        r"HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\demo_app",
                    ],
                ),
            ):
                result = run_install(
                    bundle=bundle,
                    options=InstallOptions(
                        install_dir=target_dir,
                        create_desktop_shortcut=False,
                        create_start_menu_shortcut=False,
                    ),
                )

            self.assertEqual(result.uninstall_script, (target_dir / "uninstall.exe").resolve())
            self.assertTrue((target_dir / "uninstall.exe").is_file())
            self.assertTrue((target_dir / "uninstall.dat").is_file())
            self.assertFalse((target_dir / "uninstall.cmd").exists())
            dat = (target_dir / "uninstall.dat").read_text(encoding="utf-8")
            self.assertIn("APP=DemoApp", dat)
            self.assertIn(f"DIR={target_dir.resolve()}", dat)
            self.assertIn(r"REG=HKLM\Software\demo_app", dat)
            self.assertIn(
                r"REG=HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\demo_app",
                dat,
            )

    def test_run_install_blocks_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            target_dir = Path(tmp) / "install"
            meta, _ = _write_sample_bundle(
                bundle_dir, unsafe_member="../escaped.txt"
            )
            bundle = load_bundle(meta)
            with self.assertRaises(InstallError, msg="Zip Slip must be blocked"):
                run_install(
                    bundle=bundle,
                    options=InstallOptions(
                        install_dir=target_dir,
                        create_desktop_shortcut=False,
                        create_start_menu_shortcut=False,
                    ),
                )
            self.assertFalse((Path(tmp) / "escaped.txt").exists())

    def test_run_install_honors_cancel_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle"
            target_dir = Path(tmp) / "install"
            meta, _ = _write_sample_bundle(bundle_dir, extract_dir="env")
            bundle = load_bundle(meta)
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(InstallCancelledError):
                run_install(
                    bundle=bundle,
                    options=InstallOptions(
                        install_dir=target_dir,
                        create_desktop_shortcut=False,
                        create_start_menu_shortcut=False,
                    ),
                    cancel_event=cancel,
                )
            self.assertFalse((target_dir / "env").exists())

    def test_launch_installed_app_uses_shell_token_when_elevated(self) -> None:
        args = [r"C:\Program Files\nfsbrowser\NfsBrowser.exe"]
        cwd = Path(r"C:\Program Files\nfsbrowser")
        with (
            mock.patch("carboninstaller.libs.installer_engine.sys.platform", "win32"),
            mock.patch("carboninstaller.libs.installer_engine._is_windows_admin", return_value=True),
            mock.patch(
                "carboninstaller.libs.installer_engine._launch_via_shell_token",
                return_value=True,
            ) as mock_shell,
            mock.patch("carboninstaller.libs.installer_engine.subprocess.Popen") as mock_popen,
        ):
            launch_installed_app(args, cwd, require_admin=False)
            mock_shell.assert_called_once_with(args, cwd)
            mock_popen.assert_not_called()

    def test_launch_installed_app_falls_back_or_keeps_admin(self) -> None:
        args = [r"C:\Program Files\app\App.exe"]
        cwd = Path(r"C:\Program Files\app")
        with (
            mock.patch("carboninstaller.libs.installer_engine.sys.platform", "win32"),
            mock.patch("carboninstaller.libs.installer_engine._is_windows_admin", return_value=True),
            mock.patch(
                "carboninstaller.libs.installer_engine._launch_via_shell_token",
                return_value=False,
            ) as mock_shell,
            mock.patch("carboninstaller.libs.installer_engine.subprocess.Popen") as mock_popen,
        ):
            launch_installed_app(args, cwd, require_admin=False)
            mock_shell.assert_called_once()
            mock_popen.assert_called_once_with(args, cwd=str(cwd))

        with (
            mock.patch("carboninstaller.libs.installer_engine.sys.platform", "win32"),
            mock.patch("carboninstaller.libs.installer_engine._is_windows_admin", return_value=True),
            mock.patch(
                "carboninstaller.libs.installer_engine._launch_via_shell_token"
            ) as mock_shell,
            mock.patch("carboninstaller.libs.installer_engine.subprocess.Popen") as mock_popen,
        ):
            launch_installed_app(args, cwd, require_admin=True)
            mock_shell.assert_not_called()
            mock_popen.assert_called_once_with(args, cwd=str(cwd))


if __name__ == "__main__":
    unittest.main()
