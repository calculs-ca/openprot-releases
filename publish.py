"""
Publishes the download files served by the OpenProt API as the GitHub release of a version (tag v{major}.{minor}),
and marks it as "Latest".

The given version must be the one the API serves. Re-running for the same version replaces all the release's assets.

usage: python publish.py v2.2
"""
import json
import os
import re
import sys
import tempfile

import requests

API = "https://api.openprot.org/api/2.0"
SPECIES = ["HS", "PT", "RN", "MM", "BT", "OA", "XT", "DR", "DM", "CE", "AT", "SC"]

REPO = os.environ["GITHUB_REPOSITORY"]
GITHUB = requests.Session()
GITHUB.headers.update({
    "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
    "Accept": "application/vnd.github+json"
})


def api_metadata(sn):
    res = requests.get(f"{API}/{sn}/downloads")
    res.raise_for_status()
    return res.json()


def release_for_tag(tag):

    res = GITHUB.get(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")
    if res.status_code == 404:
        res = GITHUB.post(f"https://api.github.com/repos/{REPO}/releases", json={"tag_name": tag, "name": tag})
    res.raise_for_status()
    return res.json()


def existing_asset_ids(release):

    def all_assets():
        url = f"https://api.github.com/repos/{REPO}/releases/{release['id']}/assets?per_page=100"
        while url:
            res = GITHUB.get(url)
            res.raise_for_status()
            yield from res.json()
            url = res.links.get("next", {}).get("url")

    return {a["name"]: a["id"] for a in all_assets()}


def replace_asset(release, asset_ids, name, file, content_type):
    """Uploads the file as the release's asset of that name, deleting the previous one. Returns its download URL."""

    if name in asset_ids:
        GITHUB.delete(f"https://api.github.com/repos/{REPO}/releases/assets/{asset_ids[name]}").raise_for_status()

    print(f"uploading {name}", flush=True)
    upload_url = release["upload_url"].split("{")[0]
    res = GITHUB.post(upload_url, params={"name": name}, data=file, headers={"Content-Type": content_type})
    res.raise_for_status()
    return res.json()["browser_download_url"]


def replace_asset_from_api(release, asset_ids, sn, name, content_type):
    with tempfile.TemporaryFile() as tmp:
        with requests.get(f"{API}/{sn}/downloads/{name}", stream=True) as res:
            res.raise_for_status()
            for chunk in res.iter_content(chunk_size=1024 * 1024):
                tmp.write(chunk)
        tmp.seek(0)
        return replace_asset(release, asset_ids, name, tmp, content_type)


def publish(tag):

    if not re.fullmatch(r"v\d+\.\d+", tag):
        sys.exit(f"version must look like v2.2, got {tag}")

    metadata_by_species = {sn: api_metadata(sn) for sn in SPECIES}

    api_versions = {f["openProtRelease"] for files in metadata_by_species.values() for f in files}
    expected = tag[1:].replace(".", "_")
    if api_versions != {expected}:
        sys.exit(f"the API serves openProtRelease {api_versions}, not {expected}, nothing published")

    release = release_for_tag(tag)
    asset_ids = existing_asset_ids(release)

    for sn, files in metadata_by_species.items():
        for f in files:
            f["zipUrl"] = replace_asset_from_api(release, asset_ids, sn, f"{f['fileName']}.zip", "application/zip")
            replace_asset_from_api(release, asset_ids, sn, f"{f['fileName']}.readme.html", "text/html")

    replace_asset(release, asset_ids, "metadata.json", json.dumps(metadata_by_species, indent=4).encode(), "application/json")

    GITHUB.patch(
        f"https://api.github.com/repos/{REPO}/releases/{release['id']}", json={"make_latest": "true"}
    ).raise_for_status()

    print(f"{tag} published and marked Latest")


if __name__ == "__main__":
    publish(sys.argv[1])
