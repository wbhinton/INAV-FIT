// Runs every registered host test; exit code 1 if any check failed.
#include <cstdio>

#include "check.h"

int main() {
  for (const auto& test : check::registry()) {
    const int before = check::failures();
    test.fn();
    std::printf("%s %s\n", check::failures() == before ? "ok  " : "FAIL", test.name);
  }
  std::printf("%zu tests, %d failed checks\n", check::registry().size(), check::failures());
  return check::failures() == 0 ? 0 : 1;
}
