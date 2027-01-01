#!/usr/bin/env python3
"""Local self-test for generate_sbom.py (standard library only; no network).

Run:
  python3 .github/actions/release-provenance/test_generate_sbom.py
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GENERATOR = os.path.join(HERE, "generate_sbom.py")
SERIAL = re.compile(
    r"^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
SAMPLES = {
    "eikogram-0.2.0.gem": b"gem bytes\n",
    "eikogram_emf-0.1.0-py3-none-any.whl": b"wheel bytes\n",
    "vectory-0.13.7.tar.gz": b"tar gz bytes\n",
    "lens-core-v1.2.3.tgz": b"tgz bytes\n",
    'notes-"quoted"-1.0.0.txt': b"plain bytes\n",
    "caf\u00e9-1.0.0.tgz": b"unicode bytes\n",
}


class GenerateSbomTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory(
            prefix="release-provenance-sbom-"
        )
        self.addCleanup(self.tempdir.cleanup)
        self.workspace = self.tempdir.name
        self.staging = os.path.join(self.workspace, "release-artifacts")
        os.makedirs(self.staging)
        for name, data in SAMPLES.items():
            with open(os.path.join(self.staging, name), "wb") as handle:
                handle.write(data)
        self.env = {
            **os.environ,
            "GITHUB_REPOSITORY": "claricle/eikogram",
            "GITHUB_REF_NAME": "v0.2.0",
            "GITHUB_SHA": "0123456789abcdef0123456789abcdef01234567",
            "GITHUB_ACTION_REF": "0123456789abcdef0123456789abcdef01234567",
        }
        self.output = os.path.join("release-artifacts", "sbom.cdx.json")

    def generate(self, output=None, env=None, check=True):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                GENERATOR,
                "--staging",
                "release-artifacts",
                "--output",
                output or self.output,
            ],
            cwd=self.workspace,
            env=env or self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def read_output(self, output=None):
        path = os.path.join(self.workspace, output or self.output)
        with open(path, "rb") as handle:
            return handle.read()

    def load_output(self):
        return json.loads(self.read_output().decode("utf-8"))

    def test_output_is_deterministic_and_valid(self):
        self.generate()
        first = self.read_output()
        self.generate()
        second = self.read_output()
        self.assertEqual(first, second)

        document = self.load_output()
        self.assertEqual(document["bomFormat"], "CycloneDX")
        self.assertEqual(document["specVersion"], "1.5")
        self.assertEqual(document["version"], 1)
        self.assertRegex(document["serialNumber"], SERIAL)
        self.assertNotIn("timestamp", document["metadata"])
        self.assertNotIn("dependencies", document)
        self.assertEqual(
            document["metadata"]["component"],
            {
                "type": "application",
                "name": "claricle/eikogram",
                "version": "v0.2.0",
            },
        )
        self.assertEqual(
            document["metadata"]["tools"],
            {
                "components": [
                    {
                        "type": "application",
                        "name": "release-provenance",
                        "version": self.env["GITHUB_ACTION_REF"],
                    }
                ]
            },
        )
        names = [component["name"] for component in document["components"]]
        self.assertEqual(names, sorted(SAMPLES))
        self.assertNotIn("sbom.cdx.json", names)

        by_name = {component["name"]: component
                   for component in document["components"]}
        for name, data in SAMPLES.items():
            component = by_name[name]
            self.assertEqual(component["type"], "file")
            self.assertEqual(
                component["hashes"],
                [{"alg": "SHA-256",
                  "content": hashlib.sha256(data).hexdigest()}],
            )
            properties = {
                prop["name"]: prop["value"]
                for prop in component["properties"]
            }
            self.assertEqual(
                properties["release-provenance:size"], str(len(data))
            )
            self.assertEqual(
                properties["release-provenance:path"],
                "release-artifacts/" + name,
            )

        self.assertEqual(by_name["eikogram-0.2.0.gem"]["group"], "eikogram")
        self.assertEqual(by_name["eikogram-0.2.0.gem"]["version"], "0.2.0")
        self.assertEqual(
            by_name["eikogram_emf-0.1.0-py3-none-any.whl"]["group"],
            "eikogram_emf",
        )
        self.assertEqual(
            by_name["eikogram_emf-0.1.0-py3-none-any.whl"]["version"],
            "0.1.0",
        )
        self.assertEqual(by_name["vectory-0.13.7.tar.gz"]["group"], "vectory")
        self.assertEqual(
            by_name["vectory-0.13.7.tar.gz"]["version"], "0.13.7"
        )
        self.assertEqual(by_name["lens-core-v1.2.3.tgz"]["group"], "lens-core")
        self.assertEqual(by_name["lens-core-v1.2.3.tgz"]["version"], "1.2.3")
        self.assertNotIn("group", by_name['notes-"quoted"-1.0.0.txt'])

    def test_dotfiles_are_not_components(self):
        hidden = os.path.join(self.staging, ".hidden")
        with open(hidden, "wb") as handle:
            handle.write(b"hidden\n")
        self.generate()
        names = [component["name"]
                 for component in self.load_output()["components"]]
        self.assertEqual(names, sorted(SAMPLES))

    def test_version_falls_back_to_sha(self):
        env = dict(self.env)
        env.pop("GITHUB_REF_NAME")
        self.generate(env=env)
        self.assertEqual(
            self.load_output()["metadata"]["component"]["version"],
            env["GITHUB_SHA"],
        )

    def test_serial_tracks_artifact_content(self):
        self.generate()
        before = self.load_output()["serialNumber"]
        with open(
            os.path.join(self.staging, "eikogram-0.2.0.gem"), "ab"
        ) as handle:
            handle.write(b"changed\n")
        self.generate()
        after = self.load_output()["serialNumber"]
        self.assertNotEqual(before, after)
        self.assertRegex(after, SERIAL)

    def test_missing_repository_fails(self):
        env = dict(self.env)
        env.pop("GITHUB_REPOSITORY")
        result = self.generate(env=env, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("repository is required", result.stderr)


if __name__ == "__main__":
    unittest.main()
