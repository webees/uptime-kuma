#!/usr/bin/env python3
"""Resolve, compare and apply the pinned upstream dependencies.

`Dockerfile` pins five moving image/tool values and the exact direct Node.js
runtime packages installed on top of the upstream release. The tar overrides
for installer-only trees move with the direct `tar` pin, and nested `ws`
overrides move with the direct `ws` pin. A human cannot keep reading those
public sources every day, and a stale pin means security fixes never reach the
image.

    upstream_deps.py resolve [--github-output PATH]
    upstream_deps.py compare --uptime-version V --uptime-digest D ...
    upstream_deps.py apply   --uptime-version V --uptime-digest D ...

`resolve` reads the public release and npm registry metadata. `compare` prints
the pins that differ and classifies the largest bump as `patch`, `minor`,
`major` or `prerelease`, which is what the workflow's auto-merge policy keys
on. `apply` rewrites only the known pin lines and refuses a Dockerfile whose
shape no longer matches, so a renamed package cannot be silently left behind.

Exit codes: `0` success, `1` a refusal, `2` usage.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = Path(os.environ.get("UPSTREAM_DEPS_DOCKERFILE") or ROOT / "Dockerfile")

UPSTREAM_REPO = "louislam/uptime-kuma"
SUPERCRONIC_REPO = "aptible/supercronic"
IMAGE_REPOSITORY = "louislam/uptime-kuma"
HTTP_TIMEOUT = int(os.environ.get("UPSTREAM_DEPS_TIMEOUT") or 60)
HTTP_ATTEMPTS = 3
HTTP_RETRY_DELAY = 2
TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_ASSET_BYTES = 64 * 1024 * 1024

VERSION = re.compile(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)+(?:-[0-9A-Za-z.]+)?$")
STABLE = re.compile(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)+$")
NPM_STABLE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
CHECKSUM = re.compile(r"^[0-9a-f]{64}$")

# These are the packages the Dockerfile installs with `--save-exact` after the
# upstream image is built. Keep this list explicit: resolving every entry in an
# inherited package.json would silently expand the writable update surface.
DIRECT_NPM_PACKAGES = (
    "@azure/identity",
    "@azure/msal-node",
    "@grpc/grpc-js",
    "axios",
    "body-parser",
    "engine.io",
    "follow-redirects",
    "jsonata",
    "liquidjs",
    "mysql2",
    "nodemailer",
    "protobufjs",
    "redbean-node",
    "tar",
    "ws",
)

# Each key names a package whose installer-only tar dependency is overridden.
# The value is the same direct `tar` pin, so one resolved version keeps the
# runtime install tree coherent.
TAR_OVERRIDE_PACKAGES = (
    "@louislam/sqlite3",
    "@mapbox/node-pre-gyp",
    "node-gyp",
    "cacache",
)

WS_OVERRIDE_PACKAGES = (
    "engine.io-client",
    "socket.io-adapter",
)


class Refused(Exception):
    """A shape this script will not rewrite."""


def github_api(path: str) -> object:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return fetch_json(f"https://api.github.com{path}", headers)


def transient_http_error(error: BaseException) -> bool:
    """Whether retrying one public read can recover without changing meaning."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code in TRANSIENT_HTTP_STATUSES
    if isinstance(error, urllib.error.URLError):
        return isinstance(error.reason, (TimeoutError, ConnectionError))
    return isinstance(error, (TimeoutError, ConnectionError, http.client.HTTPException))


