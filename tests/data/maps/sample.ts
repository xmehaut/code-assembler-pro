import type { A } from "./a";
interface Kept1 { kept2(x: number): string; }
type Kept3 = (x: number) => string;
function kept4(x: string): string;
function kept4(x: number): string;
function kept4(x: any): string { return hidden(x); }
const kept5 = <T,>(x: T): T => hidden(x);
const kept6 = (x: number): number => { return hidden(x); };
abstract class Kept7<T> implements A {
  private readonly kept8: number = 1;
  static { hidden(); }
  constructor(private kept9: T) { hidden(); }
  abstract kept10(x: T): void;
  public get kept11(): number { return hidden(); }
  protected async kept12(x: T): Promise<T> {
    // hidden
    return hidden(x);
  }
  kept13 = (x: T): T => hidden(x);
}
namespace Kept14 {
  export function kept15(): void { hidden(); }
}
enum Kept16 { A, B }
export default function kept17<T>(x: T) { return hidden(x); }
