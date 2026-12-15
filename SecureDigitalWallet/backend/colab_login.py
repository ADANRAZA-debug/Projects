"""Launch the official Google Cloud desktop OAuth flow for the local wallet."""
import os
import shutil
import subprocess
import sys
from pathlib import Path


SCOPES = "openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/colaboratory"


class LoginError(RuntimeError):
    pass


def config_dir():
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "SecureDigitalWallet" / "gcloud"


def credentials_file():
    return config_dir() / "application_default_credentials.json"


def open_google_login():
    gcloud = os.getenv("SDW_GCLOUD") or shutil.which("gcloud")
    if not gcloud:
        raise LoginError("Install the Google Cloud CLI and restart the wallet to enable Google sign-in.")
    command = [gcloud]
    if os.name == "nt" and Path(gcloud).suffix.lower() == ".cmd":
        # Start the SDK's Python entry point so a timeout terminates the OAuth listener itself.
        entry = Path(gcloud).resolve().parent.parent / "lib" / "gcloud.py"
        if not entry.is_file():
            raise LoginError("Set SDW_GCLOUD to the Google Cloud SDK bin\\gcloud.cmd file.")
        command = [sys.executable, "-S", str(entry)]
    chrome = shutil.which("chrome") or shutil.which("google-chrome")
    if not chrome and os.name == "nt":
        for name in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
            if base := os.getenv(name):
                executable = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
                if executable.is_file():
                    chrome = str(executable)
                    break
    if not chrome and sys.platform == "darwin":
        executable = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if executable.is_file():
            chrome = str(executable)
    if not chrome:
        raise LoginError("Google Chrome must be installed on the computer running the wallet.")
    env = {**os.environ, "CLOUDSDK_CONFIG": str(config_dir()), "BROWSER": f'"{chrome}" %s'}
    try:
        config_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.run(
            [*command, "auth", "application-default", "login", "--scopes=" + SCOPES,
             "--disable-quota-project", "--quiet"],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=300, check=True,
        )
    except subprocess.TimeoutExpired:
        raise LoginError("Google sign-in timed out. Start again when you can finish the Chrome prompt.") from None
    except (OSError, subprocess.CalledProcessError):
        raise LoginError("Google sign-in did not finish. Check the Chrome prompt or try again.") from None
    if not credentials_file().is_file():
        raise LoginError("Google sign-in did not save the wallet's local credentials.")
