"""The names of the readers, written once more for the check of a profile's table (tak/profiles/readernames.py): each
list is its readers' own table, in the same order (the check's sentences print the names in that order)."""

from tak.profiles import readernames
from tak.testing import readers
from tak.testing.target import symbols


def test_the_names_the_profile_check_has_are_the_readers_tak_has():
    assert list(readernames.BUILD) == readers.names("build", "target")
    assert list(readernames.TEST) == readers.names("test", "target")
    assert list(readernames.LIST) == readers.names("list", "target")
    assert list(readernames.PACKAGE_READERS) == readers.names("packages", "target")
    assert list(readernames.SYMBOLS) == list(symbols.PARSERS)
