"""Windows installation engine for CarbonInstaller.

Extracts ``payload.zip`` safely (with Zip Slip validation), copies launcher and
metadata assets, writes Windows registry entries & Add/Remove Programs metadata,
generates ``uninstall.cmd``, and creates Desktop / Start Menu shortcuts.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .metadata import InstallerBundle, RegistryKeySpec, format_size


class InstallError(Exception):
    pass


class InstallCancelledError(InstallError):
    pass


@dataclass
class InstallOptions:
    install_dir: Path
    create_desktop_shortcut: bool = True
    create_start_menu_shortcut: bool = True


@dataclass
class InstallProgress:
    percent: float
    step: str
    status: str
    log: str | None = None


@dataclass
class InstallResult:
    install_dir: Path
    extract_root: Path
    launcher_path: Path | None
    shortcuts_created: list[Path] = field(default_factory=list)
    registry_written: list[str] = field(default_factory=list)
    uninstall_script: Path | None = None


ProgressCallback = Callable[[InstallProgress], None]


def _emit(
    callback: ProgressCallback | None,
    percent: float,
    step: str,
    status: str,
    log: str | None = None,
) -> None:
    if callback is not None:
        callback(
            InstallProgress(
                percent=max(0.0, min(100.0, percent)),
                step=step,
                status=status,
                log=log,
            )
        )


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise InstallCancelledError("Installation was cancelled by the user.")


def _safe_extract_path(base_dir: Path, member_name: str) -> Path:
    resolved_base = base_dir.resolve()
    target = (resolved_base / member_name).resolve()
    if target != resolved_base and not target.is_relative_to(resolved_base):
        raise InstallError(f"Unsafe archive entry blocked: {member_name}")
    return target


def _nearest_existing_parent(path: Path) -> Path:
    current = path.resolve()
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _check_disk_space(target_dir: Path, required_bytes: int) -> None:
    probe = _nearest_existing_parent(target_dir)
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return
    if usage.free < required_bytes:
        raise InstallError(
            f"Not enough disk space on {probe}: "
            f"need {format_size(required_bytes)}, "
            f"available {format_size(usage.free)}."
        )


def _safe_copy(src: Path, dest: Path) -> None:
    if src.resolve() == dest.resolve():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def _sanitize_key_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("_") or "CarbonApp"


def _resolve_shortcut_dir(kind: str, use_all_users: bool) -> Path | None:
    if sys.platform != "win32":
        return None
    if kind == "desktop":
        if use_all_users and os.environ.get("PUBLIC"):
            return Path(os.environ["PUBLIC"]) / "Desktop"
        if os.environ.get("USERPROFILE"):
            return Path(os.environ["USERPROFILE"]) / "Desktop"
        return Path.home() / "Desktop"
    if kind == "start_menu":
        if use_all_users and os.environ.get("PROGRAMDATA"):
            return (
                Path(os.environ["PROGRAMDATA"])
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
            )
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return None


def _create_windows_shortcut(
    shortcut_path: Path,
    target: Path,
    working_dir: Path,
    arguments: str = "",
    icon: Path | None = None,
    description: str = "",
) -> None:
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["KSP_SC_PATH"] = str(shortcut_path)
    env["KSP_SC_TARGET"] = str(target)
    env["KSP_SC_WORKDIR"] = str(working_dir)
    env["KSP_SC_ARGS"] = arguments
    env["KSP_SC_DESC"] = description
    env["KSP_SC_ICON"] = str(icon) if icon and icon.is_file() else str(target)

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($env:KSP_SC_PATH); "
        "$sc.TargetPath = $env:KSP_SC_TARGET; "
        "$sc.WorkingDirectory = $env:KSP_SC_WORKDIR; "
        "$sc.Arguments = $env:KSP_SC_ARGS; "
        "$sc.Description = $env:KSP_SC_DESC; "
        "$sc.IconLocation = $env:KSP_SC_ICON; "
        "$sc.Save()"
    )
    creationflags = 0x08000000 if os.name == "nt" else 0
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        env=env,
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    if result.returncode != 0:
        raise InstallError(
            f"Failed to create shortcut '{shortcut_path.name}': "
            f"{(result.stderr or result.stdout).strip()}"
        )


def _write_registry_entries(
    bundle: InstallerBundle,
    install_dir: Path,
    uninstall_cmd_target: Path,
    display_icon: Path | None,
    use_silent_flag: bool,
    callback: ProgressCallback | None,
) -> tuple[list[str], list[str]]:
    written: list[str] = []
    keys_to_delete: list[str] = []
    if sys.platform != "win32":
        _emit(
            callback,
            84,
            "Configuring Windows registry",
            "Skipping registry writes on non-Windows host.",
            "[skip] Registry entries require Windows.",
        )
        return written, keys_to_delete

    import winreg

    hives = {
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKU": winreg.HKEY_USERS,
    }
    types = {
        "REG_SZ": winreg.REG_SZ,
        "REG_EXPAND_SZ": winreg.REG_EXPAND_SZ,
        "REG_DWORD": winreg.REG_DWORD,
    }

    def _record_key(key_path: str) -> None:
        if key_path not in keys_to_delete:
            keys_to_delete.append(key_path)

    def _write_one(spec: RegistryKeySpec) -> None:
        hive = hives.get(spec.root.upper())
        if hive is None:
            _emit(
                callback,
                84,
                "Configuring Windows registry",
                f"Skipped unknown hive {spec.root}",
                f"[warn] Unknown registry hive: {spec.root}",
            )
            return
        reg_type = types.get(spec.value_type.upper(), winreg.REG_SZ)
        raw_value = spec.value_data.replace("{install_dir}", str(install_dir))
        value = int(raw_value) if reg_type == winreg.REG_DWORD else raw_value
        try:
            with winreg.CreateKeyEx(hive, spec.key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, spec.value_name, 0, reg_type, value)
            label = f"{spec.root}\\{spec.key}\\{spec.value_name}"
            written.append(label)
            _record_key(f"{spec.root}\\{spec.key}")
            _emit(
                callback,
                84,
                "Configuring Windows registry",
                f"Wrote {spec.value_name}",
                f"[reg] {label} = {value}",
            )
        except PermissionError:
            if spec.root.upper() in ("HKLM", "HKEY_LOCAL_MACHINE"):
                with winreg.CreateKeyEx(
                    winreg.HKEY_CURRENT_USER, spec.key, 0, winreg.KEY_SET_VALUE
                ) as k:
                    winreg.SetValueEx(k, spec.value_name, 0, reg_type, value)
                label = f"HKCU\\{spec.key}\\{spec.value_name}"
                written.append(label)
                _record_key(f"HKCU\\{spec.key}")
                _emit(
                    callback,
                    84,
                    "Configuring Windows registry",
                    f"Wrote {spec.value_name} (HKCU fallback)",
                    f"[warn] HKLM denied; wrote {label} instead.",
                )
            else:
                raise

    for spec in bundle.installer.registry_keys:
        _write_one(spec)

    uninstall_id = _sanitize_key_name(bundle.app.entrypoint or bundle.app.name)
    uninstall_subkey = (
        f"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{uninstall_id}"
    )
    preferred_hive = (
        winreg.HKEY_LOCAL_MACHINE
        if bundle.installer.require_admin
        else winreg.HKEY_CURRENT_USER
    )
    preferred_label = "HKLM" if bundle.installer.require_admin else "HKCU"

    uninstall_values: dict[str, str | int] = {
        "DisplayName": bundle.app.name,
        "DisplayVersion": bundle.app.version,
        "Publisher": bundle.app.author or bundle.app.name,
        "InstallLocation": str(install_dir),
        "UninstallString": f'"{uninstall_cmd_target}"',
        "NoModify": 1,
        "NoRepair": 1,
    }
    if use_silent_flag:
        uninstall_values["QuietUninstallString"] = f'"{uninstall_cmd_target}" /S'
    if display_icon and display_icon.is_file():
        uninstall_values["DisplayIcon"] = str(display_icon)

    for hive, label in (
        (preferred_hive, preferred_label),
        (winreg.HKEY_CURRENT_USER, "HKCU"),
    ):
        try:
            with winreg.CreateKeyEx(hive, uninstall_subkey, 0, winreg.KEY_SET_VALUE) as k:
                for name, val in uninstall_values.items():
                    vtype = winreg.REG_DWORD if isinstance(val, int) else winreg.REG_SZ
                    winreg.SetValueEx(k, name, 0, vtype, val)
            key_path = f"{label}\\{uninstall_subkey}"
            written.append(key_path)
            _record_key(key_path)
            _emit(
                callback,
                88,
                "Registering uninstaller",
                "Registered in Apps & Features.",
                f"[reg] {key_path}",
            )
            break
        except PermissionError:
            if hive == winreg.HKEY_CURRENT_USER:
                raise

    return written, keys_to_delete


def _sanitize_dat_value(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").strip()


def write_uninstall_dat(
    bundle: InstallerBundle,
    install_dir: Path,
    shortcuts: list[Path],
    registry_keys: list[str],
) -> Path:
    """Write ``uninstall.dat`` consumed by the native ``uninstall.exe``."""
    dat_path = install_dir / "uninstall.dat"
    lines = [
        f"APP={_sanitize_dat_value(bundle.app.name)}",
        f"DIR={_sanitize_dat_value(str(install_dir))}",
    ]
    for sc in shortcuts:
        lines.append(f"FILE={_sanitize_dat_value(str(sc))}")
    for key_path in registry_keys:
        lines.append(f"REG={_sanitize_dat_value(key_path)}")

    dat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dat_path


def write_uninstall_script(
    bundle: InstallerBundle,
    install_dir: Path,
    shortcuts: list[Path],
    registry_keys: list[str],
) -> Path:
    """Fallback ``uninstall.cmd`` used when no native ``uninstall.exe`` is bundled."""
    script_path = install_dir / "uninstall.cmd"
    lines = [
        "@echo off",
        "setlocal",
        f"echo Uninstalling {bundle.app.name}...",
    ]

    for sc in shortcuts:
        lines.append(f'if exist "{sc}" del /f /q "{sc}"')

    for key_path in registry_keys:
        lines.append(f'reg delete "{key_path}" /f >nul 2>&1')

    lines.extend(
        [
            f'set "TARGET_DIR={install_dir}"',
            'cd /d "%TEMP%"',
            'start "" /b cmd.exe /c "ping -n 3 127.0.0.1 >nul & rmdir /s /q "%TARGET_DIR%""',
            f"echo {bundle.app.name} has been removed.",
            "endlocal",
        ]
    )

    script_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return script_path


def _resolve_launcher_target(
    bundle: InstallerBundle, install_dir: Path, extract_root: Path
) -> tuple[Path | None, str]:
    """Determine the executable and arguments used by shortcuts & finish launch."""
    if bundle.launcher_path is not None:
        copied_exe = install_dir / bundle.launcher_path.name
        if copied_exe.is_file():
            return copied_exe, ""

    for search_root in (install_dir, extract_root):
        for candidate in (
            search_root / f"{bundle.app.name}.exe",
            search_root / f"{bundle.app.entrypoint}.exe",
            search_root / "pythonw.exe",
            search_root / "python.exe",
        ):
            if candidate.is_file():
                if candidate.name in ("pythonw.exe", "python.exe"):
                    return candidate, f"-m {bundle.app.entrypoint}"
                return candidate, ""

    return None, ""


def run_install(
    bundle: InstallerBundle,
    options: InstallOptions,
    callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> InstallResult:
    """Execute the full installation pipeline synchronously (call from worker thread)."""
    if not bundle.payload_exists:
        raise InstallError(f"Payload archive not found: {bundle.payload_path}")

    install_dir = Path(options.install_dir).expanduser().resolve()
    rel_extract = bundle.installer.extract_dir.strip() or "."
    extract_root = (
        install_dir
        if rel_extract in (".", "./", ".\\")
        else _safe_extract_path(install_dir, rel_extract)
    )

    extract_existed = extract_root.exists()

    _emit(
        callback,
        2,
        "Preparing installation",
        "Validating payload archive...",
        f"[info] Installing {bundle.app.name} {bundle.app.version} -> {install_dir}",
    )
    _check_cancel(cancel_event)

    try:
        with zipfile.ZipFile(bundle.payload_path, "r") as zf:
            members = zf.infolist()
            total_bytes = sum(m.file_size for m in members)
            required_bytes = total_bytes + 10 * 1024 * 1024
            _check_disk_space(install_dir, required_bytes)

            _emit(
                callback,
                6,
                "Preparing installation",
                f"Creating target folder ({len(members)} entries)...",
                f"[info] Payload uncompressed size: {format_size(total_bytes)}",
            )

            try:
                install_dir.mkdir(parents=True, exist_ok=True)
                extract_root.mkdir(parents=True, exist_ok=True)
            except PermissionError as exc:
                raise InstallError(
                    f"Permission denied creating '{install_dir}'. "
                    "Run CarbonInstaller as Administrator or choose a user-writable folder."
                ) from exc

            extracted_bytes = 0
            last_report_pct = 6.0
            for idx, info in enumerate(members, start=1):
                _check_cancel(cancel_event)
                target = _safe_extract_path(extract_root, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=65536)
                extracted_bytes += info.file_size

                ratio = (
                    extracted_bytes / total_bytes
                    if total_bytes > 0
                    else idx / max(1, len(members))
                )
                pct = 8.0 + ratio * 67.0
                if pct - last_report_pct >= 1.5 or idx == len(members):
                    last_report_pct = pct
                    _emit(
                        callback,
                        pct,
                        "Extracting application files",
                        info.filename,
                        None,
                    )

            _emit(
                callback,
                75,
                "Extracting application files",
                f"Extracted {len(members)} files.",
                f"[ok] Extracted {len(members)} entries to {extract_root}",
            )
    except InstallCancelledError:
        if not extract_existed and extract_root.exists():
            shutil.rmtree(extract_root, ignore_errors=True)
        raise
    except zipfile.BadZipFile as exc:
        raise InstallError(f"payload.zip is corrupted or invalid: {exc}") from exc
    except PermissionError as exc:
        raise InstallError(
            f"Permission denied writing to '{extract_root}'. "
            "Run CarbonInstaller as Administrator or pick another directory."
        ) from exc

    _check_cancel(cancel_event)
    _emit(
        callback,
        78,
        "Copying launcher & metadata",
        "Installing companion files...",
    )

    icon_dest: Path | None = None
    uninstall_exe_dest: Path | None = None
    for src in (
        bundle.launcher_path,
        bundle.icon_path,
        bundle.license_path,
        bundle.privacy_path,
        bundle.terms_path,
        bundle.uninstall_path,
    ):
        if src is not None and src.is_file():
            dest = install_dir / src.name
            _safe_copy(src, dest)
            if bundle.icon_path is not None and src == bundle.icon_path:
                icon_dest = dest
            if bundle.uninstall_path is not None and src == bundle.uninstall_path:
                uninstall_exe_dest = dest
            _emit(
                callback,
                80,
                "Copying launcher & metadata",
                f"Copied {src.name}",
                f"[copy] {src.name} -> {dest}",
            )

    _safe_copy(bundle.metadata_path, install_dir / "metadata.toml")

    launcher_target, launcher_args = _resolve_launcher_target(
        bundle, install_dir, extract_root
    )

    _check_cancel(cancel_event)
    use_native_uninstaller = uninstall_exe_dest is not None
    uninstall_target = (
        uninstall_exe_dest
        if uninstall_exe_dest is not None
        else install_dir / "uninstall.cmd"
    )
    display_icon = icon_dest if icon_dest is not None else launcher_target
    registry_written, registry_keys_to_delete = _write_registry_entries(
        bundle,
        install_dir,
        uninstall_target,
        display_icon,
        use_native_uninstaller,
        callback,
    )

    _check_cancel(cancel_event)
    shortcuts_created: list[Path] = []
    use_all_users = bundle.installer.require_admin

    if launcher_target is not None:
        if options.create_desktop_shortcut:
            desktop_dir = _resolve_shortcut_dir("desktop", use_all_users)
            if desktop_dir is not None:
                sc = desktop_dir / f"{bundle.app.name}.lnk"
                try:
                    _create_windows_shortcut(
                        sc,
                        launcher_target,
                        install_dir,
                        arguments=launcher_args,
                        icon=icon_dest,
                        description=bundle.app.description or bundle.app.name,
                    )
                    shortcuts_created.append(sc)
                    _emit(
                        callback,
                        92,
                        "Creating shortcuts",
                        "Created Desktop shortcut.",
                        f"[shortcut] {sc}",
                    )
                except InstallError as exc:
                    _emit(
                        callback,
                        92,
                        "Creating shortcuts",
                        "Skipped Desktop shortcut.",
                        f"[warn] {exc}",
                    )
        if options.create_start_menu_shortcut:
            menu_dir = _resolve_shortcut_dir("start_menu", use_all_users)
            if menu_dir is not None:
                sc = menu_dir / f"{bundle.app.name}.lnk"
                try:
                    _create_windows_shortcut(
                        sc,
                        launcher_target,
                        install_dir,
                        arguments=launcher_args,
                        icon=icon_dest,
                        description=bundle.app.description or bundle.app.name,
                    )
                    shortcuts_created.append(sc)
                    _emit(
                        callback,
                        96,
                        "Creating shortcuts",
                        "Created Start Menu shortcut.",
                        f"[shortcut] {sc}",
                    )
                except InstallError as exc:
                    _emit(
                        callback,
                        96,
                        "Creating shortcuts",
                        "Skipped Start Menu shortcut.",
                        f"[warn] {exc}",
                    )
    else:
        _emit(
            callback,
            95,
            "Creating shortcuts",
            "No launcher executable found; skipped shortcuts.",
            "[warn] No .exe or pythonw.exe found for shortcuts.",
        )

    if use_native_uninstaller and uninstall_exe_dest is not None:
        write_uninstall_dat(
            bundle, install_dir, shortcuts_created, registry_keys_to_delete
        )
        uninstall_script = uninstall_exe_dest
    else:
        uninstall_script = write_uninstall_script(
            bundle, install_dir, shortcuts_created, registry_keys_to_delete
        )
    _emit(
        callback,
        100,
        "Installation complete",
        f"{bundle.app.name} {bundle.app.version} is ready.",
        f"[done] Uninstaller ready at {uninstall_script}",
    )

    return InstallResult(
        install_dir=install_dir,
        extract_root=extract_root,
        launcher_path=launcher_target,
        shortcuts_created=shortcuts_created,
        registry_written=registry_written,
        uninstall_script=uninstall_script,
    )


def _is_windows_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _launch_via_shell_token(args: list[str], cwd: Path) -> bool:
    """Spawn ``args`` using Explorer's non-elevated primary token on Windows."""
    import ctypes
    from ctypes import wintypes

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    advapi32 = ctypes.windll.advapi32

    user32.GetShellWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.DuplicateTokenEx.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.DuplicateTokenEx.restype = wintypes.BOOL
    advapi32.CreateProcessWithTokenW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    advapi32.CreateProcessWithTokenW.restype = wintypes.BOOL

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_DUPLICATE = 0x0002
    TOKEN_QUERY = 0x0008
    MAXIMUM_ALLOWED = 0x02000000
    SECURITY_IMPERSONATION = 2
    TOKEN_PRIMARY = 1

    shell_hwnd = user32.GetShellWindow()
    if not shell_hwnd:
        return False

    shell_pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(shell_hwnd, ctypes.byref(shell_pid))
    if not shell_pid.value:
        return False

    h_shell_proc = None
    h_shell_token = None
    h_dup_token = None
    pi = PROCESS_INFORMATION()
    try:
        h_shell_proc = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, shell_pid.value
        )
        if not h_shell_proc:
            return False

        h_tok = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            h_shell_proc, TOKEN_DUPLICATE | TOKEN_QUERY, ctypes.byref(h_tok)
        ):
            return False
        h_shell_token = h_tok

        h_new = wintypes.HANDLE()
        if not advapi32.DuplicateTokenEx(
            h_shell_token,
            MAXIMUM_ALLOWED,
            None,
            SECURITY_IMPERSONATION,
            TOKEN_PRIMARY,
            ctypes.byref(h_new),
        ):
            return False
        h_dup_token = h_new

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        cmd_buf = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
        ok = advapi32.CreateProcessWithTokenW(
            h_dup_token,
            0,
            str(args[0]),
            cmd_buf,
            0,
            None,
            str(cwd),
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok:
            return False
        return True
    finally:
        if pi.hProcess:
            kernel32.CloseHandle(pi.hProcess)
        if pi.hThread:
            kernel32.CloseHandle(pi.hThread)
        if h_dup_token:
            kernel32.CloseHandle(h_dup_token)
        if h_shell_token:
            kernel32.CloseHandle(h_shell_token)
        if h_shell_proc:
            kernel32.CloseHandle(h_shell_proc)


def launch_installed_app(
    args: list[str], cwd: Path, require_admin: bool = False
) -> None:
    """Launch the installed app, dropping elevation on Windows when the app doesn't require it.

    Prevents elevated-launch issues (such as Chromium/CEF relaunching a second
    de-elevated copy with ``--do-not-de-elevate``).
    """
    if sys.platform == "win32" and not require_admin and _is_windows_admin():
        if _launch_via_shell_token(args, cwd):
            return
    subprocess.Popen(args, cwd=str(cwd))
