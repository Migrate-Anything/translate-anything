import 'dart:math' as math;

String showTotal(int x) => x < 0 ? '-${math.max(x, -x)}' : '$x';
