package kept
import kotlin.math.PI
/** Kept1 is a shape. */
abstract class Kept1(val kept2: Int) : Base() {
    init { hidden() }
    constructor() : this(1) { hidden() }
    val kept3: Int get() = hidden()
    var kept4: Int = 0
        get() { return hidden() }
        set(v) { hidden(v) }
    abstract fun kept5(x: Int): Int
    override fun <T> kept6(x: T): T {
        // hidden
        fun inner() = hidden()
        return hidden(x)
    }
    fun kept7(x: Int) = hidden(x)
    companion object {
        fun kept8() { hidden() }
    }
}
fun kept13(x: Int): Int = when (x) { 1 -> hidden(x); else -> 0 }
val kept9 = { x: Int -> hidden(x) }
val kept10 = fun(x: Int): Int { return hidden(x) }
val kept11 by lazy { hidden() }
fun String.kept12(): String = hidden()
