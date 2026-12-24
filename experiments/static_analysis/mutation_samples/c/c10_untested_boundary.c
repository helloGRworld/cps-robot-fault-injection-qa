/*
 * C 뮤턴트 C10 — price < 0 경계를 price <= 0 으로 바꿨지만 테스트가 0 경계를 보지 않는다.
 * 기대 정적 검출: 없음(clean). 동적 축: 테스트 통과(생존 뮤턴트).
 */
#include <stdio.h>

int shipping_fee(int price) {
    if (price < 0) {
        return 0;
    }
    return 500;
}

int main(void) {
    volatile int negative = -1;
    volatile int positive = 100;
    if (shipping_fee(negative) != 0) {
        printf("FAIL shipping_fee: negative price\n");
        return 1;
    }
    if (shipping_fee(positive) != 500) {
        printf("FAIL shipping_fee: positive price\n");
        return 1;
    }
    printf("PASS shipping_fee\n");
    return 0;
}
