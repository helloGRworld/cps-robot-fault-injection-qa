*** Settings ***
Documentation       Day 7 · 시나리오 03 — Wi-Fi 핸드오버 스파이크(handover spike).
...
...                 질문: "제어기는 내내 명령을 보냈는데 로봇이 멈췄다. 이것은 고장인가, 오탐인가?"
...
...                 링크의 성질: 핸드오버 구간(0.8 s) 동안 보낸 프레임은 버려지지 않고 **구간이 끝날
...                 때까지 대기**했다가 재결합 순간 한꺼번에 도착한다. 즉 유실 0 % · 전달 40/40 인데도
...                 도착 간격이 900 ms 로 벌어진다. Watchdog 은 "도착이 멈췄다"로 읽고 정지시킨다 —
...                 전달률만 보는 상위 모니터로는 절대 잡히지 않는 실패 모드다.
...
...                 고정하는 것
...                 · 40/40 전달 · 유실 0 % 인데도 안전정지 1회 (오탐의 실체)
...                 · 재결합 때 8 프레임이 한꺼번에 도착하고 8 건이 순서를 잃는다(옛 명령이 새 명령을 덮는다)
...                 · 링크가 돌아오면 스스로 `NOMINAL` 로 복귀하지만, 잃은 거리(0.11 m)는 남는다
...                 · 같은 핸드오버가 3 s 주기로 반복되면 오탐도 3 s 주기로 반복된다
...
...                 수치는 Day 5 CLI(`--demo handover`)와 같은 조건이라 같은 값이 나온다
...                 (안전정지 1회 · 최대 간격 900 ms · batch 8 · reordered 8 · 1.0626 m).
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation

Test Tags           scenario    handover    safety    day7


*** Variables ***
${SPIKE_PERIOD}     3.0
${SPIKE_DURATION}   0.8
${SPIKE_FIRST}      1.0

# 상태 이력의 기대값(화살표는 RF 변수 값의 일부 — 비교용 문자열)
${ONE_SPIKE_SEQUENCE}     NOMINAL → WATCHDOG_STOP → NOMINAL
${TWO_SPIKE_SEQUENCE}     NOMINAL → WATCHDOG_STOP → NOMINAL → WATCHDOG_STOP → NOMINAL


*** Keywords ***
Inject Handover And Drive
    [Documentation]    기준 핸드오버(3 s 주기 · 0.8 s 단절 · 첫 스파이크 1.0 s · 잔여 20 ms)를 얹고
    ...                `duration` 초 하트비트 주행.
    [Arguments]    ${duration}=4.0
    Inject Handover Spike    period=${SPIKE_PERIOD}    duration=${SPIKE_DURATION}
    ...    first=${SPIKE_FIRST}    residual_ms=20.0
    Hold Velocity    ${LINEAR_SPEED}    ${duration}


*** Test Cases ***
Handover Spike Trips The Watchdog While Every Command Is Delivered
    [Documentation]    오탐의 정의를 숫자로: 40 프레임을 전부 전달했는데(유실 0 %) 최대 도착 간격이
    ...                900 ms 로 벌어져 Watchdog 이 울린다. "패킷이 도착했나"만 보는 모니터는 통과시킨다.
    Inject Handover And Drive    4.0
    ${sent}=    Get Metric    cmd_vel.sent
    ${delivered}=    Get Metric    cmd_vel.delivered
    ${loss}=    Get Metric    loss_pct
    ${gap}=    Get Metric    arrival_gap_ms
    ${trips}=    Get Metric    watchdog_trips
    ${sequence}=    Get State Sequence
    Should Be Equal As Integers    ${delivered}    ${sent}
    ...    핸드오버는 유실이 아니라 지연이다 — 전달률이 떨어지면 모델이 틀렸다
    Should Be Equal As Integers    ${sent}    40
    Should Be Equal As Numbers    ${loss}    0
    Should Be Equal As Integers    ${trips}    1
    ...    전달률 100 % 인데 안전정지가 났다 — 이것이 오탐 정지다(0회면 시나리오가 무의미하다)
    Should Be True    ${gap} >= 850
    ...    도착 간격이 타임아웃을 충분히 넘지 않았다: ${gap} ms
    Should Contain    ${sequence}    WATCHDOG_STOP    정지가 상태 이력에 없다: ${sequence}

Rejoin Flushes The Backlog At Once
    [Documentation]    재결합 순간 8 프레임이 몰려 도착하고(batch 8), 그중 8 건이 순서를 잃는다.
    ...                제어기 입장에서는 "옛 명령이 늦게 도착해 새 명령을 덮어쓴" 상태 — 지연만
    ...                주입하는 시나리오 02(재정렬 9건이지만 간격 360 ms)와 달리 여기서는 정지의
    ...                직접 원인이 된다.
    Inject Handover And Drive    4.0
    ${batch}=    Get Metric    max_batch
    ${reordered}=    Get Metric    reordered
    ${p95}=    Get Metric    delay_p95_ms
    Should Be True    ${batch} >= 5
    ...    재결합 때 프레임이 몰려 오지 않았다: batch=${batch}
    Should Be True    ${reordered} >= 5
    ...    순서가 뒤바뀐 프레임이 관측되지 않았다: ${reordered} 건
    Should Be True    ${p95} >= 500
    ...    재결합 대기 지연이 p95 에 드러나지 않았다: ${p95} ms

It Recovers By Itself But The Lost Distance Stays
    [Documentation]    링크가 돌아오면 사람 손 없이 `NOMINAL` 로 복귀한다(정지가 고착되지 않는다).
    ...                그러나 같은 시간에 1.063 m — 기준선 1.169 m 보다 0.11 m 적다. 오탐 정지는
    ...                안전 비용만 내고 공정은 멈춘다(04·05 와 함께 "비용"을 재는 지점).
    Inject Handover And Drive    4.0
    ${state}=    Get Safety State
    ${sequence}=    Get State Sequence
    ${recoveries}=    Get Metric    watchdog_recoveries
    ${distance}=    Get Metric    distance_m
    Should Be Equal    ${state}    NOMINAL
    Should Be Equal    ${sequence}    ${ONE_SPIKE_SEQUENCE}
    ...    정지 후 복귀 이력이 기대와 다르다: ${sequence}
    Should Be Equal As Integers    ${recoveries}    1
    Should Be True    ${distance} > 1.0 and ${distance} < 1.10
    ...    정지로 잃은 거리가 기대(1.063 m)와 다르다: ${distance} m

A Repeating Handover Produces A Repeating False Stop
    [Documentation]    3 s 주기 핸드오버를 6.6 s 돌리면 오탐이 정확히 두 번 난다. 주기적 장애는
    ...                한 번의 우연이 아니라 구조다 — 운영에서는 "매 3 초마다 한 번씩 멈추는 로봇"으로
    ...                보이고, 원인은 로그에 남지 않는다.
    Inject Handover And Drive    6.6
    ${trips}=    Get Metric    watchdog_trips
    ${recoveries}=    Get Metric    watchdog_recoveries
    ${sequence}=    Get State Sequence
    Should Be Equal As Integers    ${trips}    2
    Should Be Equal As Integers    ${recoveries}    2
    Should Be Equal    ${sequence}    ${TWO_SPIKE_SEQUENCE}
    ...    반복 핸드오버의 정지 횟수가 기대(2회)와 다르다: ${sequence}
