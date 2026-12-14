<?php

declare(strict_types=1);

namespace Tiny\Calc;

final class Fmt
{
    public static function total(int $x): string
    {
        return $x < 0 ? '-' . abs($x) : (string) $x;
    }
}
