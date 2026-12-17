// A minimal test framework for the firmware's host unit tests: TEST registers
// a function, CHECK and CHECK_EQ record failures and keep going.
#pragma once

#include <cstdio>
#include <sstream>
#include <string>
#include <type_traits>
#include <vector>

namespace check {

struct TestCase {
  const char* name;
  void (*fn)();
};

inline std::vector<TestCase>& registry() {
  static std::vector<TestCase> tests;
  return tests;
}

inline int& failures() {
  static int count = 0;
  return count;
}

struct Registrar {
  Registrar(const char* name, void (*fn)()) { registry().push_back({name, fn}); }
};

template <typename T>
std::string show(const T& value) {
  std::ostringstream out;
  if constexpr (sizeof(T) == 1 && std::is_integral_v<T>) {
    out << static_cast<int>(value);
  } else {
    out << value;
  }
  return out.str();
}

inline void fail(const char* file, int line, const std::string& what) {
  ++failures();
  std::fprintf(stderr, "  FAIL %s:%d: %s\n", file, line, what.c_str());
}

}  // namespace check

#define TEST(name)                                                  \
  static void name();                                               \
  static const check::Registrar name##_registrar(#name, &name);     \
  static void name()

#define CHECK(cond)                                         \
  do {                                                      \
    if (!(cond)) check::fail(__FILE__, __LINE__, #cond);    \
  } while (0)

#define CHECK_EQ(actual, expected)                                                      \
  do {                                                                                  \
    const auto& check_a = (actual);                                                     \
    const auto& check_e = (expected);                                                   \
    if (!(check_a == check_e)) {                                                        \
      check::fail(__FILE__, __LINE__,                                                   \
                  std::string(#actual " == " #expected ": got ") + check::show(check_a) + \
                      ", expected " + check::show(check_e));                            \
    }                                                                                   \
  } while (0)
