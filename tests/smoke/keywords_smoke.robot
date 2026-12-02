*** Settings ***
Documentation       Day 6 키워드 스모크 — 시뮬 기동 → 명령 → 주입 → 상태 대기 → 지표가 한 줄로 이어지는지.
...
...                 이 스위트는 "프레임워크가 연결됐다"만 확인한다(판정 기준 없음). 실제 QA 시나리오
...                 5종(정상 주행 · 핸드오버 · 버스트 · 드리프트 · 복구)은 Day 7 의
...                 `tests/scenarios/01_*.robot` ~ `05_*.robot` 이 이 키워드만으로 작성된다.
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation
Test Tags           smoke    keywords


*** Test Cases ***
Nominal Drive Keeps Nominal State
    [Documentation]    장애 없이 하트비트로 1초 주행 — 전진하고, 안전정지는 0회.
    Hold Velocity    ${LINEAR_SPEED}    1.0
    ${state}=    Get Safety State
    ${trips}=    Get Metric    watchdog_trips
    ${distance}=    Get Metric    distance_m
    Should Be Equal    ${state}    NOMINAL
    Should Be Equal As Integers    ${trips}    0
    Should Be True    ${distance} > 0.2    명령대로 전진하지 않았다(distance=${distance} m)

Watchdog Stops Robot When Commands Stop
    [Documentation]    명령을 끊으면 Watchdog 타임아웃(0.5 s) 뒤 자동 정지하고, 새 명령으로 스스로 복귀한다.
    Hold Velocity    ${LINEAR_SPEED}    0.5
    ${elapsed}=    Wait Until Safety State    WATCHDOG_STOP    timeout=2.0
    Should Be True    ${elapsed} >= 0.4    Watchdog 이 너무 일찍 울었다(${elapsed}s)
    ${trips}=    Get Metric    watchdog_trips
    Should Be Equal As Integers    ${trips}    1
    Send Velocity Command    ${LINEAR_SPEED}
    Wait Until Safety State    NOMINAL    timeout=1.0

Handover Spike Trips Watchdog While Controller Keeps Sending
    [Documentation]    링크는 살아 있는데 도착이 멈췄다 몰려 온다 — 제어기는 내내 보냈는데 안전정지가 난다(오탐).
    Inject Handover Spike    period=3.0    duration=0.8    first=1.0
    Hold Velocity    ${LINEAR_SPEED}    4.0
    ${elapsed}=    Wait Until Safety State    WATCHDOG_STOP    timeout=2.0
    ${gap}=    Get Metric    arrival_gap_ms
    ${batch}=    Get Metric    max_batch
    Should Be True    ${gap} > 800    최대 도착 간격이 Watchdog 타임아웃을 넘지 않았다(${gap} ms)
    Should Be True    ${batch} >= 2    재결합 때 프레임이 몰려 오지 않았다(batch=${batch})
    ${sequence}=    Get State Sequence
    Should Contain    ${sequence}    WATCHDOG_STOP
