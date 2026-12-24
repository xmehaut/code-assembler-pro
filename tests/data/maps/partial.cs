static class Kept1
{
    // Each branch ends the expression: there is no saying which one is the body
    static object? Kept2() =>
#if FEATURE
        new Kept3 { Kept4 = null };
#else
        null;
#endif

    static int Kept5() => hidden();
}
