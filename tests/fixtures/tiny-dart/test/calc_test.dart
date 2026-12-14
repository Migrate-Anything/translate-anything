import 'package:test/test.dart';
import 'package:tiny_calc/calc.dart';

// not an import: import 'package:not_a_package/x.dart';
const note = "import 'package:also_not/y.dart';";

void main() {
  test('sums a list', () {
    expect(sum('1, 2,3'), equals(6));
    expect(showTotal(-4), equals('-4'));
  });

  test('a bad number throws', () {
    expect(() => sum('1,x'), throwsFormatException);
    expect(note, isNotEmpty);
  });
}
