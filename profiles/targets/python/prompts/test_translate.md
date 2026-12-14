- One file `tests/test_<name>.py` per source test file. Either a `unittest.TestCase` class with one
  `def test_<source case name>(self)` per source case (setUp/tearDown, setUpClass for a fixture), or plain
  `def test_<source case name>():` functions with `assert` (a parametrised case: one function per case, or a loop
  inside one test with a message per value). The kit's runner names a method `Class > method` and a function by its
  name. pytest is a package: no fixtures, no `pytest.raises` (use `self.assertRaises` or try/except).
- Import the package as a caller does (`from calc import add`); data files by a path from the target root.
- Never call `sys.exit` in a test, never print instead of checking.
