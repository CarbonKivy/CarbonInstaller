# CarbonInstaller

Windows installer wizard built with [CarbonKivy](https://github.com/CarbonKivy/CarbonKivy) and Kivy for `ksproject windows build --format payload`.

<details>
<summary><b>Screenshots</b></summary>

| Screen | Preview |
| :--- | :--- |
| Welcome (Dark) | ![Welcome dark](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/welcome-dark.png) |
| Welcome (Light) | ![Welcome light](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/welcome-light.png) |
| Agreements: License | ![Agreements license](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/agreements-license.png) |
| Agreements: Privacy | ![Agreements privacy](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/agreements-privacy.png) |
| Options | ![Options](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/options.png) |
| Install | ![Install progress](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/install-progress.png) |
| Finish | ![Complete](https://raw.githubusercontent.com/CarbonKivy/CarbonInstaller/master/assets/screenshots/complete.png) |

</details>

## Links

- CarbonKivy Docs: https://carbonkivy.readthedocs.io/
- ksproject: https://github.com/kivy-school/ksproject

## Support

- GitHub Sponsors: https://github.com/sponsors/carbonkivy
- Open collective: https://opencollective.com/carbonkivy
- PayPal: https://paypal.me/KARTAVYASHUKLA

## Features

It opens a borderless, resizable `860x560` window (min `720x480`) with Per-Monitor DPI v2, `4x` MSAA, VSync, a persisted `Gray100`/`White` theme (`~/.carboninstaller/config.json`), a native Win32 folder picker (`SHBrowseForFolderW`, falling back to `tkinter.filedialog` off Windows), and Win32 `.ico` taskbar icons via `LoadImageW` and `WM_SETICON`.

The wizard walks through Welcome, Agreements, Options, Install, and Finish. Agreements appear when `privacy_agreement_required = true` or any license, privacy, or terms file is bundled, using CarbonKivy tabs when multiple files exist. Install checks free disk space, streams `payload.zip` with Zip Slip protection, shows a live log, and supports cancel.

On Windows it writes configured registry keys and an Apps & Features entry (`HKLM` if `require_admin = true`, else `HKCU`, with `HKCU` fallback on `PermissionError`), creates Desktop and Start Menu `.lnk` shortcuts, and installs `uninstall.exe` with `uninstall.dat` (`/S` silent support, falling back to `uninstall.cmd` if missing). It targets `<app_name>.exe`, `<entrypoint>.exe`, or `pythonw.exe -m <entrypoint>`, and drops elevation via `CreateProcessWithTokenW` when launching an app with `require_admin = false` from an elevated installer.

## Install

```powershell
uv pip install carboninstaller
```

Local dev:

```powershell
uv sync
```

## Build with `ksproject`

```powershell
uv add git+https://github.com/CarbonKivy/CarbonInstaller@master --dev
uv run ksproject windows build --format payload
uv run ksproject windows installer
```

Output: `project_dist/windows/installer/release/<app_name>-setup.exe`

Debug / custom path / clean:

```powershell
ksproject windows installer debug --installer-path C:\path\to\CarbonInstaller --clean
```

`ksproject` sets `require_admin = true` on the staged installer and injects `uninstall.exe`, `payload.zip`, `metadata.toml`, `<app_name>.exe`, `icon.ico`, and any legal docs.

`CarbonInstaller` resolution order:
1. `--installer-path`
2. `[tool.kivy-school.windows].installer_path` in `pyproject.toml`
3. `CARBONINSTALLER_PATH` env var
4. Sibling `CarbonInstaller/` next to the `ksproject` repo root
5. Installed `carboninstaller` package in the active venv

## Standalone CLI

```powershell
carboninstaller path\to\bundle
carboninstaller --metadata path\to\metadata.toml --payload path\to\payload.zip
carboninstaller --bundle-dir path\to\bundle
```

Default `metadata.toml` search order when no flags are passed:
1. Directory containing `sys.executable`
2. `src/carboninstaller/data/` (or `Lib/site-packages/carboninstaller/data/` in built setup exe)
3. Current working directory

No bundle found: Welcome screen shows a warning banner and keeps **Next** disabled until a valid bundle is provided.

## `metadata.toml`

```toml
[app]
name = "MyApp"
version = "1.0.0"
description = "Sample desktop app"
author = "Publisher"
entrypoint = "my_app"

[environment]
python_version = "3.13.5"
architecture = "amd64"
include_tkinter = false

[installer]
install_dir = "%PROGRAMFILES%\\my_app"
extract_dir = "env"
create_desktop_shortcut = true
create_start_menu_shortcut = true
privacy_agreement_required = false
license_file = "LICENSE.txt"
require_admin = false
# Optional overrides (auto-detected if omitted):
# privacy_file = "PRIVACY.txt"
# terms_file = "TERMS.txt"
# payload_file = "payload.zip"
# icon_file = "icon.ico"
# launcher_exe = "MyApp.exe"

[[installer.registry_keys]]
root = "HKLM"
key = "Software\\my_app"
value_name = "InstallPath"
value_type = "REG_SZ"
value_data = "{install_dir}"
```

- `%ENVVAR%` in `install_dir` is expanded at runtime. Default if omitted: `%PROGRAMFILES%\<entrypoint>` (`require_admin = true`) or `%LOCALAPPDATA%\Programs\<entrypoint>` (`require_admin = false`).
- `{install_dir}` in `registry_keys.value_data` maps to the chosen install path.
- Keep `extract_dir = "env"` for `ksproject` launchers.

Auto-detected companion files next to `metadata.toml`:
- Launcher: `<app_name>.exe`, `<entrypoint>.exe`
- Icon: `icon.ico`, `icon.png`
- Uninstaller: `uninstall.exe`
- License: `LICENSE.txt`, `LICENSE`, `LICENSE.md`, `LICENSE.rst`
- Privacy: `PRIVACY.txt`, `PRIVACY`, `PRIVACY.md`, `PRIVACY.rst`, `PRIVACY_POLICY.txt`, `PRIVACY_POLICY.md`, `PRIVACY_POLICY`
- Terms: `TERMS.txt`, `TERMS`, `TERMS.md`, `TERMS.rst`, `TERMS_OF_SERVICE.txt`, `TERMS_OF_SERVICE.md`, `TERMS_OF_SERVICE`, `EULA.txt`, `EULA`, `EULA.md`

## Structure

```text
src/carboninstaller/
  __init__.py          CLI entrypoint
  __main__.py          python -m carboninstaller
  app.py               App shell, DPI, MSAA, VSync, window controls
  registers.py         Kivy Factory component registration
  root.py              Package root path
  assets/              App assets
  data/                Embedded bundle folder
  libs/
    config_handler.py    Theme/config persistence
    installer_engine.py  Extract, Zip Slip guard, registry, shortcuts, uninstall, launch
    metadata.py          metadata.toml parser and bundle discovery
    native_frame.py      Win32 borderless frame and DPI-scaled resize bounds
  Model/
    base_model.py        Observer base model
    installer_model.py   Wizard state and install worker thread
  Utility/
    observer.py          Observer mixin
  View/
    base_screen.{py,kv}  Shell and overlays
    screens.py           Screen map
    components/          InstallerToolbar, StepIndicator, InstallerProgressBar
    WelcomeScreen/
    LicenseScreen/
    OptionsScreen/
    InstallScreen/
    CompleteScreen/
```

## Tests

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -p "test_*.py" -v
```
