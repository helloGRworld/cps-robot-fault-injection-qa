/*
 * 정적 분석(CPP01) 심화 학습용 수정본 — 같은 7개 결함을 없앤 코드.
 * cppcheck --enable=warning,style,performance,portability --inline-suppr 에서 0건이어야 한다.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* 수정 1 — sizeof(pointer) 오용: 원소 크기(sizeof(*buf)) × 개수를 지운다. */
void clear_work_buffer(int *buf, size_t count) {
    memset(buf, 0, count * sizeof(*buf));
}

/* 수정 2 — 해제 후 사용: 해제하기 전에 값을 꺼내 둔다. */
int read_after_release(void) {
    int *p = (int *)malloc(sizeof(int));
    if (p == NULL) {
        return -1;
    }
    *p = 42;
    int value = *p;
    free(p);
    return value;
}

/* 수정 3 — 이중 해제: 오류 경로는 즉시 반환해 해제가 한 번만 일어나게 한다. */
int release_twice(int fail) {
    int *q = (int *)malloc(sizeof(int));
    if (q == NULL) {
        return -1;
    }
    *q = 7;
    if (fail) {
        free(q);
        return -2;
    }
    free(q);
    return 0;
}

/* 수정 4 — 스택 주소 반환: 지역 변수 대신 호출자가 준 포인터에 값을 쓴다. */
int latest_sample(int *out) {
    if (out == NULL) {
        return -1;
    }
    *out = 5;
    return 0;
}

/* 수정 5 — signed/unsigned 래핑 검사: 덧셈 전에 상한을 확인해 래핑 자체를 막는다. */
int framed_length(int payload_len) {
    if (payload_len <= 0 || payload_len > 4096) {
        return -1;
    }
    return payload_len + 16;
}

/* 수정 6 — unsigned < 0 비교: 0과의 비교는 == 0 으로 바꾼다. */
int retry_or_drop(unsigned int attempts) {
    if (attempts == 0u) {
        return 0;
    }
    return (int)attempts;
}

/* 수정 7 — memset 채움값 범위 초과: unsigned char에 들어가는 0xFF를 쓴다. */
void fill_guard_region(char *region, size_t length) {
    memset(region, 0xFF, length);
}
