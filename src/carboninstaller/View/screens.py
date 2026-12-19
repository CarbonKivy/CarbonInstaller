from Model.installer_model import InstallerModel
from View.CompleteScreen.complete_screen import CompleteScreenView
from View.InstallScreen.install_screen import InstallScreenView
from View.LicenseScreen.license_screen import LicenseScreenView
from View.OptionsScreen.options_screen import OptionsScreenView
from View.WelcomeScreen.welcome_screen import WelcomeScreenView

screens = {
    "welcome screen": {
        "object": WelcomeScreenView,
        "module": "View.WelcomeScreen",
        "view_model": InstallerModel,
    },
    "license screen": {
        "object": LicenseScreenView,
        "module": "View.LicenseScreen",
        "view_model": InstallerModel,
    },
    "options screen": {
        "object": OptionsScreenView,
        "module": "View.OptionsScreen",
        "view_model": InstallerModel,
    },
    "install screen": {
        "object": InstallScreenView,
        "module": "View.InstallScreen",
        "view_model": InstallerModel,
    },
    "complete screen": {
        "object": CompleteScreenView,
        "module": "View.CompleteScreen",
        "view_model": InstallerModel,
    },
}