def fetch_response(
    request: urllib.request.Request, max_bytes: int, noun: str = "response"
) -> tuple[bytes, object]:
    """Read one bounded response, retrying only bounded transient failures."""
    for attempt in range(1, HTTP_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as answer:
                headers = answer.headers
                length = headers.get("Content-Length", "")
                if length.isdigit() and int(length) > max_bytes:
                    raise Refused(f"{request.full_url}: {noun} exceeds {max_bytes} bytes")
                payload = answer.read(max_bytes + 1)
            if len(payload) > max_bytes:
                raise Refused(f"{request.full_url}: {noun} exceeds {max_bytes} bytes")
            return payload, headers
        except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
            if attempt == HTTP_ATTEMPTS or not transient_http_error(error):
                raise Refused(f"{request.full_url}: {error}") from error
            delay = HTTP_RETRY_DELAY * (2 ** (attempt - 1))
            print(
                f"{request.full_url}: transient read failure; retrying in {delay}s: {error}",
                file=sys.stderr,
            )
            time.sleep(delay)
    raise AssertionError("bounded HTTP retry loop exhausted without returning or raising")


def fetch_json(url: str, headers: dict[str, str] | None = None) -> object:
    request = urllib.request.Request(url, headers=headers or {})
    payload, _ = fetch_response(request, MAX_JSON_BYTES)
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Refused(f"{url}: malformed JSON: {error}") from error


def fetch_bytes(url: str, headers: dict[str, str] | None = None) -> bytes:
    request = urllib.request.Request(url, headers=headers or {})
    payload, _ = fetch_response(request, MAX_ASSET_BYTES, noun="asset")
    return payload


def release_digest(tag: str) -> str:
    """The manifest-list digest Docker Hub serves for one tag."""
    auth = fetch_json(
        "https://auth.docker.io/token"
        f"?service=registry.docker.io&scope=repository:{IMAGE_REPOSITORY}:pull"
    )
    if not isinstance(auth, dict) or not isinstance(auth.get("token"), str):
        raise Refused("Docker Hub returned no registry token")
    token = auth["token"]
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token):
        raise Refused("Docker Hub returned a malformed registry token")
    request = urllib.request.Request(
        f"https://registry-1.docker.io/v2/{IMAGE_REPOSITORY}/manifests/{tag}",
        method="HEAD",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": (
                "application/vnd.oci.image.index.v1+json,"
                "application/vnd.docker.distribution.manifest.list.v2+json"
            ),
        },
    )
    _, headers = fetch_response(request, MAX_JSON_BYTES)
    digest = headers.get("Docker-Content-Digest", "")
    if not DIGEST.match(digest):
        raise Refused(f"{IMAGE_REPOSITORY}:{tag} has no usable digest: {digest!r}")
    return digest


def upstream_release() -> str:
    """The newest official, non-draft, non-prerelease Uptime Kuma tag."""
    release = github_api(f"/repos/{UPSTREAM_REPO}/releases/latest")
    if not isinstance(release, dict):
        raise Refused("the upstream release response is not an object")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not STABLE.match(tag):
        raise Refused(f"upstream latest release tag is not a stable version: {tag!r}")
    if release.get("draft") or release.get("prerelease"):
        raise Refused(f"upstream latest release {tag} is not a published stable release")
    return tag


def supercronic_release() -> tuple[str, dict[str, str]]:
    """The newest stable supercronic tag and the sha256 of each binary."""
    releases = github_api(f"/repos/{SUPERCRONIC_REPO}/releases?per_page=100")
    if not isinstance(releases, list):
        raise Refused("the supercronic release list is not an array")
    usable = []
    for release in releases:
        if not isinstance(release, dict):
            raise Refused("a supercronic release is not an object")
        tag = release.get("tag_name")
        if (
            isinstance(tag, str)
            and re.fullmatch(r"v[0-9]+(?:\.[0-9]+){1,2}", tag)
            and not release.get("draft")
            and not release.get("prerelease")
        ):
            usable.append(release)
    if not usable:
        raise Refused("no stable supercronic release was published")
    latest = max(usable, key=lambda item: numeric(item["tag_name"]))
    tag = latest["tag_name"]
    assets = latest.get("assets")
    if not isinstance(assets, list):
        raise Refused(f"supercronic {tag} lists no assets")
    sums = {}
    for arch in ("amd64", "arm64"):
        name = f"supercronic-linux-{arch}"
        urls = [
            asset.get("browser_download_url")
            for asset in assets
            if isinstance(asset, dict) and asset.get("name") == name
        ]
        if len(urls) != 1 or not isinstance(urls[0], str):
            raise Refused(f"supercronic {tag} has no single {name} asset")
        url = urls[0]
        expected = f"https://github.com/{SUPERCRONIC_REPO}/releases/download/{tag}/{name}"
        if url != expected:
            raise Refused(f"untrusted supercronic download URL: {url}")
        sums[arch] = hashlib.sha256(fetch_bytes(url)).hexdigest()
        if not CHECKSUM.match(sums[arch]):
            raise Refused(f"supercronic {arch} digest is malformed")
    return tag, sums


