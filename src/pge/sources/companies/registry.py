"""The list of companies and how donors' self-reported employers map to them.

The list lives in ``seeds/companies/companies.csv``: slug, display name,
sector, and the employer spellings that count as that company. An alias
ending in ``*`` also matches longer names that begin with it ("GOOGLE*"
takes "GOOGLE CLOUD"); without it only the exact name matches, which is
what short or ordinary words need ("APPLE" must not take "APPLE VALLEY
SCHOOL DISTRICT").
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

REGISTRY = Path("seeds/companies/companies.csv")
_SUFFIXES = {
    "INC", "LLC", "LLP", "LP", "LTD", "PLC", "CORP", "CORPORATION", "CO", "COMPANY",
    "COMPANIES", "NA", "USA", "US", "HOLDINGS", "GROUP",
}
_PUNCT = re.compile(r"[^A-Z0-9 \-]")


def normalize(employer: str) -> str:
    """``"Goldman, Sachs & Co."`` -> ``"GOLDMAN SACHS"``."""
    text = employer.upper().replace("&", " AND ").replace("/", " ")
    tokens = _PUNCT.sub("", text).split()
    while tokens and tokens[-1] in _SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


@dataclass(frozen=True)
class Company:
    slug: str
    name: str
    sector: str


class Matcher:
    """Maps an employer name to a company slug, or ``None``."""

    def __init__(self, path: Path = REGISTRY) -> None:
        self.companies: list[Company] = []
        self._exact: dict[str, str] = {}
        self._prefix: dict[str, str] = {}
        self._cache: dict[str, str | None] = {}
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                self.companies.append(Company(row["slug"], row["name"], row["sector"]))
                for alias in row["aliases"].split(";"):
                    alias = alias.strip()
                    key = normalize(alias.rstrip("*"))
                    self._exact[key] = row["slug"]
                    if alias.endswith("*"):
                        self._prefix[key] = row["slug"]

    def match(self, employer: str) -> str | None:
        if employer in self._cache:
            return self._cache[employer]
        name = normalize(employer)
        slug = self._exact.get(name)
        if slug is None:
            tokens = name.split()
            for n in range(min(len(tokens) - 1, 4), 0, -1):
                slug = self._prefix.get(" ".join(tokens[:n]))
                if slug:
                    break
        if len(self._cache) < 2_000_000:
            self._cache[employer] = slug
        return slug
