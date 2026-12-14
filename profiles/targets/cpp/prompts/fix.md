- One test, by hand (from the target root): `python3 <kit>/profiles/targets/cpp/runner/tak_ctest.py --cc c++ --std
  c++17 --exts .cpp,.cc,.cxx --tests tests --only '<test file>#test_name'`.
- No stubs left, no library beyond the standard library (std_only) or `.tak/deps/DEPS.md` and ROOT `extra_packages`.
