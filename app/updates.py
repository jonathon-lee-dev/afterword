"""Check GitHub for a newer version of Afterword, only when the user clicks "Check for updates".

New versions are published on the repository's Releases page by scripts/package.ps1 -Publish,
each tagged with its version, such as v0.2.7. The check asks GitHub for the latest release and
compares its version with this one. The request carries nothing about the user or their
meetings, and nothing is downloaded or installed: the user follows docs/INSTALL.md.
"""

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from app import __version__

REPOSITORY = "jonathon-lee-dev/afterword"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class UpdateCheck:
    """What the check found: `latest` is None when nothing has been published yet."""

    installed: str
    latest: str | None = None
    page: str = RELEASES_PAGE

    @property
    def newer_available(self) -> bool:
        return self.latest is not None and version_key(self.latest) > version_key(self.installed)


class UpdateCheckError(Exception):
    """GitHub could not be asked: the message says why, in words for the user."""


def version_key(version: str) -> tuple[int, ...]:
    """'v0.2.10' -> (0, 2, 10), so versions compare as numbers and 0.2.10 comes after 0.2.9.
    Each number is cut to 9 digits, so no tag, however long, can stop the comparison."""
    return tuple(int(number[:9]) for number in re.findall(r"\d+", version))


def release_page(url) -> str:
    """The page to open for a new version: the one GitHub names, if it is this repository's own release
    page, and otherwise the Releases page. Only a page under the repository is ever opened."""
    if isinstance(url, str) and url.startswith(f"https://github.com/{REPOSITORY}/releases/"):
        return url
    return RELEASES_PAGE


def _fetch_latest() -> dict | None:
    request = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Afterword-update-check"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:  # the repository has no published release yet
            return None
        raise UpdateCheckError(f"GitHub did not answer the check (error {error.code}). Try again later.") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise UpdateCheckError(
            "Could not reach GitHub. Check the internet connection and try again. "
            "An office network may block it."
        ) from error
    except ValueError as error:
        raise UpdateCheckError("GitHub's answer could not be read. Try again later.") from error


def check(installed: str = __version__, fetch=_fetch_latest) -> UpdateCheck:
    """Ask GitHub for the latest published version. Raises UpdateCheckError when it cannot."""
    release = fetch()
    if not release:
        return UpdateCheck(installed)
    if not isinstance(release, dict):
        raise UpdateCheckError("GitHub's answer could not be read. Try again later.")
    tag = release.get("tag_name")
    return UpdateCheck(installed, (tag if isinstance(tag, str) else "").lstrip("v") or None, release_page(release.get("html_url")))
