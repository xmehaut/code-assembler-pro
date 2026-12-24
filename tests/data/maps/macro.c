/* A macro that makes a function: C sees a type and a name, and no parameters. */
KEPT_IMPL(kept1) { hidden(); }

static KEPT_IMPL(kept2)
{
  hidden(kept2);
}
