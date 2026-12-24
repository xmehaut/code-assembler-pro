import type { A } from "./a.mjs";
export const kept1 = 1;
export function kept2(x: number): string { return hidden(x); }
export class Kept3 implements A {
  kept4 = async (x: number): Promise<void> => hidden(x);
}
