#!/usr/bin/env python3
"""Adapt only reviewed upstream routing changes before replaying the four patches."""
from pathlib import Path
import subprocess

CORE = Path("core/Clash.Meta")
GROUP = CORE / "adapter/outboundgroup"
PATCHES = Path(__file__).resolve().parents[1] / "patches"


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected routing patch context: {old!r}")
    return text.replace(old, new)


def apply(number, exclude=None):
    patch, = PATCHES.glob(f"{number:04d}-*.patch")
    args = ["git", "am", "--3way", f"--directory={CORE.as_posix()}"]
    if exclude:
        args.append(f"--exclude={exclude.as_posix()}")
    subprocess.run([*args, str(patch)], check=True)


def amend(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "--", str(path)], check=True)
    subprocess.run(["git", "commit", "--amend", "--no-edit"], check=True)


url = GROUP / "urltest.go"
smart = '\t\tif pick := u.smartPick(proxies); pick != nil {\n\t\t\tu.fastNode = pick\n\t\t\treturn pick, nil\n\t\t}\n\n'
original = url.read_text(encoding="utf-8")
has_smart = "u.smartPick(" in original
if has_smart:
    # Replay against the same selection boundary as older tags, then restore the hook after pin handling.
    url.write_text(replace_once(original, smart, ""), encoding="utf-8", newline="\n")
    subprocess.run(["git", "apply", "--include=" + url.as_posix(), "--directory=core/Clash.Meta",
                    str(next(PATCHES.glob("0001-*.patch")))], check=True)
apply(1, url if has_smart else None)
if has_smart:
    amend(url, url.read_text(encoding="utf-8"))

fallback = GROUP / "fallback.go"
text = fallback.read_text(encoding="utf-8")
# The patched loop already checks every member. Avoid an unlocked reread of f.selected.
if "firstAliveProxy(proxies, f.testUrl)" in text:
    duplicate = '\tif f.selected != "" {\n\t\tif proxy := firstAliveProxy(proxies, f.testUrl); proxy != nil {\n\t\t\treturn proxy\n\t\t}\n\t}\n\n'
    amend(fallback, replace_once(text, duplicate, ""))

route = CORE / "hub/route/groups.go"
text = route.read_text(encoding="utf-8")
keep = 'if query.Get("keep-fixed") != "true" {'
apply(2, route if keep in text else None)
if keep in text:
    old = '\t\t\tselectAble.ForceSet("")\n\t\t\tcachefile.Cache().SetSelected(proxy.Name(), "")\n'
    guarded = '\t\t\tif pinAware, ok := proxy.Adapter().(outboundgroup.PersistentPinAware); !ok || !pinAware.PersistentPin() {\n'
    amend(route, replace_once(text, old, guarded + ''.join('\t' + line for line in old.splitlines(True)) + '\t\t\t}\n'))
if has_smart:
    boundary = "\t\tvar (\n\t\t\tfast         C.Proxy\n"
    hook = smart.replace("u.fastNode = pick", "u.setFastNode(pick)").replace("pick != nil {", "pick != nil && pick.AliveForTestUrl(u.testUrl) {")
    amend(url, replace_once(url.read_text(encoding="utf-8"), boundary, hook + boundary))
apply(3)
apply(4)