def npm_latest(package: str) -> str:
    """The stable version npm currently publishes on the `latest` dist-tag."""
    encoded = urllib.parse.quote(package, safe="@")
    metadata = fetch_json(f"https://registry.npmjs.org/{encoded}/latest")
    if not isinstance(metadata, dict):
        raise Refused(f"npm registry response for {package} is not an object")
    if metadata.get("name") != package:
        raise Refused(f"npm registry returned the wrong package for {package}")
    if metadata.get("deprecated"):
        raise Refused(f"npm latest version for {package} is deprecated")
    version = metadata.get("version")
    if not isinstance(version, str) or not NPM_STABLE.match(version):
        raise Refused(f"npm latest version for {package} is not stable: {version!r}")
    return version


def npm_versions() -> dict[str, str]:
    """Resolve every direct runtime package through its public `latest` tag."""
    return {package: npm_latest(package) for package in DIRECT_NPM_PACKAGES}


def numeric(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in tag.lstrip("v").split("."))


def emit(name: str, value: str, out: Path | None) -> None:
    line = f"{name}={value}"
    if out is None:
        print(line)
        return
    with out.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


PINS = {
    "uptime_version": re.compile(r"(?m)^ARG UPTIME_KUMA_VERSION=(?P<v>\S+)$"),
    "uptime_digest": re.compile(
        r"(?m)^FROM louislam/uptime-kuma:\$\{UPTIME_KUMA_VERSION\}@(?P<v>sha256:[0-9a-f]{64})$"
    ),
    "supercronic_version": re.compile(
        r"(?m)^ARG SUPERCRONIC_URL=https://github\.com/aptible/supercronic/releases/download/v(?P<v>\S+)/supercronic-linux-\$\{TARGETARCH\}$"
    ),
    "supercronic_sha_amd64": re.compile(r"(?m)^ARG SUPERCRONIC_SHA256_amd64=(?P<v>[0-9a-f]{64})$"),
    "supercronic_sha_arm64": re.compile(r"(?m)^ARG SUPERCRONIC_SHA256_arm64=(?P<v>[0-9a-f]{64})$"),
}

REWRITES = {
    "uptime_version": "ARG UPTIME_KUMA_VERSION={value}",
    "uptime_digest": "FROM louislam/uptime-kuma:${{UPTIME_KUMA_VERSION}}@{value}",
    "supercronic_version": (
        "ARG SUPERCRONIC_URL=https://github.com/aptible/supercronic/releases/"
        "download/v{value}/supercronic-linux-${{TARGETARCH}}"
    ),
    "supercronic_sha_amd64": "ARG SUPERCRONIC_SHA256_amd64={value}",
    "supercronic_sha_arm64": "ARG SUPERCRONIC_SHA256_arm64={value}",
}

NPM_PATTERNS = {
    package: re.compile(
        rf"(?m)^        {re.escape(package)}@(?P<v>[0-9]+\.[0-9]+\.[0-9]+)[ \t]*\\$"
    )
    for package in DIRECT_NPM_PACKAGES
}

