#!/usr/bin/env python3
"""Dispatch the GitHub Pages build when BKDiablo has a commit that is not published yet."""

import argparse
import configparser
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

REPOSITORY = "ryan-reid/BT-BKDiff"
BRANCH = "main"
WORKFLOW = "publish-wiki.yml"
MARKER = "https://ryan-reid.github.io/BT-BKDiff/source-revisions.json"
API = "https://api.github.com"
SOURCE = "BKDiablo"
SUBMODULE = 'submodule "bkdiablo.mpq"'
# After a failed or stuck run, wait this long before starting another one.
RETRY_AFTER = timedelta(hours=24)
LOG = logging.getLogger("wiki-monitor")


class Client:
    def __init__(self, token):
        self.token = token

    def request(self, url, *, payload=None, raw=False, missing_ok=False):
        headers = {"User-Agent": "BT-BKDiff-wiki-monitor", "Cache-Control": "no-cache"}
        if urlparse(url).netloc == "api.github.com":
            headers.update({
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            })
        data = None if payload is None else json.dumps(payload).encode()
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            with urlopen(Request(url, data=data, headers=headers), timeout=30) as response:
                body = response.read().decode("utf-8")
        except HTTPError as error:
            if missing_ok and error.code == 404:
                return None
            # Do not log headers or response bodies, which may contain credentials.
            raise RuntimeError(f"HTTP {error.code} from {urlparse(url).netloc}; retry next timer tick") from None
        return body if raw else (json.loads(body) if body else None)

    def api(self, path, **kwargs):
        return self.request(f"{API}/repos/{path}", **kwargs)


def valid_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Invalid source revision; refusing to dispatch")
    return value


def upstream_revision(client):
    """The newest BKDiablo commit on the branch that .gitmodules on main names."""
    modules = client.api(f"{REPOSITORY}/contents/.gitmodules?ref={BRANCH}", raw=True)
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(modules)
    url = urlparse(config[SUBMODULE]["url"])
    if url.scheme != "https" or url.netloc != "github.com":
        raise ValueError("Expected a GitHub HTTPS submodule URL")
    repository = url.path.strip("/").removesuffix(".git")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
        raise ValueError("Invalid upstream repository")
    branch = quote(config[SUBMODULE]["branch"], safe="")
    return valid_sha(client.api(f"{repository}/commits/{branch}")["sha"])


def check(client, *, dry_run=False):
    deployed = client.request(f"{MARKER}?check={time.time_ns()}", missing_ok=True)
    if deployed is not None:
        if not isinstance(deployed, dict):
            raise ValueError("Invalid deployed revision marker")
        valid_sha(deployed.get(SOURCE))
    if deployed is not None and deployed[SOURCE] == upstream_revision(client):
        LOG.info("Published %s is current; no build needed", SOURCE)
        return "current"

    # Newest first. Older runs are ignored, so a run that GitHub never starts cannot block updates for good.
    since = (datetime.now(timezone.utc) - RETRY_AFTER).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = client.api(f"{REPOSITORY}/actions/workflows/{WORKFLOW}/runs"
                      f"?branch={BRANCH}&created={quote('>=' + since)}&per_page=100")["workflow_runs"]
    if any(run["status"] != "completed" for run in runs):
        LOG.info("A publish run is already active; check again next tick")
        return "busy"
    if runs and runs[0]["conclusion"] != "success":
        LOG.warning("The last publish run ended as %s; not retrying until it is %s old", runs[0]["conclusion"], RETRY_AFTER)
        return "waiting"
    if dry_run:
        LOG.info("Dry run: would publish the new %s revision", SOURCE)
        return "dry-run"
    client.api(f"{REPOSITORY}/actions/workflows/{WORKFLOW}/dispatches",
               payload={"ref": BRANCH, "inputs": {"reason": "BKDiablo update"}})
    LOG.info("Started a publish run for the new %s revision", SOURCE)
    return "dispatched"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        token = args.token_file.read_text().strip()
        if not token:
            raise ValueError("GitHub token file is empty")
        check(Client(token), dry_run=args.dry_run)
    except Exception as error:
        LOG.error("Check failed (%s): %s", type(error).__name__, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
