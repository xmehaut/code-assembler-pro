// A header of C++: `.h` is read as C first, which takes its namespace and its
// classes for functions.
#include <string>

extern "C" {
int kept1(const char* name);
}

namespace kept2 {

class KEPT_EXPORT Kept3 {
 public:
  virtual bool kept4(const char* name) = 0;
  void kept5();
  int kept6() const { return hidden(); }
  explicit operator bool() const { return hidden(); }

 private:
  int kept7;
};

class KEPT_EXPORT Kept8 final : public Kept3 {
 public:
  bool kept4(const char* name) override;
  static Kept8* kept9(int kept10) { return hidden(kept10); }
};

struct KEPT_EXPORT(default) Kept11 { int kept12; };

class KEPT Kept13 final {};
class KEPT final { int kept14() { return hidden(); } };

inline Kept3::operator int() const { return hidden(); }

}  // namespace kept2