NPM_OVERRIDE_PATTERNS = {
    package: re.compile(
        rf'(?m)^        "overrides\.{re.escape(package)}\.tar='
        rf'(?P<v>[0-9]+\.[0-9]+\.[0-9]+)"[ \t]*\\$'
    )
    for package in TAR_OVERRIDE_PACKAGES
}

NPM_WS_OVERRIDE_PATTERNS = {
    package: re.compile(
        rf'(?m)^        "overrides\[{re.escape(package)}\]\.ws='
        rf'(?P<v>[0-9]+\.[0-9]+\.[0-9]+)"[ \t]*\\$'
    )
    for package in WS_OVERRIDE_PACKAGES
}

NPM_REWRITES = {
    package: f"        {package}@{{value}} \\" for package in DIRECT_NPM_PACKAGES
}

NPM_OVERRIDE_REWRITES = {
    package: f'        "overrides.{package}.tar={{value}}" \\'
    for package in TAR_OVERRIDE_PACKAGES
}

NPM_WS_OVERRIDE_REWRITES = {
    package: f'        "overrides[{package}].ws={{value}}" \\'
    for package in WS_OVERRIDE_PACKAGES
}


def current() -> dict[str, str]:
    """The five pins as the Dockerfile states them today."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    found = {}
    for name, pattern in PINS.items():
        matches = pattern.findall(text)
        if len(matches) != 1:
            raise Refused(f"{DOCKERFILE} names {name} {len(matches)} times, expected once")
        found[name] = matches[0]
    return found


def current_npm(
    text: str | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """The direct npm pins and installer-only tar overrides in the Dockerfile."""
    if text is None:
        text = DOCKERFILE.read_text(encoding="utf-8")
    direct: dict[str, str] = {}
    for package, pattern in NPM_PATTERNS.items():
        matches = pattern.findall(text)
        if len(matches) != 1:
            raise Refused(f"{DOCKERFILE} names npm package {package} {len(matches)} times, expected once")
        direct[package] = matches[0]
    overrides: dict[str, str] = {}
    for package, pattern in NPM_OVERRIDE_PATTERNS.items():
        matches = pattern.findall(text)
        if len(matches) != 1:
            raise Refused(f"{DOCKERFILE} names tar override {package} {len(matches)} times, expected once")
        overrides[package] = matches[0]
    ws_overrides: dict[str, str] = {}
    for package, pattern in NPM_WS_OVERRIDE_PATTERNS.items():
        matches = pattern.findall(text)
        if len(matches) != 1:
            raise Refused(f"{DOCKERFILE} names ws override {package} {len(matches)} times, expected once")
        ws_overrides[package] = matches[0]
    expected_tar = direct["tar"]
    divergent = {package: value for package, value in overrides.items() if value != expected_tar}
    if divergent:
        raise Refused(f"{DOCKERFILE} tar overrides disagree with tar {expected_tar}: {divergent}")
    expected_ws = direct["ws"]
    divergent_ws = {
        package: value for package, value in ws_overrides.items() if value != expected_ws
    }
    if divergent_ws:
        raise Refused(
            f"{DOCKERFILE} ws overrides disagree with ws {expected_ws}: {divergent_ws}"
        )
    return direct, overrides, ws_overrides


def parse_npm_versions(raw: str) -> dict[str, str]:
    """Validate the compact JSON emitted by the workflow resolver."""
    if len(raw.encode("utf-8")) > 16 * 1024:
        raise Refused("npm version JSON is oversized")
    try:
        values = json.loads(raw)
    except json.JSONDecodeError as error:
        raise Refused(f"npm version JSON is malformed: {error}") from error
    if not isinstance(values, dict):
        raise Refused("npm version JSON is not an object")
    if set(values) != set(DIRECT_NPM_PACKAGES):
        missing = sorted(set(DIRECT_NPM_PACKAGES) - set(values))
        extra = sorted(set(values) - set(DIRECT_NPM_PACKAGES))
        raise Refused(f"npm version JSON keys differ (missing={missing}, extra={extra})")
    for package, version in values.items():
        if not isinstance(version, str) or not NPM_STABLE.match(version):
            raise Refused(f"npm package {package} has invalid version {version!r}")
    return values


def valid(name: str, value: str) -> bool:
    if name == "uptime_version":
        return bool(VERSION.match(value))
    if name == "uptime_digest":
        return bool(DIGEST.match(value))
    if name == "supercronic_version":
        return bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", value))
    return bool(CHECKSUM.match(value))


def bump_kind(name: str, have: str, want: str) -> str:
    """How much a single changed pin moved, from the pinned value's view."""
    if name not in ("uptime_version", "supercronic_version", *DIRECT_NPM_PACKAGES):
        return "patch"
    old = re.split(r"[-+]", have, maxsplit=1)[0].split(".")
    new = re.split(r"[-+]", want, maxsplit=1)[0].split(".")
    old_num = tuple(int(part) for part in old)
    new_num = tuple(int(part) for part in new)
    if new_num < old_num:
        return "downgrade"
    if "-" in want:
        return "prerelease"
    if new_num[:1] != old_num[:1]:
        return "major"
    if new_num[:2] != old_num[:2]:
        return "minor"
    return "patch"


