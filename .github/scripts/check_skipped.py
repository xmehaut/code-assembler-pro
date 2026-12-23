"""
Fail unless a pytest run skipped exactly the expected number of tests.

    python .github/scripts/check_skipped.py pytest.xml 1

One skip is expected (the optional tree-sitter test, see AGENTS.md). Two
would mean that a test stopped running without anyone noticing. An `xfail`
test is reported as skipped too, but it does run: it doesn't count.
"""
import sys
import xml.etree.ElementTree as ET


def main() -> int:
    report, expected = sys.argv[1], int(sys.argv[2])
    skipped = [case for case in ET.parse(report).getroot().iter("testcase")
               if case.find("skipped[@type='pytest.skip']") is not None]
    print(f"{len(skipped)} skipped, {expected} expected")
    for case in skipped:
        print(f"  {case.get('classname')}::{case.get('name')}: "
              f"{case.find('skipped').get('message')}")
    return 0 if len(skipped) == expected else 1


if __name__ == "__main__":
    sys.exit(main())
