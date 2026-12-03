*** Settings ***
Documentation       Day 7 · 시나리오 02 — 지연·지터(latency / jitter).
...
...                 질문: "링크가 느리고 순서가 뒤바뀌어도 안전정지는 오탐인가?"
...
...                 Day 4 스윕의 답은 "지연은 정시성을 침해하지만, 도착 간격이 타임아웃을 넘지 않으면
...                 안전정지는 오탐"이었다(지터 100±350 ms 에서 재정렬 16건·최대 간격 280 ms·추가 정지 0).
...                 이 스위트는 그 답을 시나리오 문장으로 옮긴다.
...
...                 주입 모델에 대한 정직한 메모 — Day 6 키워드에는 "균일 지연" 키워드가 없다. 그래서
...                 지연 변동을 `Inject Burst Loss` 로 만든다: `loss=0`, `latency_ms>0` 이면 그 구간의
...                 프레임은 버려지지 않고 **재전송 대기만큼 늦게** 도착한다(프로파일 doc: "버스트 중
...                 재전송 대기로 늘어나는 지연"). 주기가 다른 두 겹을 얹고 한쪽에 주기 지터를 주면,
...                 고정 지연이 아니라 **변동하는 지연**이 되고 도착 순서가 섞인다 — Day 4 의 지터
...                 스윕과 같은 관측량(delay 분포 · reordered · 도착 간격)을 남긴다.
...
...                 판정 기준은 두 개다.
...                 · 오탐 없음: 유실 0 %, 55/55 도착, 최대 도착 간격 360 ms < 500 ms, 안전정지 0회.
...                 · 그러나 침묵은 아님: 평균 지연 125 ms · p95 400 ms · 재정렬 9건으로 지표에 남는다.
...                 "안전정지가 안 났다"와 "아무 일도 없었다"는 다르다 — 후자를 재는 것이 이 스위트다.
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation

Test Tags           scenario    latency    jitter    day7


*** Variables ***
# 지연 변동 두 겹 — 짧고 잦은 150 ms 스파이크 + 길고 드문 250 ms 스파이크(주기 지터 50 ms).
${DELAY_A_PERIOD}       1.0
${DELAY_A_LENGTH}       0.5
${DELAY_A_FIRST}        0.6
${DELAY_A_MS}           150
${DELAY_B_PERIOD}       1.7
${DELAY_B_LENGTH}       0.4
${DELAY_B_FIRST}        1.1
${DELAY_B_MS}           250


*** Keywords ***
Inject Latency Jitter
    [Documentation]    지연 변동 두 겹을 얹는다(유실 0 — 순수 지연만). 시나리오 02 의 공통 조건.
    Inject Burst Loss    period=${DELAY_A_PERIOD}    length=${DELAY_A_LENGTH}
    ...    first=${DELAY_A_FIRST}    loss=0.0    latency_ms=${DELAY_A_MS}
    Inject Burst Loss    period=${DELAY_B_PERIOD}    length=${DELAY_B_LENGTH}
    ...    first=${DELAY_B_FIRST}    loss=0.0    latency_ms=${DELAY_B_MS}    jitter=0.05

Drive Through Jitter And Let The Tail Drain
    [Documentation]    5 s 주행 + 0.5 s 꼬리 — 마지막에 큐에 남은 지연 프레임까지 도착시켜
    ...                `delivered == sent` 를 만들 수 있게 한다(안 하면 "미도착"과 "유실"이 섞인다).
    Hold Velocity    ${LINEAR_SPEED}    5.0
    Hold Velocity    ${LINEAR_SPEED}    0.5


*** Test Cases ***
Latency Jitter Does Not Trip The Watchdog
    [Documentation]    유실 0 % — 55 프레임이 전부 도착하고, 최대 도착 간격 360 ms 는 타임아웃(500 ms)
    ...                안쪽이라 안전정지가 나지 않는다. "느린 링크 ≠ 끊긴 링크".
    Inject Latency Jitter
    Drive Through Jitter And Let The Tail Drain
    ${sent}=    Get Metric    cmd_vel.sent
    ${delivered}=    Get Metric    cmd_vel.delivered
    ${loss}=    Get Metric    loss_pct
    ${gap}=    Get Metric    arrival_gap_ms
    ${trips}=    Get Metric    watchdog_trips
    ${state}=    Get Safety State
    Should Be Equal As Integers    ${delivered}    ${sent}
    ...    지연만 주입했는데 프레임이 유실됐다(delivered ${delivered}/${sent})
    Should Be Equal As Numbers    ${loss}    0
    Should Be Equal As Integers    ${trips}    0    지연만으로 안전정지가 났다 — 오탐이다
    Should Be Equal    ${state}    NOMINAL
    Should Be True    ${gap} < ${WATCHDOG_MS}
    ...    최대 도착 간격이 Watchdog 타임아웃(500 ms)을 넘었다: ${gap} ms

Delay Distribution Is Measured Not Just Absorbed
    [Documentation]    안전정지 0회가 "아무 일도 없었다"는 뜻은 아니다. 평균 125 ms · p95 400 ms ·
    ...                최대 400 ms 의 지연과 재정렬 9건이 지표에 남아야 한다. Day 8 리포트가 이 분포를
    ...                히스토그램으로 그리는 근거이고, Day 9 CI 가 회귀를 잡는 지점이다.
    Inject Latency Jitter
    Drive Through Jitter And Let The Tail Drain
    ${mean}=    Get Metric    delay_mean_ms
    ${p95}=    Get Metric    delay_p95_ms
    ${max}=    Get Metric    delay_max_ms
    ${reordered}=    Get Metric    reordered
    Should Be True    ${mean} > 50
    ...    평균 지연이 주입 수준에 못 미친다: ${mean} ms
    Should Be True    ${p95} >= 300
    ...    p95 지연이 주입한 스파이크를 반영하지 못한다: ${p95} ms
    Should Be True    ${max} >= 300 and ${max} < 900
    ...    최대 지연이 기대 범위(300~900 ms)를 벗어났다: ${max} ms
    Should Be True    ${reordered} >= 5
    ...    지연이 변동했는데 재정렬이 관측되지 않았다: ${reordered} 건

The Robot Keeps Making Progress Under Jitter
    [Documentation]    5.5 s 동안 이동 1.62 m — 지연은 처리량을 떨어뜨리지 않는다(프레임이 늦게
    ...                도착할 뿐 버려지지 않으므로 명령 시계열이 그대로 적용된다). 04 의 버스트 유실
    ...                (이동 1.02 m · 42 % 유실)과 대비되는 지점이다.
    Inject Latency Jitter
    Drive Through Jitter And Let The Tail Drain
    ${distance}=    Get Metric    distance_m
    ${final_x}=    Get Metric    final_x_m
    Should Be True    ${distance} > 1.5
    ...    지연 구간에서 로봇이 충분히 전진하지 못했다: ${distance} m
    Should Be True    ${final_x} > 1.5
    ...    최종 위치가 기대(1.62 m)에 못 미친다: ${final_x} m
