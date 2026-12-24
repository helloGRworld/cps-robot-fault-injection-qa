/*
 * C 뮤턴트 C08 — malloc 한 버퍼를 해제하지 않고 반환한다(메모리 누수).
 * 기대 정적 검출: cppcheck memleak.
 * 동적 축: LeakSanitizer 검출은 끄고 봐서 main() 테스트는 통과한다(생존).
 */
#include <stdio.h>
#include <stdlib.h>

int leak_buffer(int n) {
    int *buf = (int *)malloc((size_t)n * sizeof(int));
    if (buf == NULL) {
        return -1;
    }
    buf[0] = n;
    return buf[0];
}

int main(void) {
    int got = leak_buffer(5);
    if (got != 5) {
        printf("FAIL leak_buffer: got %d expected 5\n", got);
        return 1;
    }
    printf("PASS leak_buffer\n");
    return 0;
}
