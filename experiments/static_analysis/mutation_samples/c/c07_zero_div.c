/*
 * C 뮤턴트 C07 — 0 분기 안에서 그대로 나눈다(0 나눗셈).
 * 기대 정적 검출: cppcheck zerodivcond.
 * 동적 축: SIGFPE·UBSan 이 0 나눗셈을 잡는다(킬).
 */
#include <stdio.h>

int ratio_or_error(int divisor) {
    if (divisor == 0) {
        return 100 / divisor;
    }
    return 100 / divisor;
}

int main(void) {
    int got = ratio_or_error(0);
    if (got != 0) {
        printf("FAIL ratio_or_error: got %d expected 0\n", got);
        return 1;
    }
    printf("PASS ratio_or_error\n");
    return 0;
}
