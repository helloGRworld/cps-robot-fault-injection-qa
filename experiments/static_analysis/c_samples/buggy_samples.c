/*
 * 정적 분석(CPP01) 학습용 결함 샘플 — 범용 임베디드·전장 패턴을 단순화한 것.
 * 실제 제품 코드가 아니며, 각 결함마다 "// expect: <cppcheck id>" 주석으로 기대 검출을 표시한다.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

int g_value = 7;

/* 결함 1 — NULL 역참조: enable 이 거짓이면 ptr 은 NULL 인 채로 역참조된다. */
int deref_optional(int enable, int value) {
    int *ptr = NULL;
    if (enable) {
        ptr = &g_value;
    }
    *ptr = value; /* expect: nullPointer */
    return *ptr;
}

/* 결함 2 — 배열 경계 초과: slots[4] 는 인덱스 0..3 만 유효한데 i <= 4 로 접근한다. */
int fill_slots(void) {
    int slots[4];
    int total = 0;
    for (int i = 0; i <= 4; i++) {
        slots[i] = i; /* expect: arrayIndexOutOfBounds */
        total += slots[i];
    }
    return total;
}

/* 결함 3 — 미초기화 변수: enable 이 거짓이면 gain 은 초기화되지 않은 채 반환된다. */
int compute_gain(int enable) {
    int gain;
    if (enable) {
        gain = 10;
    }
    return gain; /* expect: uninitvar */
}

/* 결함 4 — 버퍼 경계 초과: 8바이트 스택 버퍼에 18바이트 문자열을 복사한다. */
char copy_tag(void) {
    char tag[8];
    strcpy(tag, "firmware-image-v2"); /* expect: bufferAccessOutOfBounds */
    return tag[0];
}

/* 결함 5 — 정수/부호 시프트 위험: 음수 시프트는 정의되지 않은 동작이다. */
int bit_mask(void) {
    int shift = -4;
    return 1 << shift; /* expect: shiftNegative */
}

/* 결함 6 — 메모리 누수: buf 를 해제하지 않고 반환한다. */
int leak_buffer(int n) {
    int *buf = (int *)malloc((size_t)n * sizeof(int));
    if (buf == NULL) {
        return -1;
    }
    buf[0] = n;
    return buf[0]; /* expect: memleak */
}

/* 결함 7 — 0으로 나누기: 0 분기 안에서 그대로 나눈다. */
int ratio_or_error(int divisor) {
    if (divisor == 0) {
        return 100 / divisor; /* expect: zerodivcond */
    }
    return 100 / divisor;
}