ORDER = {"patch": 0, "minor": 1, "major": 2, "prerelease": 3, "downgrade": 4}


def compare_npm(
    want: dict[str, str], have: tuple[dict[str, str], dict[str, str], dict[str, str]]
) -> tuple[bool, str]:
    """Compare direct packages and keep every nested override tied to its pin."""
    direct, overrides, ws_overrides = have
    changed = False
    biggest = "patch"
    for package in DIRECT_NPM_PACKAGES:
        value = want[package]
        if direct[package] == value:
            print(f"ok   npm {package}")
            continue
        kind = bump_kind(package, direct[package], value)
        if kind == "downgrade":
            print(f"ok   npm {package} {direct[package]} is ahead of latest {value}")
            continue
        changed = True
        print(f"diff npm {package}: {direct[package]} -> {value}")
        biggest = max(biggest, kind, key=lambda item: ORDER[item])
    expected_tar = want["tar"]
    if bump_kind("tar", direct["tar"], expected_tar) == "downgrade":
        for package in TAR_OVERRIDE_PACKAGES:
            print(f"ok   npm override {package}.tar follows ahead-of-latest tar {direct['tar']}")
        return changed, biggest
    for package in TAR_OVERRIDE_PACKAGES:
        if overrides[package] == expected_tar:
            print(f"ok   npm override {package}.tar")
            continue
        changed = True
        print(f"diff npm override {package}.tar: {overrides[package]} -> {expected_tar}")
        kind = bump_kind("tar", overrides[package], expected_tar)
        biggest = max(biggest, kind, key=lambda item: ORDER[item])
    expected_ws = want["ws"]
    if bump_kind("ws", direct["ws"], expected_ws) == "downgrade":
        for package in WS_OVERRIDE_PACKAGES:
            print(f"ok   npm override {package}.ws follows ahead-of-latest ws {direct['ws']}")
    else:
        for package in WS_OVERRIDE_PACKAGES:
            if ws_overrides[package] == expected_ws:
                print(f"ok   npm override {package}.ws")
                continue
            changed = True
            print(f"diff npm override {package}.ws: {ws_overrides[package]} -> {expected_ws}")
            kind = bump_kind("ws", ws_overrides[package], expected_ws)
            biggest = max(biggest, kind, key=lambda item: ORDER[item])
    return changed, biggest


