/*
 * C 뮤턴트 C02 — 증가량의 부호를 뒤집었다(previous - current).
 * 동적 축: main() 이 테스트 하네스다.
 */
#include <stdio.h>

int delta(int previous, int current) {
    return previous - current;
}

int main(void) {
    volatile int previous = 10;
    volatile int current = 13;
    int got = delta(previous, current);
    if (got != 3) {
        printf("FAIL delta: got %d expected 3\n", got);
        return 1;
    }
    printf("PASS delta\n");
    return 0;
}
