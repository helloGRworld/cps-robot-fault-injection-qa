/*
 * C 뮤턴트 C04 — NULL 가드 없이 포인터를 역참조한다.
 * 기대 정적 검출: cppcheck nullPointer.
 * 동적 축: enable=0 경로에서 NULL 역참조로 죽는다(킬).
 */
#include <stdio.h>

int g_value = 7;

int deref_optional(int enable, int value) {
    int *ptr = NULL;
    if (enable) {
        ptr = &g_value;
    }
    *ptr = value;
    return *ptr;
}

int main(void) {
    volatile int enable = 0;
    int got = deref_optional(enable, 5);
    if (got != 0) {
        printf("FAIL deref_optional: got %d expected 0\n", got);
        return 1;
    }
    printf("PASS deref_optional\n");
    return 0;
}
