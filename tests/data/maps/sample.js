// See .github/scripts/check_maps.py for these names
import { a } from "./a.js";
const kept1 = 3;
function kept2(x, y) { return hidden(x); }
function* kept3() {
  // hidden
  yield hidden();
}
const kept4 = (x) => { return hidden(x); };
const kept5 = x => hidden(x);
const kept6 = async (x) =>
  // a comment of the body
  hidden(x);
const kept18 = () => class { m() { return hidden(); } };
const kept7 = function (x) {
  function inner() { return hidden(x); }
  return inner;
};
const kept8 = {
  kept9(x) { return hidden(x); },
  get kept10() { return hidden(); },
  kept11: (x) => ({ value: hidden(x) }),
};
/** kept12: a doc comment. */
export default class Kept12 extends a {
  #kept13 = 1;
  static { hidden(); }
  constructor() { super(); hidden(); }
  static async kept14(x) {
    return hidden(x);
  }
  set kept15(v) { hidden(v); }
  kept16 = () => hidden();
}
kept1.map(x => hidden(x)).filter(function kept17(x) { return hidden(x); });
