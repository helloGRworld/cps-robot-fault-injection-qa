/*
 * C 뮤턴트 C03 — 쓰지 않는 지역 변수(scale)를 남겼다.
 * 기대 정적 검출: cppcheck unreadVariable.
 * 동적 축: 반환값은 그대로라 main() 테스트는 통과한다(생존).
 */
#include <stdio.h>

int scaled_reading(int raw, int factor) {
    int scale = factor * 2;
    return raw * factor;
}

int main(void) {
    int got = scaled_reading(3, 4);
    if (got != 12) {
        printf("FAIL scaled_reading: got %d expected 12\n", got);
        return 1;
    }
    printf("PASS scaled_reading\n");
    return 0;
}
