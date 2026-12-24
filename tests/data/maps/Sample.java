package kept;

import java.util.function.Function;

/** Kept1 is a shape. */
public abstract class Kept1 implements Kept2 {
    static final int KEPT3 = 1;
    static { hidden(); }
    { hidden(); }

    public Kept1(int x) { hidden(x); }

    @Override
    public <T> T kept4(T x) throws Exception {
        // hidden
        return hidden(x);
    }

    abstract int kept5();

    Function<Integer, Integer> kept6 = x -> hidden(x);
    Function<Integer, Integer> kept7 = (x) -> { return hidden(x); };

    Function<Integer, Integer> kept13 = x -> switch (x) { case 1 -> hidden(x); default -> 0; };

    enum Kept8 {
        A { int kept9() { return hidden(); } };
        abstract int kept9();
    }

    record Kept10(int x) {
        Kept10 { hidden(x); }
    }

    interface Kept11 {
        default int kept12() { return hidden(); }
    }
}
