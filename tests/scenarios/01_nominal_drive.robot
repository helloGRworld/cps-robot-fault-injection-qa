*** Settings ***
Documentation       Day 7 · 시나리오 01 — 정상 주행 기준선(nominal).
...
...                 이 스위트는 "장애가 없을 때 시스템이 어떤 판을 보여야 하는가"를 고정한다. 뒤의 네
...                 시나리오(02~05)가 모두 이 기준선과의 **차이**로 실패를 서술하므로, 기준선이
...                 흔들리면 나머지 판정도 같이 흔들린다. 그래서 여기서 재는 것은 네 가지다.
...
...                 1. 물리 — 4 s 동안 0.3 m/s 로 약 1.17 m 를 간다(명령대로).
...                 2. 정시성 — 도착 간격이 하트비트(100 ms)와 같다. Watchdog(500 ms)과 5배 차이.
...                 3. 안전 — 안전정지 0회, 상태 전이는 없다(`NOMINAL` 하나).
...                 4. 추정 — /odom 이 정답과 5 cm 안쪽으로 일치한다.
...
...                 마지막 테스트만 예외로, "Watchdog 이 실제로 살아 있는가"를 확인하려고 일부러 명령을
...                 끊는다. 정지가 정확히 1회·타임아웃 근처에서 나야 02~05 의 "안전정지 0회"가
...                 의미를 갖는다(꺼진 경보기의 0회는 통과가 아니다).
...
...                 수치는 CLI 데모(`python3 -m fault_injector.proxy_node --demo baseline`)와 같은
...                 부품·같은 시간 규칙에서 나온 값이다(Day 6 `tests/unit/test_keywords.py` 가 고정).
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation

Test Tags           scenario    nominal    day7


*** Test Cases ***
Drive Reaches The Baseline Distance
    [Documentation]    0.3 m/s · 4 s · 하트비트 100 ms → 이동 거리 약 1.169 m, 최종 x 약 1.173 m.
    ...                하한을 넉넉히 두는 이유: 이 값은 "명령이 실제로 힘으로 옮겨졌다"는 확인이지
    ...                정밀 계측이 아니다(정밀 고정은 Day 6 테스트가 한다).
    Hold Velocity    ${LINEAR_SPEED}    4.0
    ${distance}=    Get Metric    distance_m
    ${final_x}=    Get Metric    final_x_m
    Should Be True    ${distance} > 1.10 and ${distance} < 1.25
    ...    이동 거리가 기준선(1.169 m)에서 벗어났다: ${distance} m
    Should Be True    ${final_x} > 1.15 and ${final_x} < 1.25
    ...    최종 위치가 기준선(1.173 m)에서 벗어났다: ${final_x} m

No Safety Stop Without Any Fault
    [Documentation]    장애가 없으면 안전정지도, 상태 전이도 없다 — 상태는 `NOMINAL` 하나뿐이다.
    ...                02~05 의 "오탐 정지"는 전부 이 테스트와의 대비로 읽힌다.
    Hold Velocity    ${LINEAR_SPEED}    4.0
    ${state}=    Get Safety State
    ${trips}=    Get Metric    watchdog_trips
    ${sequence}=    Get State Sequence
    Should Be Equal    ${state}    NOMINAL
    Should Be Equal As Integers    ${trips}    0    장애 없이 Watchdog 이 울렸다
    Should Be Equal    ${sequence}    NOMINAL
    ...    상태 전이가 있었다(정상 주행에는 없어야 한다): ${sequence}

Command Arrival Gap Equals The Heartbeat
    [Documentation]    제어기가 100 ms 마다 보낸 40 프레임이 40 개 모두 100 ms 간격으로 도착한다.
    ...                이 간격이 Watchdog 이 보는 값이고, 지연·유실 시나리오가 흔드는 값이다.
    Hold Velocity    ${LINEAR_SPEED}    4.0
    ${sent}=    Get Metric    cmd_vel.sent
    ${delivered}=    Get Metric    cmd_vel.delivered
    ${gap}=    Get Metric    arrival_gap_ms
    ${loss}=    Get Metric    loss_pct
    ${reordered}=    Get Metric    reordered
    Should Be Equal As Integers    ${delivered}    ${sent}
    ...    보낸 프레임과 도착 프레임 수가 다르다(장애가 없는데)
    Should Be Equal As Integers    ${sent}    40
    Should Be Equal As Numbers    ${loss}    0
    Should Be Equal As Integers    ${reordered}    0
    Should Be True    ${gap} >= 90 and ${gap} <= 110
    ...    최대 도착 간격이 하트비트(100 ms)와 다르다: ${gap} ms
    Should Be True    ${gap} < ${WATCHDOG_MS} / 2
    ...    기준선 간격이 Watchdog 타임아웃에 너무 가깝다: ${gap} ms

Odometry Tracks Ground Truth On A Clean Link
    [Documentation]    잡음이 없으면 /odom 은 정답과 사실상 같다(4 s 주행 최대 오차 2.3 cm 이내).
    ...                05 의 드리프트(rms 46 mm)는 이 값과의 차이로 드러난다.
    Hold Velocity    ${LINEAR_SPEED}    4.0
    ${injected_noise}=    Get Metric    odom_noise
    ${tracking_error}=    Get Metric    odom_error_max_m
    Should Be Equal As Numbers    ${injected_noise}    0
    ...    장애가 없는데 /odom 프레임이 변형됐다: ${injected_noise} m
    Should Be True    ${tracking_error} < 0.05
    ...    정답 대비 위치 오차가 5 cm 를 넘었다: ${tracking_error} m

Watchdog Is Armed And Fires Once When Commands Stop
    [Documentation]    명령을 끊으면 타임아웃(0.5 s) 근처에서 정확히 1회 정지하고, 새 명령으로만 복귀한다.
    ...                "0회 통과"의 근거 — 경보기가 살아 있다는 것을 같은 스위트에서 확인해 둔다.
    Hold Velocity    ${LINEAR_SPEED}    0.5
    ${elapsed}=    Wait Until Safety State    WATCHDOG_STOP    timeout=2.0
    ${trips}=    Get Metric    watchdog_trips
    ${stop_distance}=    Get Metric    stop_distance_m
    Should Be True    ${elapsed} >= 0.4
    ...    Watchdog 이 타임아웃(0.5 s)보다 너무 일찍 울었다: ${elapsed} s
    Should Be True    ${elapsed} <= 0.7
    ...    Watchdog 이 타임아웃보다 너무 늦게 울었다: ${elapsed} s
    Should Be Equal As Integers    ${trips}    1
    Should Be True    ${stop_distance} > 0 and ${stop_distance} < 0.35
    ...    정지 반응 거리가 기준(약 0.25 m)에서 벗어났다: ${stop_distance} m
    Send Velocity Command    ${LINEAR_SPEED}
    Wait Until Safety State    NOMINAL    timeout=1.0
    ${trips_after}=    Get Metric    watchdog_trips
    Should Be Equal As Integers    ${trips_after}    1
    ...    복귀 과정에서 정지가 한 번 더 났다(새 명령 1건으로는 1회여야 한다)
