#include <stdio.h>
#define KEPT1 1

typedef struct { int x; } kept2;

static int kept3(int x);

static int kept3(int x) { return hidden(x); }

/* kept4 has a doc comment. */
int
kept4(const char *s, ...)
{
    /* hidden */
    if (s) {
        return hidden(s);
    }
    return 0;
}

int (*kept5(int x))(void) { return hidden(x); }

int kept6[] = { 1, 2 };
