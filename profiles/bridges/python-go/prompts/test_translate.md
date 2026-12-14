- `assert a == b` → `if a != b { t.Errorf(...) }`; `pytest.mark.parametrize` → table + `t.Run`; `pytest.raises` →
  check the error; `capsys`/`capfd` output checks → call the program's run function with buffers.
