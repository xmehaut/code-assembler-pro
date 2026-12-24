// A macro that isn't in capitals is not seen: the class is taken for a
// function. It must not be emptied, and the map says that it is partial. Neither
// parser understands the usual guard of `extern "C"` either.
#ifdef __cplusplus
extern "C" {
#endif
int kept6(void);
#ifdef __cplusplus
}
#endif
namespace kept1 {
class kept_api Kept2 {
 public:
  virtual void kept3() = 0;
  int kept4() const { return kept5_; }
  int kept5_;
};
}
