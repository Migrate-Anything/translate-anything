import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:tiny_calc/calc.dart';

void main(List<String> args) {
  if (args.isEmpty) {
    stderr.writeln('usage: ${p.basename(Platform.script.path)} LIST');
    exit(2);
  }
  try {
    print(show(args.first));
  } on FormatException catch (e) {
    stderr.writeln('error: ${e.message}');
    exit(1);
  }
}
