/*
 * C 뮤턴트 C09 — enable 이 거짓이면 gain 이 초기화되지 않은 채 반환된다.
 * 기대 정적 검출: cppcheck uninitvar.
 * 동적 축: 테스트는 enable=1 경로만 돌아 통과한다(생존).
 */
#include <stdio.h>

int compute_gain(int enable) {
    int gain;
    if (enable) {
        gain = 10;
    }
    return gain;
}

int main(void) {
    volatile int enable = 1;
    int got = compute_gain(enable);
    if (got != 10) {
        printf("FAIL compute_gain: got %d expected 10\n", got);
        return 1;
    }
    printf("PASS compute_gain\n");
    return 0;
}
