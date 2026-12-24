#ifndef KEPT_H
#define KEPT_H

struct KEPT_API kept1 {
  int kept2;
  void (*kept3)(void);
};
union KEPT_API kept4 { int kept5; float kept6; };
enum KEPT_API kept7 { kept8, kept9 };
struct KEPT_FLAGS { unsigned KEPT10 : 3; };
typedef struct kept11 kept12;

static inline int kept13(int x) { return hidden(x); }
int kept14(struct kept1 *kept15);

#endif
