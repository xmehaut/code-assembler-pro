use std::fmt;
/// Kept1 is a point.
pub struct Kept1 { pub x: i32 }
pub trait Kept2 {
    const KEPT3: i32 = 1;
    fn kept4(&self) -> i32;
    fn kept5(&self) -> i32 { hidden() }
}
impl Kept2 for Kept1 {
    fn kept4(&self) -> i32 {
        // hidden
        fn inner() -> i32 { hidden() }
        inner()
    }
}
pub async fn kept6<T: fmt::Debug>(x: T) -> T where T: Clone { hidden(x) }
pub const fn kept7(x: i32) -> i32 { hidden(x) }
static KEPT8: fn(i32) -> i32 = |x| hidden(x);
static KEPT9: fn(i32) -> i32 = |x: i32| -> i32 { hidden(x) };
static KEPT12: fn(i32) -> i32 = |x| match x { 1 => hidden(x), _ => 0 };
mod kept10 {
    pub fn kept11() { hidden() }
}
