package kept
import scala.util.Try
/** Kept1 is a shape. */
trait Kept1 {
  val kept2: Int
  def kept3(x: Int): Int
  def kept4(x: Int): Int = hidden(x)
}
case class Kept5[T](kept6: T) extends Kept1 {
  val kept2 = 1
  def this() = { this(null); hidden() }
  override def kept3(x: Int): Int = {
    // hidden
    def inner = hidden()
    inner
  }
  def kept7 { hidden() }
}
object Kept8 {
  val kept9 = (x: Int) => hidden(x)
  val kept12 = (x: Int) => x match { case 1 => hidden(x) }
  val kept10 = (x: Int) => { hidden(x) }
  implicit def kept11(x: Int)(implicit y: Int): Int =
    hidden(x)
}
