"""The names of the readers a target's table may give, for the check of the table (tak/profiles/profilecheck.py).

A reader is how tak reads what a command printed; each kind lives next to the code that uses it, above the profiles
(tak/testing/readers.py is the table of them all). The check of a profile's table runs when the profile loads, under all of
them, and needs only the names: they are written here a second time, in the order the readers' own tables hold
them (the check's sentences print them), and tests/profiles/test_reader_names.py holds each equal to its table.
"""

BUILD = ("regex", "text")                           # tak/run/build.py BUILD_READERS
TEST = ("junit",)                                   # tak/testing/translated/junit.py TEST_PARSERS
LIST = ("node_list_junit", "junit_list")            # tak/testing/translated/testmap.py PARSERS (the target's list readers)
SYMBOLS = ("tak_json",)                             # tak/testing/target/symbols.py PARSERS
# the one reader of a package list tak has (tak/run/targetpkgs.py reads with it); a profile's own is {"cmd"}
PACKAGE_READERS = ("json",)
