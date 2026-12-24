/*
 * C 뮤턴트 C06 — 같은 포인터를 두 번 해제한다(double free).
 * 기대 정적 검출: cppcheck doubleFree.
 * 동적 축: glibc·ASan 이 이중 해제를 잡아 죽는다(킬).
 */
#include <stdio.h>
#include <stdlib.h>

int release_twice(void) {
    int *q = (int *)malloc(sizeof(int));
    if (q == NULL) {
        return -1;
    }
    *q = 7;
    free(q);
    free(q);
    return 0;
}

int main(void) {
    int got = release_twice();
    if (got != 0) {
        printf("FAIL release_twice: got %d expected 0\n", got);
        return 1;
    }
    printf("PASS release_twice\n");
    return 0;
}
