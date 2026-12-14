"""SIC divisions, from the two-digit major group (the U.S. SIC manual's division table, which
the SEC uses for its industry codes).

A code whose major group is not in a division (18, 19, 68, 69, 90, 98, or anything that is not
four digits) is not classified: it is reported as unclassified, never guessed.
"""

from __future__ import annotations

import re

DIVISIONS: tuple[tuple[str, str, range], ...] = (
    ("A", "Agriculture, Forestry and Fishing", range(1, 10)),
    ("B", "Mining", range(10, 15)),
    ("C", "Construction", range(15, 18)),
    ("D", "Manufacturing", range(20, 40)),
    ("E", "Transportation, Communications, Electric, Gas and Sanitary Services", range(40, 50)),
    ("F", "Wholesale Trade", range(50, 52)),
    ("G", "Retail Trade", range(52, 60)),
    ("H", "Finance, Insurance and Real Estate", range(60, 68)),
    ("I", "Services", range(70, 90)),
    ("J", "Public Administration", range(91, 98)),
    ("K", "Nonclassifiable Establishments", range(99, 100)),
)
DIVISION_NAMES = {code: name for code, name, _ in DIVISIONS}
_SIC = re.compile(r"^[0-9]{4}$")


def sic_division(sic_code: str | None) -> str | None:
    """The division letter for a four-digit SIC code, or None if it has none."""
    if sic_code is None or not _SIC.match(sic_code.strip()):
        return None
    major = int(sic_code.strip()[:2])
    for code, _, groups in DIVISIONS:
        if major in groups:
            return code
    return None
