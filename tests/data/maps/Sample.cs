using System;
namespace Kept1;

/// <summary>Kept2 is a point.</summary>
public abstract class Kept2 : Base
{
    private int kept3 = 1;
    public int Kept4 { get; set; } = 2;
    public int Kept5 { get { return hidden(); } set { hidden(value); } }
    public int Kept6 => hidden();
    public int Kept7 { get => hidden(); init => hidden(value); }
    public int this[int kept8] { get { return hidden(kept8); } }
    public event EventHandler Kept9 { add { hidden(); } remove { hidden(); } }
    static Kept2() { hidden(); }
    public Kept2(int x) : base(x) { hidden(x); }
    ~Kept2() { hidden(); }
    public abstract void Kept10(int x);
    public T Kept11<T>(T x) where T : class
    {
        // hidden
        int inner(int y) { return hidden(y); }
        return hidden(x);
    }
    public int Kept12(int x) => hidden(x);
    public static Kept2 operator +(Kept2 kept13, Kept2 b) { return hidden(b); }
    public static implicit operator int(Kept2 kept14) => hidden(kept14);
    Func<int, int> kept15 = x => hidden(x);
    Func<int, int> kept16 = (x) => { return hidden(x); };
    Func<int, int> kept18 = x => x switch { 1 => hidden(x), _ => 0 };
    Func<int, object> kept19 = x => new { A = hidden(x) };
    public int Kept20(int x) => x switch { 1 => hidden(x), _ => 0 };
    Action kept17 = delegate { hidden(); };
}
