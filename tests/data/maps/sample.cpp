#include <vector>
namespace kept1 {
template <typename T>
class Kept2 : public Base<T> {
public:
    Kept2() = default;
    explicit Kept2(int x) : x_(x) { hidden(x); }
    ~Kept2() { hidden(); }
    int kept3() const { return hidden(); }
    virtual void kept4() = 0;
    Kept2 &operator=(const Kept2 &other) { return hidden(other); }
private:
    int x_ = 0;
};
template <typename T>
auto kept5(T x) -> decltype(x) {
    // hidden
    return hidden(x);
}
int kept6(int x) try { return hidden(x); } catch (...) { return hidden(0); }
auto kept7 = [](int x) { return hidden(x); };
struct Kept8 { int kept9() { return hidden(); } };
}
