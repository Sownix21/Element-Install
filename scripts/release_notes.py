"""Describe changes between the actual packages offered to two installations."""
import json
import os
import sys
from pathlib import Path

from bundle_inputs import chart_files, digest


def inventory(root):
    manifest = json.loads((root / "manifest.json").read_text())
    charts, assets = {}, {}
    for item in manifest["files"]:
        role = item["role"]
        if role in ("chart-ess", "chart-cm"):
            archive = root / item["name"]
            if archive.parent != root or digest(archive.read_bytes()) != item["sha256"]:
                raise ValueError(f"Invalid chart archive: {archive}")
            prefix = "matrix-stack" if role == "chart-ess" else "cert-manager"
            files = chart_files(archive, role == "chart-ess")
            charts.update({f"{prefix}/{name}": checksum for name, checksum in files.items()})
        else:
            assets[item["name"]] = item.get("source_digest") or item["sha256"]
    return manifest, charts, assets


def changes(previous, current):
    result = []
    for name in sorted(previous.keys() | current.keys()):
        if name not in previous:
            result.append(("Added", name))
        elif name not in current:
            result.append(("Removed", name))
        elif previous[name] != current[name]:
            result.append(("Updated", name))
    return result


def render(old_dir, new_dir):
    new, charts, assets = inventory(new_dir)
    if old_dir is None:
        old, old_charts, old_assets = {}, {}, {}
    else:
        old, old_charts, old_assets = inventory(old_dir)
    versions = new["versions"]
    chart_changes = changes(old_charts, charts)
    asset_changes = changes(old_assets, assets)
    names = [name for _, name in chart_changes if name.startswith("matrix-stack/")]
    names.sort(key=lambda name: (name != "matrix-stack/values.yaml", name.endswith("/Chart.yaml"), name))
    names.extend(name for _, name in chart_changes if name.startswith("cert-manager/"))
    names.extend(name for _, name in asset_changes)
    shown = names[:2] if len(", ".join(names[:2])) <= 115 else names[:1]
    headline = ", ".join(shown)
    if len(names) > len(shown):
        headline += f" +{len(names) - len(shown)} more"
    title = f"ESS {versions['ess']} — " + (headline or "Dependency versions")
    lines = ["## Changed files", ""]
    if old:
        repo = os.environ.get("GITHUB_REPOSITORY", "Sownix21/Element-Install")
        lines += [f"Compared with [the previous bundle](https://github.com/{repo}/releases/tag/{old['tag']}).", ""]
    else:
        lines += ["Initial bundle.", ""]
    for action, name in chart_changes:
        if name.startswith("matrix-stack/") and name in shown:
            lines.append(f"- {action} `{name}`")
    changed_names = {name for action, name in asset_changes if action != "Removed"}
    images = sorted({item["ref"] for item in new["files"] if item.get("ref") and item["name"] in changed_names})
    for ref in images:
        lines.append(f"- `{ref}`")
    if images or chart_changes:
        lines.append("")
    for heading, items in (("Chart files", chart_changes), ("Binaries and image archives", asset_changes)):
        if items:
            lines += [f"<details><summary>{heading} ({len(items)})</summary>", ""]
            for action, name in items:
                safe = name.replace("`", "'").replace("\n", " ").replace("\r", " ")
                lines.append(f"- {action} `{safe}`")
            lines += ["", "</details>", ""]
    lines += ["### Included versions", ""]
    for key, label in (("ess", "ESS"), ("cert_manager", "cert-manager"), ("k3s", "K3s"), ("helm", "Helm")):
        before = old.get("versions", {}).get(key)
        after = versions[key]
        change = f"`{before}` → " if before and before != after else ""
        lines.append(f"- {label} {change}`{after}`")
    lines += ["", "Linux platforms — " + ", ".join(new["architectures"]),
              "", f"[Element source](https://github.com/element-hq/ess-helm/tree/{new['source_commit']}/charts/matrix-stack)"]
    return title.replace("\n", " ").replace("\r", " "), "\n".join(lines) + "\n"


if __name__ == "__main__":
    old_dir = Path(sys.argv[1])
    title, notes = render(old_dir if old_dir.exists() else None, Path(sys.argv[2]))
    Path(sys.argv[3]).write_text(notes, encoding="utf-8")
    print(title)
