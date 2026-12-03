#!/usr/bin/env python3
"""Takes the APKs of matrix-axon's releases into the F-Droid repository (ADR 0146).

  releases.py changed --record published.json
      Print "true" if the releases to publish differ from the record, else
      "false". Reads only GitHub's release list.

  releases.py fetch --repo-dir repo --record out.json
      Download them, check each one, and write the record of what was taken.

  releases.py check-index --index repo/index-v2.json --record out.json
      Fail unless the index lists exactly the APKs in the record.

An APK that is not signed by the distribution key fails the whole run, so the
site keeps serving the last good index.

GITHUB_TOKEN, if set, is sent to the API only, for its rate limit. `fetch` needs
ANDROID_HOME, for apksigner and aapt2.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

SOURCE_REPO = "matrix-axon/matrix-axon"
PACKAGE = "org.matrixaxon.axon"
ASSET = "app-universal-release-signed.apk"
# The distribution key's certificate (ADR 0146, decision 2). The same value is
# in matrix-axon's android-release.yml and in this repository's metadata.
CERT_SHA256 = "a876c2356563fcdd40e82ffacbf04524dbab48f0e0ce74ae9af1a9e0c68ffa15"
# The first release signed with that key. Earlier releases carry APKs signed
# with another one, and are not looked at.
FIRST_VERSION = (0, 2, 4)
KEEP = 3

API = f"https://api.github.com/repos/{SOURCE_REPO}/releases?per_page=100"


class Refused(Exception):
    """Something that must stop a publish."""


def version_of(tag):
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(int(part) for part in match.groups()) if match else None


def select(releases):
    """The newest KEEP releases that carry the APK, newest first."""
    found = []
    for release in releases:
        version = version_of(release["tag_name"])
        if release["draft"] or release["prerelease"] or version is None:
            continue
        if version < FIRST_VERSION:
            continue
        for asset in release["assets"]:
            if asset["name"] == ASSET and asset["state"] == "uploaded":
                found.append((version, release["tag_name"], asset))
    found.sort(key=lambda item: item[0], reverse=True)
    return [(tag, asset) for _, tag, asset in found[:KEEP]]


def identity(entries):
    """What has to differ for there to be something new to publish."""
    return [(e["tag"], e["assetId"], e["assetUpdated"]) for e in entries]


def listed(selected):
    return [
        {"tag": tag, "assetId": asset["id"], "assetUpdated": asset["updated_at"]}
        for tag, asset in selected
    ]


def changed(selected, record):
    return identity(listed(selected)) != identity(record)


def list_releases():
    request = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        # Unredirected, so it is not carried to another host.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download(url, destination):
    digest = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(url, timeout=300) as response, open(destination, "wb") as out:
        while chunk := response.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
            out.write(chunk)
    return size, digest.hexdigest()


def build_tool(name):
    root = Path(os.environ["ANDROID_HOME"]) / "build-tools"
    versions = sorted(
        (p for p in root.iterdir() if (p / name).exists()),
        key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)],
    )
    if not versions:
        raise Refused(f"no {name} under {root}")
    return str(versions[-1] / name)


def run(*command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise Refused(f"{Path(command[0]).name} failed: {result.stderr.strip()}")
    return result.stdout


def signers(output):
    """The distinct signer fingerprints in `apksigner verify --print-certs`."""
    return {
        match.group(1)
        for line in output.splitlines()
        if not line.startswith("Source Stamp")
        and (match := re.search(r"certificate SHA-256 digest: ([0-9a-f]{64})$", line))
    }


def package_info(badging):
    match = re.search(r"^package: name='([^']*)' versionCode='(\d+)' versionName='([^']*)'", badging, re.M)
    if not match:
        raise Refused("aapt2 printed no package line")
    return match.group(1), int(match.group(2)), match.group(3)


def inspect(apk, tag):
    """Checks an APK against what its release says it is; returns its versionCode."""
    found = signers(run(build_tool("apksigner"), "verify", "--print-certs", str(apk)))
    if found != {CERT_SHA256}:
        raise Refused(f"{tag}: signed by {sorted(found) or 'nothing readable'}, expected {CERT_SHA256}")
    package, code, name = package_info(run(build_tool("aapt2"), "dump", "badging", str(apk)))
    if package != PACKAGE:
        raise Refused(f"{tag}: package is {package}, expected {PACKAGE}")
    if f"v{name}" != tag:
        raise Refused(f"{tag}: the APK is version {name}")
    return code


def fetch(selected, repo_dir):
    if not selected:
        raise Refused("no release carries an APK to publish; refusing to publish an empty index")
    repo_dir.mkdir(parents=True, exist_ok=True)
    record = []
    codes = {}
    with tempfile.TemporaryDirectory(dir=repo_dir.parent) as staging:
        for tag, asset in selected:
            apk = Path(staging) / f"{tag}.apk"
            size, sha256 = download(asset["browser_download_url"], apk)
            if size != asset["size"]:
                raise Refused(f"{tag}: downloaded {size} bytes, GitHub lists {asset['size']}")
            if asset.get("digest") and asset["digest"] != f"sha256:{sha256}":
                raise Refused(f"{tag}: SHA-256 {sha256} does not match GitHub's {asset['digest']}")
            code = inspect(apk, tag)
            if code in codes:
                raise Refused(f"{tag} and {codes[code]} are both versionCode {code}")
            codes[code] = tag
            final = repo_dir / f"{PACKAGE}_{code}.apk"
            apk.replace(final)
            # `fdroid update --use-date-from-apk` dates an APK from its file, so
            # this keeps "added" the same from one run to the next.
            added = datetime.datetime.fromisoformat(asset["created_at"].replace("Z", "+00:00"))
            os.utime(final, (added.timestamp(), added.timestamp()))
            record.append(
                {
                    "tag": tag,
                    "assetId": asset["id"],
                    "assetUpdated": asset["updated_at"],
                    "versionCode": code,
                    "sha256": sha256,
                }
            )
            print(f"{tag}: versionCode {code}, sha256 {sha256}", file=sys.stderr)
    return record


def check_index(index, record):
    """`fdroid update` leaves an APK it will not take out of the index and still succeeds."""
    versions = index.get("packages", {}).get(PACKAGE, {}).get("versions", {})
    got = {version["file"]["sha256"] for version in versions.values()}
    want = {entry["sha256"] for entry in record}
    if got != want:
        raise Refused(f"the index lists {sorted(got)}, expected {sorted(want)}")


def read_record(path):
    return json.loads(path.read_text()) if path.exists() else []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("changed").add_argument("--record", type=Path, required=True)
    fetching = commands.add_parser("fetch")
    fetching.add_argument("--repo-dir", type=Path, required=True)
    fetching.add_argument("--record", type=Path, required=True)
    checking = commands.add_parser("check-index")
    checking.add_argument("--index", type=Path, required=True)
    checking.add_argument("--record", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "changed":
            print("true" if changed(select(list_releases()), read_record(args.record)) else "false")
        elif args.command == "fetch":
            record = fetch(select(list_releases()), args.repo_dir.resolve())
            args.record.write_text(json.dumps(record, indent=2) + "\n")
        else:
            check_index(json.loads(args.index.read_text()), json.loads(args.record.read_text()))
    except Refused as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
