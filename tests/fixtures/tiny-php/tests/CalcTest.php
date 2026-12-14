<?php

declare(strict_types=1);

namespace Tiny\Calc\Tests;

use InvalidArgumentException;
use PHPUnit\Framework\TestCase;
use Tiny\Calc\Calc;

final class CalcTest extends TestCase
{
    // not an import: "require_once 'not_a_file.php';"
    private const NOTE = "use Not\\A\\RealClass;";

    public function testSumsAList(): void
    {
        $this->assertSame(6, (new Calc())->sum('1, 2,3'));
        $this->assertSame('-4', (new Calc())->show('-5,1'));
    }

    public function testBadNumberThrows(): void
    {
        $this->expectException(InvalidArgumentException::class);
        $this->assertNotEmpty(self::NOTE);
        (new Calc())->sum('1,x');
    }
}
