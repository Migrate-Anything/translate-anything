require "minitest/autorun"
require "tiny_calc"

class TinyCalcTest < Minitest::Test
  # not an import: require "not_a_gem"
  NOTE = "require_relative 'not_a_file'"

  def test_sums_a_list
    assert_equal 6, TinyCalc.sum("1, 2,3")
    assert_equal "[1,2]", TinyCalc.to_json([1, 2])
  end

  def test_bad_number_raises
    assert_raises(TinyCalc::BadNumber) { TinyCalc.sum("1,x") }
    refute_empty NOTE
  end
end
