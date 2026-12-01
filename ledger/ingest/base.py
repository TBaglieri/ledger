"""The common parser interface. One concrete subclass per source format."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar

from ledger.ingest.models import ParsedStatement

REPO_ROOT = Path(__file__).resolve().parents[2]


class BaseStatementParser(ABC):
    """A parser recognises one statement layout and turns it into a ParsedStatement.

    Subclasses must be pure: no network or database access. Anything they cannot interpret
    with rules goes into ParsedStatement.unparsed_sections instead of being guessed.
    """

    name: ClassVar[str] = "base"
    file_type: ClassVar[str] = ""

    @abstractmethod
    def can_parse(self, path: Path) -> bool:
        """Cheap sniff (extension + header/first page). Must not raise on foreign files."""

    @abstractmethod
    def parse(self, path: Path) -> ParsedStatement:
        """Parse the whole file."""

    def parse_many(self, path: Path) -> list[ParsedStatement]:
        """Every statement in the file, one per account. Most layouts hold one account;
        multi-account exports (Fidelity, SnapTrade, ...) override this."""
        return [self.parse(path)]

    @staticmethod
    def display_path(path: Path) -> str:
        """Repo-relative path ('fixtures/statements/x.pdf') when inside the repo, else as given."""
        try:
            return Path(path).resolve().relative_to(REPO_ROOT).as_posix()
        except ValueError:
            return str(path)
