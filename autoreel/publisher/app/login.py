"""One-time manual login for an account's browser profile.

Usage (from ``publisher/``)::

    ..\\.venv\\Scripts\\python -m app.login --platform youtube --account main

A headed browser opens with the account's persistent profile. Sign in by hand
(including 2FA), then press Enter here. The profile is written to
``publisher/profiles/<account>/`` (git-ignored) and reused by every publish.

Never share, copy or commit a profile: it contains live session cookies.
"""

from __future__ import annotations

import argparse

from shared.schemas.common import Platform

from app.browser.base import PlaywrightDriver
from app.config import get_publisher_settings

PLATFORM_URLS = {
    Platform.YOUTUBE: "https://studio.youtube.com",
    Platform.INSTAGRAM: "https://www.instagram.com/",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-time manual browser login")
    parser.add_argument(
        "--platform", choices=[p.value for p in Platform], required=True
    )
    parser.add_argument("--account", required=True, help="profile name, e.g. main")
    args = parser.parse_args(argv)

    settings = get_publisher_settings()
    profile_dir = settings.profiles_dir / args.account
    profile_dir.mkdir(parents=True, exist_ok=True)
    platform = Platform(args.platform)

    driver = PlaywrightDriver(
        account=args.account, profile_dir=profile_dir, headless=False
    ).start()
    try:
        driver.goto(PLATFORM_URLS[platform])
        input(
            f"Sign in to {platform.value} in the browser window, then press Enter "
            "here to save the profile: "
        )
    finally:
        driver.close()
    print(f"Profile saved in {profile_dir} (never commit or share it).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
