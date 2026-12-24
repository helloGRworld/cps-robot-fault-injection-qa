/*
 * C 뮤턴트 C01 — 합계 루프의 경계를 하나 줄였다(off-by-one).
 * 정적 분석 QA #6 학습용 표본이며 실제 제품 코드가 아니다.
 * 동적 축: main() 이 테스트 하네스다(종료 코드 0 = 생존, 그 밖 = 킬).
 */
#include <stdio.h>

int sum_values(const int *values, int count) {
    int total = 0;
    for (int i = 0; i < count - 1; i++) {
        total += values[i];
    }
    return total;
}

int main(void) {
    const int values[4] = {1, 2, 3, 4};
    int got = sum_values(values, 4);
    if (got != 10) {
        printf("FAIL sum_values: got %d expected 10\n", got);
        return 1;
    }
    printf("PASS sum_values\n");
    return 0;
}
