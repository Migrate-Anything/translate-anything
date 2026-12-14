/// Adds the numbers in a comma-separated list ("1,2,3" -> 6).
library;

import 'src/fmt.dart';

export 'src/fmt.dart' show showTotal;

int sum(String list) {
  var total = 0;
  for (final item in list.split(',')) {
    final v = int.tryParse(item.trim());
    if (v == null) throw FormatException('bad number: "$item"');
    total += v;
  }
  return total;
}

String show(String list) => showTotal(sum(list));
