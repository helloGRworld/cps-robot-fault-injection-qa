/*
 * 정적 분석(CPP01) 심화 학습용 결함 샘플 — 정적 분석 QA #3.
 * 범용 임베디드·전장 패턴을 단순화한 것이며 실제 제품 코드가 아니다.
 * 각 결함마다 "expect: <cppcheck id>" 주석으로 기대 검출을 표시한다.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* 결함 1 — sizeof(pointer) 오용: 매개변수 buf는 포인터라 sizeof(buf)는 포인터 크기(8바이트)만 지운다. */
void clear_work_buffer(int *buf, size_t count) {
    memset(buf, 0, sizeof(buf)); /* expect: pointerSize */
    (void)count;
}

/* 결함 2 — 해제 후 사용(use-after-free): free 뒤에 값을 꺼내 돌려준다. */
int read_after_release(void) {
    int *p = (int *)malloc(sizeof(int));
    if (p == NULL) {
        return -1;
    }
    *p = 42;
    free(p);
    int value = *p; /* expect: deallocuse */
    return value;
}

/* 결함 3 — 이중 해제(double free): 오류 경로에서 해제한 포인터를 공통 경로에서 또 해제한다. */
int release_twice(int fail) {
    int *q = (int *)malloc(sizeof(int));
    if (q == NULL) {
        return -1;
    }
    *q = 7;
    if (fail) {
        free(q);
    }
    free(q); /* expect: doubleFree */
    return 0;
}

/* 결함 4 — 스택 주소 반환: 지역 변수의 주소를 돌려주면 호출자는 댕글링 포인터를 받는다. */
int *latest_sample_address(void) {
    int sample = 5;
    return &sample; /* expect: returnDanglingLifetime */
}

/* 결함 5 — signed/unsigned 래핑 검사: int 길이에 16을 더한 unsigned가 되돌아오는지 보지만,
 * int 범위에서는 조건이 항상 거짓이다. */
int framed_length(int payload_len) {
    if (payload_len <= 0) {
        return -1;
    }
    unsigned int total = (unsigned int)payload_len + 16u;
    if (total < (unsigned int)payload_len) { /* expect: knownConditionTrueFalse */
        return -1;
    }
    return (int)total;
}

/* 결함 6 — unsigned < 0 비교: 부호 없는 값이 0보다 작을 수 없다. */
int retry_or_drop(unsigned int attempts) {
    if (attempts < 0) { /* expect: unsignedLessThanZero */
        return -1;
    }
    return (int)attempts;
}

/* 결함 7 — memset 채움값 범위 초과: 256은 unsigned char에 들어가지 않아 0으로 잘린다. */
void fill_guard_region(char *region, size_t length) {
    memset(region, 256, length); /* expect: memsetValueOutOfRange */
}
