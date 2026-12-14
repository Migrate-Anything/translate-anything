- One file `test/<name>_test.rb` per source test file: `require "minitest/autorun"`, `require "<gem name>"`, a class
  `<Name>Test < Minitest::Test` with one `def test_<source case name>` per source case (setup/teardown for a
  fixture). The kit's runner names a test `<Class> > test_x`. No RSpec (`describe`/`it`): a gem.
- Assertions: `assert_equal(expected, actual, msg)`, `assert_raises(Klass) { }`, `assert_nil`, `assert_in_delta`.
- Data files: by a path from the target root (`File.join(__dir__, "fixtures", ...)`). Never call `exit` in a test,
  never print instead of checking.
