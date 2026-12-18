"""
Mirrors the download files currently served by the OpenProt API into a GitHub release of this repo,
and marks that release as "Latest".

The release tag is the openProtRelease found in the API's metadata, so the API decides what "current" is.
Re-running is safe: assets already uploaded are skipped.
"""
import json
import os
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


def uploaded_assets(release):
    """Assets fully uploaded, by name. Leftovers of interrupted uploads are deleted, to be uploaded again."""

    def all_assets():
        url = f"https://api.github.com/repos/{REPO}/releases/{release['id']}/assets?per_page=100"
        while url:
            res = GITHUB.get(url)
            res.raise_for_status()
            yield from res.json()
            url = res.links.get("next", {}).get("url")

    def delete(asset):
        GITHUB.delete(f"https://api.github.com/repos/{REPO}/releases/assets/{asset['id']}").raise_for_status()

    assets = {}
    for a in all_assets():
        if a["state"] == "uploaded":
            assets[a["name"]] = a["browser_download_url"]
        else:
            delete(a)
    return assets


def upload(release, name, file, content_type):
    upload_url = release["upload_url"].split("{")[0]
    res = GITHUB.post(upload_url, params={"name": name}, data=file, headers={"Content-Type": content_type})
    res.raise_for_status()
    return res.json()["browser_download_url"]


def mirror_from_api(release, assets, sn, name, content_type):
    """Returns the asset's download URL, uploading it from the API if it isn't in the release yet."""

    if name in assets:
        return assets[name]

    print(f"uploading {name}", flush=True)

    with tempfile.TemporaryFile() as tmp:
        with requests.get(f"{API}/{sn}/downloads/{name}", stream=True) as res:
            res.raise_for_status()
            for chunk in res.iter_content(chunk_size=1024 * 1024):
                tmp.write(chunk)
        tmp.seek(0)
        return upload(release, name, tmp, content_type)


def main():

    metadata_by_species = {sn: api_metadata(sn) for sn in SPECIES}

    versions = {f["openProtRelease"] for files in metadata_by_species.values() for f in files}
    if len(versions) != 1:
        raise Exception(f"the API serves more than one openProtRelease: {versions}")

    [version] = versions
    tag = f"openprot-{version}"
    release = release_for_tag(tag)
    assets = uploaded_assets(release)

    for sn, files in metadata_by_species.items():
        for f in files:
            f["zipUrl"] = mirror_from_api(release, assets, sn, f"{f['fileName']}.zip", "application/zip")
            mirror_from_api(release, assets, sn, f"{f['fileName']}.readme.html", "text/html")

    # uploaded last: its presence means the release is complete
    if "metadata.json" not in assets:
        upload(release, "metadata.json", json.dumps(metadata_by_species, indent=4).encode(), "application/json")

    GITHUB.patch(
        f"https://api.github.com/repos/{REPO}/releases/{release['id']}", json={"make_latest": "true"}
    ).raise_for_status()

    print(f"{tag} is complete and marked Latest")


if __name__ == "__main__":
    main()
