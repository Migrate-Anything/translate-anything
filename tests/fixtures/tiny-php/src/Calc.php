<?php

declare(strict_types=1);

namespace Tiny\Calc;

require_once __DIR__ . '/Fmt.php';

use InvalidArgumentException;
use Psr\Log\LoggerInterface;
use Psr\Log\NullLogger;
use Tiny\Calc\Fmt;

/** Adds the numbers in a comma-separated list ("1,2,3" -> 6). */
final class Calc
{
    public function __construct(private LoggerInterface $log = new NullLogger())
    {
    }

    public function sum(string $list): int
    {
        $total = 0;
        foreach (explode(',', $list) as $item) {
            $item = trim($item);
            if (!preg_match('/^-?\d+$/', $item)) {
                $this->log->warning('bad number', ['item' => $item]);
                throw new InvalidArgumentException("bad number: \"$item\"");
            }
            $total += (int) $item;
        }
        return $total;
    }

    public function show(string $list): string
    {
        return Fmt::total($this->sum($list));
    }
}
