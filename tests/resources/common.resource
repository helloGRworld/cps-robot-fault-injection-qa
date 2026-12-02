*** Settings ***
Documentation       로봇·통신 장애 주입 QA 시나리오의 공용 바닥 — 변수 · 라이브러리 임포트 · 스위트 훅 키워드.
...
...                 `Resource    ../resources/common.resource` 한 줄로 아래가 준비된다.
...                 · `Sim` 네임스페이스로 RobotSimLibrary 키워드 (Start Robot Sim, Hold Velocity, Inject ..., Get Metric ...)
...                 · 시뮬레이션 조건 변수(아래 *** Variables ***) — Day 2~5 CLI 데모와 같은 기본값
...                 · 스위트 시작/종료를 한 줄로 만드는 `Start Simulation` / `Stop Simulation`
...
...                 시나리오는 도메인만 말한다 — "핸드오버 스파이크에서 제어기는 계속 보냈는데
...                 Watchdog 이 울었다"처럼. 시간·틱·난수는 라이브러리가 결정론적으로 처리한다.
...
...                 Suite Setup/Teardown 을 여기서 선언하지 않는 이유: Robot Framework 는 리소스
...                 파일에서 Suite Setup/Teardown 설정을 허용하지 않는다(스위트 설정은 스위트에서만).
...                 그래서 리소스는 **부를 수 있는 키워드**를 제공하고, 각 스위트는 아래 두 줄을 둔다.
...                 한 곳에서 바꾸고 싶으면 `tests/scenarios/__init__.robot` 같은 디렉터리 초기화
...                 파일을 쓰면 된다(그 디렉터리를 실행할 때 적용).
...
...                 *** Settings ***
...                 Resource         ../resources/common.resource
...                 Suite Setup      Start Simulation
...                 Suite Teardown   Stop Simulation

Library             ${CURDIR}/../keywords/RobotSimLibrary.py    WITH NAME    Sim


*** Variables ***
# 시뮬레이션 조건 — CLI 데모 기본값과 같게 둔다(같은 조건 = 같은 지표).
${WATCHDOG_TIMEOUT}     0.5
${CONTROL_PERIOD}       0.02
${BEAMS}                181
${HEARTBEAT}            0.1
${SEED}                 0

# 시나리오에서 자주 쓰는 값
${LINEAR_SPEED}         0.3
${WATCHDOG_MS}          500
${STOP_TOLERANCE_S}     0.15

# 판정 기준(시나리오가 자기 기준을 갖지 않을 때 쓰는 공통 하한)
${MAX_ODOM_DRIFT_M}     0.5


*** Keywords ***
Start Simulation
    [Documentation]    스위트 진입에서 시뮬을 기본 조건으로 띄운다. 스위트마다 `Suite Setup    Start Simulation` 한 줄.
    ...                조건을 바꾸려면 인자를 넘긴다 — `Start Simulation    watchdog_timeout=0.3`.
    [Arguments]    ${watchdog_timeout}=${WATCHDOG_TIMEOUT}
    ...            ${control_period}=${CONTROL_PERIOD}
    ...            ${beams}=${BEAMS}
    ...            ${heartbeat}=${HEARTBEAT}
    ...            ${seed}=${SEED}
    Start Robot Sim
    ...    watchdog_timeout=${watchdog_timeout}
    ...    control_period=${control_period}
    ...    beams=${beams}
    ...    heartbeat=${heartbeat}
    ...    seed=${seed}

Stop Simulation
    [Documentation]    스위트 종료에서 지표 요약을 로그에 남기고 정지한다(실행 중이 아니면 조용히 통과).
    ...                스위트마다 `Suite Teardown    Stop Simulation` 한 줄.
    Log Metrics And Stop

Start Fresh Simulation
    [Documentation]    테스트 사이 상태를 끊는다 — 재시작하면 주입·지표·안전 상태가 모두 초기화된다.
    ...                테스트 `[Setup]` 에서 쓰거나, 시나리오 중간에 초기 조건이 필요할 때 부른다.
    [Arguments]    ${watchdog_timeout}=${WATCHDOG_TIMEOUT}
    Start Simulation    watchdog_timeout=${watchdog_timeout}
