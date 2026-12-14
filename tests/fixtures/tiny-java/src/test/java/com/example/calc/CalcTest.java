package com.example.calc;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.example.calc.text.FmtKt;
import java.util.List;
import org.junit.jupiter.api.Test;

class CalcTest {
    @Test
    void addsTwoNumbers() {
        assertEquals(5, Calc.add(2, 3));
    }

    @Test
    void parsesAList() {
        assertEquals(List.of(1, 2, 3), Calc.parse("1, 2,3"));
        assertEquals("[1,2]", Calc.toJson(List.of(1, 2)));
        assertEquals("-4", FmtKt.fmt(-4));
    }
}
