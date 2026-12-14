#!/usr/bin/env python3
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def extract_apps(patch_list):
    apps = {}
    skipped = []
    for patch in patch_list.get("patches", []):
        for compat in patch.get("compatiblePackages") or []:
            package = compat["packageName"]
            entry = apps.setdefault(package, {"name": None, "versions": set()})
            if compat.get("name") and not entry["name"]:
                entry["name"] = compat["name"]
            for target in compat.get("targets") or []:
                if target.get("version"):
                    entry["versions"].add(target["version"])
    seeded = []
    for package in sorted(apps):
        entry = apps[package]
        if not entry["versions"]:
            skipped.append(package)
            continue
        seeded.append({
            "name": entry["name"] or package,
            "package": package,
            "versions": sorted(entry["versions"]),
        })
    return seeded, skipped


def merge_seed(existing, seeded):
    by_package = {app["package"]: app for app in seeded}
    for app in existing:
        if app["package"] not in by_package:
            by_package[app["package"]] = app
    return sorted(by_package.values(), key=lambda app: app["name"].lower())


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("patch_list", help="path to a bundle patches-list.json")
    parser.add_argument("--apps", default=os.path.join(ROOT, "apps.json"))
    parser.add_argument("--no-keep-existing", action="store_true")
    args = parser.parse_args(argv)
    with open(args.patch_list, encoding="utf-8") as fh:
        patch_list = json.load(fh)
    seeded, skipped = extract_apps(patch_list)
    existing = []
    if not args.no_keep_existing and os.path.isfile(args.apps):
        with open(args.apps, encoding="utf-8") as fh:
            existing = json.load(fh).get("apps", [])
    apps = merge_seed(existing, seeded)
    with open(args.apps, "w", encoding="utf-8") as fh:
        json.dump({"apps": apps}, fh, indent=2)
        fh.write("\n")
    versions = sum(len(app["versions"]) for app in apps)
    print(f"bundle {patch_list.get('version')}: {len(seeded)} apps seeded, "
          f"{len(apps)} apps / {versions} versions in {args.apps}")
    for package in skipped:
        print(f"skipped (any-version targets only): {package}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
