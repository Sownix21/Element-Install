import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("bundle_inputs", Path(__file__).resolve().parents[1] / "scripts/bundle_inputs.py")
inputs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inputs)
notes_spec = importlib.util.spec_from_file_location("release_notes", Path(spec.origin).with_name("release_notes.py"))
notes = importlib.util.module_from_spec(notes_spec)
with patch.dict(sys.modules, {"bundle_inputs": inputs}):
    notes_spec.loader.exec_module(notes)


class ReleaseDetection(unittest.TestCase):
    def test_release_notes_include_changes_without_repack_noise(self):
        with tempfile.TemporaryDirectory() as tmp:
            folders = [Path(tmp) / name for name in ("old", "new")]
            for folder in folders:
                folder.mkdir()
                chart = folder / "chart.tgz"
                with tarfile.open(chart, "w:gz") as tar:
                    for name in ("values.yaml", "templates/" + folder.name + ".yaml"):
                        entry = tarfile.TarInfo("matrix-stack/" + name)
                        entry.size = 3
                        tar.addfile(entry, io.BytesIO(folder.name.encode()))
                files = [dict(name="chart.tgz", role="chart-ess", sha256=inputs.digest(chart.read_bytes())),
                         dict(name="web.tgz", role="image-ess", ref="web:1", sha256=folder.name, source_digest="same")]
                manifest = dict(tag=folder.name, files=files, source_commit="abc", architectures=["amd64"],
                                versions=dict(ess="1.0", cert_manager="1", helm="3", k3s="1"))
                (folder / "manifest.json").write_text(json.dumps(manifest))
            title, body = notes.render(*folders)
            self.assertIn("matrix-stack/values.yaml", title)
            self.assertIn("Removed `matrix-stack/templates/old.yaml`", body)
            self.assertIn("Added `matrix-stack/templates/new.yaml`", body)
            self.assertNotIn("web.tgz", body)
            self.assertIn("Initial bundle", notes.render(None, folders[1])[1])

    def test_chart_changes(self):
        def signature(revision="a", docs="guide", template="enabled", extra=None):
            files = {"Chart.yaml": f"version: 1.2.3-sha{revision * 12}\n", "README.md": docs,
                     "ci/fixture.yaml": docs, "templates/pod.yaml": template, **(extra or {})}
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "chart.tgz"
                with tarfile.open(path, "w:gz") as tar:
                    for name, value in files.items():
                        entry = tarfile.TarInfo("matrix-stack/" + name)
                        entry.size = len(value)
                        tar.addfile(entry, io.BytesIO(value.encode()))
                return inputs.chart_digest(path, snapshot=True)
        baseline = signature()
        self.assertEqual(baseline, signature(revision="b", docs="edited"))
        self.assertNotEqual(baseline, signature(template="disabled"))
        self.assertNotEqual(baseline, signature(extra={"configs/new": "setting"}))

    def test_repacked_images_and_legacy_manifests(self):
        versions = dict(k3s="v1", helm="v3", cert_manager="v1")
        image = dict(role="image-ess", arch="amd64", ref="a:1", sha256="archive-a", source_digest="image-a")
        identity = inputs.identity(versions, [image])
        self.assertEqual(identity, inputs.identity(versions, [dict(image, sha256="archive-b")]))
        self.assertNotEqual(identity, inputs.identity(versions, [dict(image, source_digest="image-b")]))
        self.assertNotEqual(identity, inputs.identity(versions, [image, dict(image, arch="arm64")]))