def compare(
    want: dict[str, str], npm_want: dict[str, str] | None, out: Path | None
) -> int:
    have = current()
    changed = False
    biggest = "patch"
    for name in PINS:
        if not valid(name, want[name]):
            raise Refused(f"{name} has an invalid value: {want[name]!r}")
        if have[name] == want[name]:
            print(f"ok   {name}")
            continue
        changed = True
        print(f"diff {name}: {have[name]} -> {want[name]}")
        kind = bump_kind(name, have[name], want[name])
        biggest = max(biggest, kind, key=lambda item: ORDER[item])
    if npm_want is not None:
        npm_changed, npm_bump = compare_npm(npm_want, current_npm())
        changed = changed or npm_changed
        biggest = max(biggest, npm_bump, key=lambda item: ORDER[item])
    emit("changed", "true" if changed else "false", out)
    emit("bump", biggest, out)
    return 0


def apply(
    want: dict[str, str], npm_want: dict[str, str] | None, out: Path | None
) -> int:
    text = DOCKERFILE.read_text(encoding="utf-8")
    for name, pattern in PINS.items():
        value = want[name]
        if not valid(name, value):
            raise Refused(f"{name} has an invalid value: {value!r}")
        replacement = REWRITES[name].format(value=value)
        text, count = pattern.subn(replacement, text, count=1)
        if count != 1:
            raise Refused(f"{DOCKERFILE} no longer names {name} exactly once")
    if npm_want is not None:
        current_direct, _, _ = current_npm(text)
        for package in DIRECT_NPM_PACKAGES:
            if bump_kind(package, current_direct[package], npm_want[package]) == "downgrade":
                raise Refused(f"refusing to downgrade npm package {package}")
        for package in DIRECT_NPM_PACKAGES:
            replacement = NPM_REWRITES[package].format(value=npm_want[package])
            text, count = NPM_PATTERNS[package].subn(lambda _: replacement, text, count=1)
            if count != 1:
                raise Refused(f"{DOCKERFILE} no longer names npm package {package} exactly once")
        for package in TAR_OVERRIDE_PACKAGES:
            replacement = NPM_OVERRIDE_REWRITES[package].format(value=npm_want["tar"])
            text, count = NPM_OVERRIDE_PATTERNS[package].subn(lambda _: replacement, text, count=1)
            if count != 1:
                raise Refused(f"{DOCKERFILE} no longer names tar override {package} exactly once")
        for package in WS_OVERRIDE_PACKAGES:
            replacement = NPM_WS_OVERRIDE_REWRITES[package].format(value=npm_want["ws"])
            text, count = NPM_WS_OVERRIDE_PATTERNS[package].subn(
                lambda _: replacement, text, count=1
            )
            if count != 1:
                raise Refused(f"{DOCKERFILE} no longer names ws override {package} exactly once")
    DOCKERFILE.write_text(text, encoding="utf-8")
    print(f"updated {DOCKERFILE}")
    emit("applied", "true", out)
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="upstream_deps.py")
    parser.add_argument("--github-output", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("resolve")
    for name in ("compare", "apply"):
        sub = commands.add_parser(name)
        for pin in PINS:
            sub.add_argument(f"--{pin.replace('_', '-')}", required=True)
        sub.add_argument("--npm-versions-json")
    args = parser.parse_args(argv)
    if args.command == "resolve":
        version = upstream_release()
        tag, sums = supercronic_release()
        packages = npm_versions()
        values = {
            "uptime_version": version,
            "uptime_digest": release_digest(version),
            "supercronic_version": tag.lstrip("v"),
            "supercronic_sha_amd64": sums["amd64"],
            "supercronic_sha_arm64": sums["arm64"],
        }
        for name, value in values.items():
            emit(name, value, args.github_output)
        emit(
            "npm_versions",
            json.dumps(packages, separators=(",", ":"), sort_keys=True),
            args.github_output,
        )
        return 0
    want = {name: getattr(args, name) for name in PINS}
    npm_want = (
        parse_npm_versions(args.npm_versions_json)
        if args.npm_versions_json is not None
        else None
    )
    if args.command == "compare":
        return compare(want, npm_want, args.github_output)
    return apply(want, npm_want, args.github_output)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        sys.exit(1)
