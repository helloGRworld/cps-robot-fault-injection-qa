/*
 * C 뮤턴트 C05 — slots[4] 를 인덱스 0..4 로 돌며 경계 밖을 읽는다.
 * 기대 정적 검출: cppcheck arrayIndexOutOfBounds.
 * 동적 축: UBSan/ASan 경계 검사에서 실패한다(킬).
 */
#include <stdio.h>

int slot_sum(void) {
    const int slots[4] = {1, 2, 3, 4};
    int total = 0;
    for (int i = 0; i <= 4; i++) {
        total += slots[i];
    }
    return total;
}

int main(void) {
    int got = slot_sum();
    if (got != 10) {
        printf("FAIL slot_sum: got %d expected 10\n", got);
        return 1;
    }
    printf("PASS slot_sum\n");
    return 0;
}
