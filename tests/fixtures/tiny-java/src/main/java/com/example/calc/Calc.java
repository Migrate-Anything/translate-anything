package com.example.calc;

import com.example.calc.text.FmtKt;
import com.google.gson.Gson;
import java.util.ArrayList;
import java.util.List;
import org.apache.commons.lang3.StringUtils;

public final class Calc {
    private static final Gson GSON = new Gson();

    public static int add(int a, int b) {
        return a + b;
    }

    public static List<Integer> parse(String line) {
        List<Integer> out = new ArrayList<>();
        for (String part : StringUtils.split(line, ',')) {
            out.add(Integer.parseInt(part.trim()));
        }
        return out;
    }

    public static String toJson(List<Integer> xs) {
        return GSON.toJson(xs);
    }

    public static void main(String[] args) {
        System.out.println(FmtKt.fmt(add(2, 3)));
    }
}
