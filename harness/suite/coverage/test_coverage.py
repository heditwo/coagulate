import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from harness.suite.coverage import changes, prepare, recording, report
from harness.suite.lab import check_coverage, check_recordings


class CoverageTests(unittest.TestCase):
    def test_class_delta(self):
        def run(count):
            metric = {"line": {"covered": count, "missed": 6 - count}}
            return {"version": "v", "classes": {"world.A": metric, "other.B": metric}}
        self.assertEqual(list(changes.changes(run(1), run(5), "world.")), [(4, "world.A")])
        self.assertEqual(list(changes.changes(run(1), run(1), "world.")), [])
        with self.assertRaisesRegex(ValueError, "No classes"):
            list(changes.changes(run(1), run(1), "missing."))
        with self.assertRaises(ValueError):
            list(changes.changes(run(1), run(1) | {"version": "other"}, ""))

    def test_class_changes_do_not_double_count_shared_lines(self):
        def report_with(count):
            entry = {"line": {"covered": count, "missed": 2 - count}}
            return {"version": "v", "classes": {"world.A": entry, "world.A$Nested": entry,
                                                 "world.B": {"line": {"covered": 0, "missed": 0}}},
                    "packages": {"world": entry}}

        before, after = report_with(0), report_with(1)
        self.assertEqual(sum(n for n, _ in changes.changes(before, after, "world.")), 2)
        self.assertEqual(changes.package_delta(before, after, "world."), 1)
        self.assertEqual(changes.package_delta(after, before, ""), -1)
        self.assertIsNone(changes.package_delta(before, after, "world.A"))
        with self.assertRaisesRegex(ValueError, "packages"):
            changes.package_delta(before, after | {"packages": {}}, "world.")
        for bad in (True, -1, 0.0, 2):
            after["packages"]["world"]["line"]["missed"] = bad
            with self.assertRaises(ValueError):
                changes.package_delta(before, after, "world.")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    @patch("urllib.request.urlopen")
    def test_install_verifies_download_and_reuses_cache(self, fetch):
        path = self.root / "suite/jacoco.jar"
        args = path, "agent", "runtime", hashlib.sha256(b"good").hexdigest()
        fetch.side_effect = [io.BytesIO(b"bad"), io.BytesIO(b"good")]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            prepare.install(*args)
        self.assertFalse(path.exists())
        prepare.install(*args)
        prepare.install(*args)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(path.read_bytes(), b"good")

    def test_cached_bundle_and_filter(self):
        data = io.BytesIO()
        keep = "net/minecraft/server/Example$Nested.class"
        with ZipFile(data, "w") as jar:
            for name in (keep, "net/minecraftx/Test.class", "net/minecraft/data.json"):
                jar.writestr(name, b"example")
        outer = self.root / "jars" / report.VERSION / "server.jar"
        outer.parent.mkdir(parents=True)
        with ZipFile(outer, "w") as jar:
            jar.writestr("META-INF/" + report.INNER, data.getvalue())
        target = self.root / "filtered.jar"
        with patch.object(report, "SHA256", hashlib.sha256(data.getvalue()).hexdigest()):
            report.filter_classes(report.server_bytes(self.root), target)
        with ZipFile(target) as filtered:
            self.assertEqual(filtered.namelist(), [keep])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            report.server_bytes(self.root)

    def test_missing_recordings(self):
        with self.assertRaisesRegex(ValueError, "No .exec"):
            report.report(self.root)
        (self.root / "one.exec").write_bytes(b"recording")
        (self.root / "two.exec").touch()
        with self.assertRaisesRegex(ValueError, "empty recording"):
            report.report(self.root)

    def test_coverage_replay_requires_all_and_only_requested_cases(self):
        cases = self.root / "cases"
        directory = self.root / "record"
        cases.mkdir()
        directory.mkdir()
        with self.assertRaisesRegex(ValueError, "JaCoCo recordings"):
            check_recordings(directory)
        (cases / "one.json").touch()
        (cases / "two.json").touch()
        (directory / "one.exec").touch()
        with self.assertRaisesRegex(ValueError, "two"):
            check_recordings(directory)
        (directory / "two.exec").touch()
        (directory / "three.exec").touch()
        with self.assertRaisesRegex(ValueError, "three"):
            check_recordings(directory)

    def test_one_session_and_executed_minecraft_probes_per_file(self):
        header = bytes.fromhex("01c0c0100710 0001 61 0000000000000001 0000000000000002")
        cls = bytes.fromhex("11 123456789abcdef0 000f") + b"net/minecraft/A"
        valid = header + cls + b"\x03\x04"
        a, b = self.root / "one.exec", self.root / "two.exec"
        a.write_bytes(valid)
        self.assertEqual(recording.session(a), (b"a", 1, 2))
        b.write_bytes(valid.replace(header, header[:-1] + b"\x03"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            recording.check_sessions([a, b])
        b.write_bytes(header.replace(b"a", b"b") + cls + b"\x81\x01" + bytes(16) + b"\x01")
        recording.check_sessions([a, b])
        for invalid in (valid + valid, header + cls + b"\x03\x00", header + cls + b"\x03\x80",
                        valid.replace(b"net/", b"bad/"), header + cls + b"\xff" * 5,
                        header + cls + b"\xff\xff\xff\xff\x07", valid + b"\x11"):
            b.write_bytes(invalid)
            with self.assertRaises(ValueError):
                recording.check_sessions([a, b])
        for size in range(len(valid)):
            b.write_bytes(valid[:size])
            with self.subTest(size=size), self.assertRaises(ValueError):
                recording.session(b)

    def test_session_names_must_match_java_encoding_and_xml(self):
        path = self.root / "name.exec"
        header = bytes.fromhex("01c0c0100710")
        tail = bytes.fromhex("0000000000000001 0000000000000002 11 123456789abcdef0 000f") + b"net/minecraft/A\x01\x01"
        def write(name):
            path.write_bytes(header + len(name).to_bytes(2, "big") + name + tail)

        write(bytes.fromhex("eda0bd edb880"))
        self.assertEqual(recording.session(path), ("\U0001f600".encode(), 1, 2))
        for name in (b"", b"\0", b"\xc0\x80", b"\xff", b"\xed\xa0\xbd", b"\xef\xbf\xbe", b"\xf0\x9f\x98\x80"):
            write(name)
            with self.subTest(name=name), self.assertRaises(ValueError):
                recording.check_sessions([path])

    def test_report_must_cover_the_recorded_sessions(self):
        cases = self.root / "cases"
        cases.mkdir()
        (cases / "one.json").touch()
        directory = self.root / "record"
        directory.mkdir()
        header = bytes.fromhex("01c0c0100710 0001 61 0000000000000001 0000000000000002")
        cls = bytes.fromhex("11 123456789abcdef0 000f") + b"net/minecraft/A"
        (directory / "one.exec").write_bytes(header + cls + b"\x03\x04")
        xml = directory / "coverage.xml"
        session = '<sessioninfo id="a" start="1" dump="2"/>'
        method = '<counter type="METHOD" covered="1" missed="0"/><counter type="INSTRUCTION" covered="1" missed="0"/>'
        totals = method + '<counter type="CLASS" covered="1" missed="0"/>'
        document = (f'<report>{session}<package name="net/minecraft"><class name="net/minecraft/A">'
                    f'<method name="run" desc="()V">{method}</method>{totals}</class>'
                    f'{totals}</package>{totals}</report>')
        xml.write_text(document)
        report.summarize(directory, {b"a": (1, 2)})
        report.publish(directory)
        check_coverage(directory)
        for replacement in ("", session * 2, session.replace('"a"', '"b"'),
                            session.replace('"1"', '"0"'), session.replace('"2"', '"3"')):
            xml.write_text(document.replace(session, replacement))
            with self.assertRaisesRegex(ValueError, "sessions"):
                check_coverage(directory)
        xml.write_text(document + "trailing")
        with self.assertRaisesRegex(ValueError, "Invalid JaCoCo"):
            check_coverage(directory)
        xml.write_text(document.replace("</package>" + totals, "</package>" + totals.replace('covered="1"', 'covered="2"')))
        with self.assertRaisesRegex(ValueError, "server total"):
            check_coverage(directory)
        xml.write_text(document)
        path = directory / "summary.json"
        summary = json.loads(path.read_text())
        for count in (True, 1.0):
            summary["classes"]["net.minecraft.A"]["method"]["covered"] = count
            path.write_text(json.dumps(summary))
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "summary"):
                check_coverage(directory)
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "summary"):
            check_coverage(directory)

    def test_totals_without_classes(self):
        (self.root / "coverage.xml").write_text('<report><counter type="CLASS" covered="1" missed="0"/></report>')
        with self.assertRaisesRegex(ValueError, "No net.minecraft"):
            report.summarize(self.root)

    def test_publish_rejects_ambiguous_summary_and_invalid_class_counts(self):
        path = self.root / "summary.json"
        path.write_text('{"totals": {}, "totals": {}}')
        with self.assertRaisesRegex(ValueError, "Duplicate field"):
            report.publish(self.root)
        counts = {"line": {"covered": 1, "missed": 0}}
        for name, values in (("example.A", {"line": {"covered": True, "missed": 0}}),
                             ("other.B", counts), ("example.C", {"branch": counts["line"]})):
            path.write_text(json.dumps({"totals": counts, "packages": {"example": counts},
                                        "classes": {name: values}}))
            with self.subTest(name=name), self.assertRaises(ValueError):
                report.publish(self.root)
        self.assertFalse((self.root / "index.html").exists())

    def test_partial_lines_and_overloads(self):
        xml = self.root / "coverage.xml"
        xml.write_text("""<report><package name="net/minecraft"><class name="net/minecraft/A">
          <method name="run" desc="()V" line="5">
            <counter type="METHOD" covered="1" missed="0"/>
            <counter type="INSTRUCTION" covered="2" missed="1"/>
            <counter type="LINE" covered="1" missed="0"/>
          </method>
          <method name="run" desc="(I)V">
            <counter type="METHOD" covered="0" missed="1"/>
            <counter type="INSTRUCTION" covered="0" missed="4"/>
            <counter type="LINE" covered="0" missed="1"/>
          </method>
          <method name="done" desc="()V">
            <counter type="METHOD" covered="1" missed="0"/>
            <counter type="LINE" covered="1" missed="0"/>
            <counter type="INSTRUCTION" covered="2" missed="0"/>
          </method>
          <counter type="LINE" covered="2" missed="1"/>
          <counter type="CLASS" covered="1" missed="0"/>
          <counter type="METHOD" covered="2" missed="1"/>
          <counter type="INSTRUCTION" covered="4" missed="5"/></class>
          <counter type="METHOD" covered="2" missed="1"/>
          <counter type="INSTRUCTION" covered="4" missed="5"/>
          <counter type="CLASS" covered="1" missed="0"/>
          <counter type="LINE" covered="2" missed="1"/></package>
          <counter type="METHOD" covered="2" missed="1"/>
          <counter type="INSTRUCTION" covered="4" missed="5"/>
          <counter type="LINE" covered="2" missed="1"/>
          <counter type="CLASS" covered="1" missed="0"/></report>""")
        report.summarize(self.root)
        summary = json.loads((self.root / "summary.json").read_text())
        self.assertEqual(summary["packages"]["net.minecraft"]["line"]["covered"], 2)
        self.assertIn("net.minecraft.A", summary["classes"])
        report.publish(self.root)
        html = (self.root / "index.html").read_text()
        self.assertIn("net.minecraft.A.run(I)V", html)
        self.assertNotIn("net.minecraft.A.run()V", html)
        _, gaps = report.report_data(self.root)
        report.check_gaps(self.root, gaps)
        path = self.root / "gaps.csv"
        lines = path.read_text().splitlines(keepends=True)
        for altered in (lines[:-1], lines + lines[-1:], [lines[0], *reversed(lines[1:])],
                        [lines[0], lines[1].replace("run", "other"), *lines[2:]]):
            path.write_text("".join(altered))
            with self.assertRaisesRegex(ValueError, "coverage gaps|Coverage gaps"):
                report.check_gaps(self.root, gaps)
        self.assertIn("<th>A</th>", html)
        with (self.root / "gaps.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([row["descriptor"] for row in rows], ["(I)V", "()V"])
        self.assertEqual(rows[1]["first_line"], "5")
        original = xml.read_text()
        line = '<counter type="LINE" covered="2" missed="1"/>'
        shared = original.replace(line, '<counter type="LINE" covered="1" missed="0"/>')
        xml.write_text(shared)
        self.assertEqual(report.summarize(self.root)["line"], {"covered": 1, "missed": 0})
        for altered in (original.replace(line, "", 1),
                        original.replace(line, '<counter type="LINE" covered="3" missed="0"/>', 1),
                        original.replace(line + "</package>", "</package>"),
                        original.replace(line, '<counter type="LINE" covered="1" missed="1"/>', 1),
                        original.replace(line, '<counter type="LINE" covered="0" missed="1"/>')):
            xml.write_text(altered)
            with self.assertRaisesRegex(ValueError, "Inconsistent JaCoCo counts.*line"):
                report.report_data(self.root)
        counter = '<counter type="INSTRUCTION" covered="4" missed="5"/>'
        for altered in (original.replace(counter, counter * 2, 1),
                        original.replace('type="METHOD" covered="1"', 'type="METHOD" covered="0"'),
                        original.replace('type="CLASS" covered="1"', 'type="CLASS" covered="2"'),
                        original.replace(counter, "", 1),
                        original.replace('missed="1"', 'missed="-1"', 1),
                        original.replace('desc="(I)V"', 'desc="()V"'),
                        original.replace("net/minecraft/A", "net/other/A"),
                        original.replace("</class>", '</class><class name="net/minecraft/A"/>'),
                        original.replace("</package>", '</package><package name="net/minecraft"/>')):
            xml.write_text(altered)
            with self.assertRaisesRegex(ValueError, "JaCoCo"):
                report.report_data(self.root)
        xml.write_text("<report/>")
        with self.assertRaisesRegex(ValueError, "No net.minecraft"):
            report.summarize(self.root)
