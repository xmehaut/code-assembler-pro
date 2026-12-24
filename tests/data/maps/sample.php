<?php
declare(strict_types=1);
namespace Kept1;

const KEPT2 = 1;

/** kept3 has a doc comment. */
function kept3(int $x, string ...$y): int { return hidden($x); }

abstract class Kept4 extends Base implements Kept5
{
    private int $kept6 = 1;

    public function __construct(private int $kept7) { hidden(); }

    abstract protected function kept8(int $x): void;

    public static function kept9(int $x): int
    {
        // hidden
        return hidden($x);
    }
}

trait Kept10 { function kept11() { hidden(); } }

$kept12 = function (int $x) use ($kept14): int { return hidden($x); };
$kept16 = fn(int $x): int => match ($x) { 1 => hidden($x), default => 0 };
$kept13 = fn(int $x): int => hidden($x);
?>
<p>kept15</p>
