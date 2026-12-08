#!/usr/bin/env python3
# Prints an aggregate of every surefire/failsafe XML report in the tree:
# per-module counts, a grand total, and every skipped test grouped by reason.
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

reports = glob.glob("**/target/surefire-reports/TEST-*.xml", recursive=True)
reports += glob.glob("**/target/failsafe-reports/TEST-*.xml", recursive=True)

BARE_REASONS = ("assumption is not true", "no reason reported", "Assumption failed: assumption is not true")
COVERAGE_NOTES = (
    ("OpenSsl", "[netty-tcnative/OpenSSL is not loadable with this leg's tcnative classifier; "
                "the OpenSSL variants run on the -Pboringssl legs]"),
    ("SslProvider.OPENSSL", "[netty-tcnative/OpenSSL is not loadable with this leg's tcnative classifier; "
                            "the OpenSSL variants run on the -Pboringssl legs]"),
    ("isWindows()).isTrue", "[Windows-only test; runs on the windows-x86_64-java11-boringssl leg]"),
)
_assume_index = None
_class_index = {}


def assumption_in_source(cls, method):
    """A bare JUnit assumption carries no message: quote the assume* call from the test method, or
    else from the test class / its superclasses (e.g. a buffer factory that assumes a capacity)."""
    global _assume_index
    if _assume_index is None:
        _assume_index = {}
        sig = re.compile(r"void\s+(\w+)\s*\(")
        ext = re.compile(r"class\s+(\w+)[^{]*?\bextends\s+(\w+)")
        for src in glob.glob("**/src/test/java/**/*.java", recursive=True):
            try:
                text = open(src, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            lines = text.splitlines()
            m = ext.search(text)
            first = next((l.strip() for l in lines if "assume" in l and not l.strip().startswith("import")), None)
            _class_index[os.path.basename(src)[:-5]] = (m.group(2) if m else None,
                                                        "%s: %s" % (os.path.basename(src), first) if first else None)
            for i, line in enumerate(lines):
                m = sig.search(line)
                if not m or m.group(1) in _assume_index:
                    continue
                assumes = []
                for body in lines[i + 1:i + 40]:
                    if sig.search(body):
                        break
                    if "assume" in body:
                        assumes.append(body.strip())
                if assumes:
                    _assume_index[m.group(1)] = "%s: %s" % (os.path.basename(src), " ".join(assumes[:3]))
    found = _assume_index.get(re.sub(r"[\[({].*$", "", method))
    seen = set()
    while not found and cls and cls not in seen:
        seen.add(cls)
        cls, found = _class_index.get(cls, (None, None))
    return found


modules = defaultdict(lambda: [0, 0, 0, 0])  # run, failures, errors, skipped
skipped = defaultdict(list)
failed = []
for path in sorted(reports):
    module = path.replace("\\", "/").split("/target/")[0] or "."
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        print("unparseable report %s: %s" % (path, exc))
        continue
    for case in root.iter("testcase"):
        name = "%s.%s" % (case.get("classname", "?").rsplit(".", 1)[-1], case.get("name", "?"))
        counts = modules[module]
        counts[0] += 1
        if case.find("failure") is not None:
            counts[1] += 1
            failed.append("%s: %s" % (module, name))
        elif case.find("error") is not None:
            counts[2] += 1
            failed.append("%s: %s" % (module, name))
        else:
            skip = case.find("skipped")
            if skip is not None:
                counts[3] += 1
                reason = (skip.get("message") or (skip.text or "").strip() or "no reason reported")
                reason = " ".join(reason.split())[:160]
                if reason in BARE_REASONS or "Expecting value to be" in reason:
                    found = assumption_in_source(case.get("classname", "").rsplit(".", 1)[-1], case.get("name", ""))
                    if found:
                        detail = reason if "Expecting" in reason else "assumption not met"
                        reason = detail + " -> " + " ".join(found.split())[:220]
                for needle, note in COVERAGE_NOTES:
                    if sys.platform != "win32" and needle in reason:
                        reason += " " + note
                        break
                skipped[reason].append(name)

print("==================== SEAL TEST SUMMARY ====================")
total = [0, 0, 0, 0]
for module in sorted(modules):
    c = modules[module]
    total = [a + b for a, b in zip(total, c)]
    print("%-45s run=%d passed=%d failures=%d errors=%d skipped=%d"
          % (module, c[0], c[0] - c[1] - c[2] - c[3], c[1], c[2], c[3]))
print("TOTAL: tests run=%d, passed=%d, failures=%d, errors=%d, skipped=%d (from %d report files)"
      % (total[0], total[0] - total[1] - total[2] - total[3], total[1], total[2], total[3], len(reports)))
if failed:
    print("FAILED TESTS:")
    for line in failed:
        print("  " + line)
print("SKIPPED TESTS BY REASON (%d reasons):" % len(skipped))
for reason, names in sorted(skipped.items(), key=lambda kv: -len(kv[1])):
    shown = ", ".join(sorted(set(names))[:12])
    more = len(set(names)) - 12
    print("  [%d] %s -> %s%s" % (len(names), reason, shown, (" (+%d more)" % more) if more > 0 else ""))
if os.path.isdir("testsuite-http2/target"):
    try:
        specs = re.findall(r"<excludeSpec>(.*?)</excludeSpec>", open("testsuite-http2/pom.xml").read())
        print("h2spec: specs reported as failed-but-ignored are the %d known deviations upstream lists in "
              "testsuite-http2/pom.xml <excludeSpecs> (e.g. %s)" % (len(specs), "; ".join(specs[:3])))
    except OSError:
        pass
print("===========================================================")
sys.exit(0)
