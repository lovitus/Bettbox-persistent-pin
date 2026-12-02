"""Select published Bettbox releases and mirror their update channel."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote


UPSTREAM = "appshubcc/Bettbox"
# Upstream publication of v1.20.1, the last mirrored stable at rollout.
TRACK_FROM = "2026-11-25T07:29:16Z"


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, encoding="utf-8")


def releases(repo):
    rows = gh("api", "--paginate", f"repos/{repo}/releases?per_page=100", "--jq",
              ".[] | {tag_name, prerelease, draft, published_at} | @json")
    return [json.loads(row) for row in rows.splitlines()]


def upstream_release(tag):
    endpoint = "tags/" + quote(tag, safe="") if tag else "latest"
    release = json.loads(gh("api", f"repos/{UPSTREAM}/releases/{endpoint}", "--jq",
                            "{tag_name, prerelease, draft}"))
    if release["draft"] or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]*", release["tag_name"]):
        raise ValueError(f"Expected a published Bettbox release, got {release['tag_name']!r}")
    return release


def mirrored(release, downstream):
    return any(not other["draft"] and other["tag_name"] == release["tag_name"]
               and other["prerelease"] == release["prerelease"] for other in downstream)


def pending_tags(upstream, downstream):
    pending = [r for r in upstream if not r["draft"] and r["published_at"] >= TRACK_FROM
               and not mirrored(r, downstream)]
    return [r["tag_name"] for r in sorted(pending, key=lambda r: (r["published_at"], r["tag_name"]))]


def latest_stable(tag, downstream):
    # The app uses vX.Y.Z both for comparing stable versions and naming downloads.
    def version(name):
        match = re.fullmatch(r"v([0-9]+)[.]([0-9]+)[.]([0-9]+)", name)
        return tuple(map(int, match.groups())) if match else ()

    current = [version(r["tag_name"]) for r in downstream if not r["draft"] and not r["prerelease"]]
    return bool(version(tag)) and version(tag) >= max(current, default=())


def publish(repo, tag, prerelease, commit):
    upstream = upstream_release(tag)
    if upstream["prerelease"] != prerelease:
        raise ValueError(f"Upstream changed the release channel for {tag} during the build")
    downstream = releases(repo)
    title = f"Bettbox {tag} · persistent pin"
    existing = next((r for r in downstream if r["tag_name"] == tag), None)
    if existing is None:
        gh("release", "create", tag, "--repo", repo, "--draft", "--target", commit,
           "--title", title, "--notes-file", "release.md")
    elif prerelease and not existing["prerelease"] and not existing["draft"]:
        # Withdraw the stable download before replacing its assets with preview builds.
        gh("release", "edit", tag, "--repo", repo, "--draft=true", "--prerelease=true", "--latest=false")
    # A failed initial upload leaves a draft, which discovery will retry.
    assets = sorted(str(p) for p in Path("dist").iterdir())
    gh("release", "upload", tag, *assets, "--repo", repo, "--clobber")
    latest = not prerelease and latest_stable(tag, downstream)
    gh("release", "edit", tag, "--repo", repo, "--draft=false", "--title", title,
       "--notes-file", "release.md", f"--prerelease={str(prerelease).lower()}",
       f"--latest={str(latest).lower()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("pending", "resolve", "publish"))
    command = parser.parse_args().command
    repo = os.environ["GITHUB_REPOSITORY"]
    if repo != "lovitus/Bettbox-persistent-pin":
        parser.error("This release workflow is restricted to lovitus/Bettbox-persistent-pin")
    if command == "pending":
        print(json.dumps(pending_tags(releases(UPSTREAM), releases(repo)), separators=(",", ":")))
    elif command == "resolve":
        release = upstream_release(os.environ.get("UPSTREAM_TAG"))
        build = (os.environ.get("FORCE_REBUILD") == "true" or os.environ.get("VALIDATION_ONLY") == "true"
                 or not mirrored(release, releases(repo)))
        print(f"tag={release['tag_name']}")
        print(f"prerelease={str(release['prerelease']).lower()}")
        print(f"should_build={str(build).lower()}")
    else:
        publish(repo, os.environ["RELEASE_TAG"], os.environ["PRERELEASE"] == "true", os.environ["GITHUB_SHA"])


if __name__ == "__main__":
    main()
