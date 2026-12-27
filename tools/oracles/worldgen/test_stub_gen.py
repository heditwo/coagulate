"""Unit tests for stub_gen.py: pinned sources are verified before use, and the provenance header."""
import hashlib
import os
import tempfile
import unittest

import stub_gen as g

HEADER = "/*\n * Copyright (c) 2016, 2024, Intel Corporation. All rights reserved.\n * GPL-2.0 text\n */"


class SourceTests(unittest.TestCase):
    def test_pinned_revision_and_urls(self):
        self.assertRegex(g.REVISION, r"^[0-9a-f]{40}$")
        self.assertIn(g.REVISION, g.RAW_BASE)
        for name, sha in g.SOURCES.values():
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
            self.assertTrue(name.startswith("stubGenerator_x86_64_"))

    def test_wrong_checksum_is_refused(self):
        with self.assertRaises(g.SourceError):
            g.verified(b"not the file", "x.cpp", "0" * 64)
        data = b"exact"
        self.assertEqual(g.verified(data, "x.cpp", hashlib.sha256(data).hexdigest()), "exact")

    def test_missing_or_changed_local_source_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(g.SourceError):
                g.load_sources(d)
            for name, _ in g.SOURCES.values():
                with open(os.path.join(d, name), "w") as f:
                    f.write(HEADER)
            with self.assertRaises(g.SourceError):
                g.load_sources(d)

    def test_downloaded_source_is_verified_before_it_is_kept(self):
        old_home = os.environ.get("HOME")
        with tempfile.TemporaryDirectory() as d:
            os.environ["HOME"] = d
            try:
                with self.assertRaises(g.SourceError):
                    g.load_sources(None, fetch=lambda url: b"tampered")
                cache = os.path.join(d, ".cache/coagulate/openjdk", g.REVISION)
                self.assertEqual([f for f in os.listdir(cache)], [])
            finally:
                if old_home is not None:
                    os.environ["HOME"] = old_home


class HeaderTests(unittest.TestCase):
    def test_upstream_header_is_kept_exactly(self):
        text = HEADER + "\n\n#include \"x.hpp\"\n"
        self.assertEqual(g.upstream_header(text), HEADER)
        with self.assertRaises(g.SourceError):
            g.upstream_header("int x;")

    def test_provenance_names_commit_path_checksum_and_notice(self):
        sources = {"sin": HEADER + "\n"}
        lines = g.provenance(sources, ["sin"], "what")
        text = "\n".join(lines)
        self.assertIn("commit " + g.REVISION, text)
        self.assertIn("src/hotspot/cpu/x86/stubGenerator_x86_64_sin.cpp, SHA-256 " + g.SOURCES["sin"][1], text)
        for line in HEADER.split("\n"):
            self.assertIn(("// " + line).rstrip(), lines)


if __name__ == "__main__":
    unittest.main()