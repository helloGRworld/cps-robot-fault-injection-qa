*** Settings ***
Documentation       Day 7 · 시나리오 04 — RF 간섭 버스트 유실(burst loss).
...
...                 질문: "유실률이 같으면 위험도 같은가?" — 아니다. 위험을 가르는 것은 **연속 길이**다.
...
...                 같은 100 ms 하트비트에서 한 프레임이 드문드문 빠지면 다음 프레임이 200 ms 뒤에
...                 도착해 Watchdog(500 ms)이 흡수한다. 짧은 시간에 연속으로 빠지면 마지막 도착에서
...                 타임아웃이 차오른다. 이 스위트는 그 차이를 세 개의 테스트로 나눠 고정한다.
...
...                 04-1 긴 버스트(0.6 s · 유실 100 %) — 연속 6 프레임 · 42.5 % 유실 · 정지 3회
...                 04-2 짧은 버스트(0.3 s · 유실 100 %) — 연속 3 프레임 · 22.5 % 유실 · **정지 0회**
...                      같은 "100 % 유실" 조건인데 버스트 길이만 달라 결과가 갈린다. 04-2 의 이동
...                      거리는 기준선과 비트 단위로 같다(안전정지가 안 났으므로 물리가 동일).
...                 04-3 버스트 사이의 트래픽 — 42.5 % 가 사라져도 23/40 이 도착한다. 손실이
...                      "전부 아니면 전무"가 아니라 **시간에 몰린** 것임을 전달률과 거리로 보인다.
...
...                 운영 관점의 결론: 유실률 평균만 보는 SLO 로는 04-1 을 잡을 수 없다. 유실률이
...                 비슷한 두 링크(42.5 % vs 22.5 %) 중 하나만 로봇을 세운다.
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation

Test Tags           scenario    burst    loss    day7


*** Variables ***
${BURST_PERIOD}     1.5
${BURST_FIRST}      0.5
${LONG_BURST}       0.6
${SHORT_BURST}      0.3


*** Keywords ***
Inject Burst And Drive
    [Documentation]    버스트 유실(`length` 초 동안 유실 100 %)을 얹고 4 s 하트비트 주행.
    [Arguments]    ${length}
    Inject Burst Loss    period=${BURST_PERIOD}    length=${length}
    ...    first=${BURST_FIRST}    loss=1.0
    Hold Velocity    ${LINEAR_SPEED}    4.0


*** Test Cases ***
A Burst Longer Than The Timeout Trips The Watchdog
    [Documentation]    0.6 s 버스트 → 연속 6 프레임 유실 → 최대 도착 간격 700 ms → 정지 3회,
    ...                최종 상태 `WATCHDOG_STOP`. 안전이 걸리는 곳은 평균 유실률(42.5 %)이 아니라
    ...                이 연속 길이다.
    Inject Burst And Drive    ${LONG_BURST}
    ${streak}=    Get Metric    max_drop_streak
    ${gap}=    Get Metric    arrival_gap_ms
    ${loss}=    Get Metric    loss_pct
    ${trips}=    Get Metric    watchdog_trips
    ${state}=    Get Safety State
    Should Be True    ${streak} >= 5
    ...    연속 유실 길이가 타임아웃을 넘을 만큼 길지 않다: ${streak} 프레임
    Should Be True    ${gap} >= 600
    ...    최대 도착 간격이 기대(700 ms)에 못 미친다: ${gap} ms
    Should Be True    ${loss} > 30
    ...    버스트 구간의 유실이 충분히 크지 않다: ${loss} %
    Should Be True    ${trips} >= 1    버스트가 로봇을 세우지 못했다
    Should Be Equal    ${state}    WATCHDOG_STOP

A Short Burst Is Absorbed Without Any Stop
    [Documentation]    같은 유실 100 % · 버스트 0.3 s → 연속 3 프레임 → 간격 400 ms 로 타임아웃
    ...                안쪽, 정지 0회. 그리고 이동 거리가 기준선(1.1686 m)과 **정확히** 같다 —
    ...                안전정지가 없었으므로 물리적으로 아무 일도 일어나지 않았다는 뜻이다
    ...                (유실은 있었지만 명령은 계속 같았으므로 궤적이 같다).
    Inject Burst And Drive    ${SHORT_BURST}
    ${streak}=    Get Metric    max_drop_streak
    ${gap}=    Get Metric    arrival_gap_ms
    ${loss}=    Get Metric    loss_pct
    ${trips}=    Get Metric    watchdog_trips
    ${distance}=    Get Metric    distance_m
    Should Be Equal As Integers    ${streak}    3
    Should Be True    ${loss} > 15    짧은 버스트인데 유실이 관측되지 않았다: ${loss} %
    Should Be True    ${gap} < ${WATCHDOG_MS}
    ...    짧은 버스트가 타임아웃을 넘겼다: ${gap} ms
    Should Be Equal As Integers    ${trips}    0    짧은 버스트가 안전정지를 냈다
    Should Be Equal As Numbers    ${distance}    1.1686    precision=4
    ...    msg=정지가 없었는데 기준선과 궤적이 다르다: ${distance} m

Traffic Survives Between Bursts
    [Documentation]    42.5 % 가 유실됐는데 23/40 이 도착하고 1.017 m 를 갔다. 손실은 전 구간에
    ...                고르게 퍼진 것이 아니라 1.5 s 주기의 0.6 s 창에 몰려 있다 — 창이 닫히면
    ...                로봇은 다시 달리고, 다음 창이 타임아웃을 넘기면 또 선다(복귀 2회).
    Inject Burst And Drive    ${LONG_BURST}
    ${sent}=    Get Metric    cmd_vel.sent
    ${delivered}=    Get Metric    cmd_vel.delivered
    ${distance}=    Get Metric    distance_m
    ${recoveries}=    Get Metric    watchdog_recoveries
    Should Be Equal As Integers    ${sent}    40
    Should Be True    ${delivered} > 15 and ${delivered} < 30
    ...    버스트 사이 트래픽이 기대(23/40)와 다르다: ${delivered}/${sent}
    Should Be True    ${distance} > 0.9
    ...    유실이 전 구간을 막았다(버스트 사이에 달리지 못했다): ${distance} m
    Should Be True    ${recoveries} >= 1
    ...    버스트 사이에 복귀하지 못했다 — 정지가 고착됐다
