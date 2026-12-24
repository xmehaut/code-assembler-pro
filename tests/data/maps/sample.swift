import Foundation
/// Kept1 is a shape.
protocol Kept1 {
    var kept2: Double { get }
    func kept3(x: Int) -> Int
}
public class Kept4<T>: Kept1 {
    var kept5 = 1.0
    var kept2: Double { return hidden() }
    var kept6: Int { get { return hidden() } set { hidden(newValue) } }
    var kept7: Int = 0 { willSet { hidden() } didSet { hidden() } }
    init(kept8: Int) { hidden() }
    deinit { hidden() }
    func kept3(x: Int) -> Int {
        // hidden
        func inner() -> Int { return hidden() }
        return inner()
    }
    subscript(kept9: Int) -> Int { return hidden() }
    static func + (kept10: Kept4, b: Kept4) -> Kept4 { hidden() }
    lazy var kept11: Int = { hidden() }()
}
extension Kept4 { func kept12() async throws { hidden() } }
let kept13 = { (x: Int) -> Int in return hidden(x) }
func kept14<T>(x: T) -> T where T: Equatable { hidden(x) }
