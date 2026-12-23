/*
 * 정적 분석(CPP01) 학습용 수정본 — 같은 7개 결함을 없앤 코드.
 * cppcheck --enable=warning,style,performance,portability --inline-suppr 에서 0건이어야 한다.
 * 정당한 억제(suppression) 예시 1건을 unreadVariable 로 포함한다.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

int g_value = 7;
static volatile uint32_t g_irq_status = 0;

/* 수정 1 — NULL 역참조: NULL 검사를 거쳐 포인터 대상을 const 로 고정한다. */
int deref_optional(int enable, int value) {
    const int *ptr = NULL;
    if (enable) {
        ptr = &g_value;
    }
    if (ptr == NULL) {
        return 0;
    }
    g_value = value;
    return *ptr;
}

/* 수정 2 — 배열 경계 초과: 유효 인덱스 0..3 범위만 돈다. */
int fill_slots(void) {
    int slots[4];
    int total = 0;
    for (int i = 0; i < 4; i++) {
        slots[i] = i;
        total += slots[i];
    }
    return total;
}

/* 수정 3 — 미초기화 변수: 선언과 동시에 0 으로 초기화한다. */
int compute_gain(int enable) {
    int gain = 0;
    if (enable) {
        gain = 10;
    }
    return gain;
}

/* 수정 4 — 버퍼 경계 초과: 버퍼 크기를 sizeof 로 묶고 복사 길이를 맞춘다. */
char copy_tag(void) {
    char tag[8];
    static const char source[] = "fw-img";
    memcpy(tag, source, sizeof(source));
    return tag[0];
}

/* 수정 5 — 정수/부호 시프트 위험: 시프트 폭을 0..31 로 자른다. */
uint32_t bit_mask(int count) {
    int shift = count;
    if (shift < 0) {
        shift = 0;
    }
    if (shift > 31) {
        shift = 31;
    }
    return 1u << shift;
}

/* 수정 6 — 메모리 누수: 값을 꺼낸 뒤 free 로 해제한다. */
int leak_buffer(int n) {
    int *buf = (int *)malloc((size_t)n * sizeof(int));
    if (buf == NULL) {
        return -1;
    }
    buf[0] = n;
    int value = buf[0];
    free(buf);
    return value;
}

/* 수정 7 — 0으로 나누기: 0 분기에서는 나누지 않고 오류 값을 돌려준다. */
int ratio_or_error(int divisor) {
    if (divisor == 0) {
        return -1;
    }
    return 100 / divisor;
}

/* 억제 예시 — IRQ 상태 레지스터는 읽기 자체가 클리어 부수효과라 값을 쓰지 않는다. */
void hw_ack_irq(void) {
    // cppcheck-suppress unreadVariable
    // 사유: IRQ 상태 레지스터는 읽기 자체가 클리어 부수효과다. 값은 쓰지 않지만 휘발성 읽기를 유지해야 한다.
    volatile uint32_t status = g_irq_status;
}
