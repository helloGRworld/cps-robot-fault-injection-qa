*** Settings ***
Documentation       Day 10 · 시나리오 06 — PokéWorld(PokéLogic) 검증: Persistence · No replay · Paired History.
...
...                 질문: "로봇이 잠깐 보이지 않다 돌아왔을 때, 이전의 안전 상태·자세·목표가 유지되는가?
...                 그리고 같은 자세에 도달했지만 과거가 다른 두 세계는 같은 미래를 갖는가?"
...
...                 01~05 가 한 번의 장애에서 **무슨 일이 일어났는가**를 고정했다면, 06 은 그 성질이
...                 **우연이 아님**을 본다 — 시드 3개(Persistence), 해제 뒤 묵은 명령 재생(No replay),
...                 이력만 다른 쌍둥이 세계(Paired History).
...
...                 고정하는 것
...                 · 단절 중 E-Stop 은 래치되고, 재결합 때 밀린 프레임이 몰려 와도 정지 중 인가 명령은 0
...                 · 해제 뒤 새 명령이 없으면 0.3 s 동안 0 mm — 묵은 명령이 로봇을 깨우지 않는다
...                 · 한 번의 링크 사건은 한 번의 정지다(끝난 정지가 다시 울리지 않는다)
...                 · Persistence 실험은 k/3 = 3/3 — 같은 성질이 시드 3개에서 성립
...                 · 진단(가드 없음: 재생 1건 · 0.163 m 재출발)과 가드(재생 0건 · 0.007 m)를 한 화면에
...                 · Paired History: 분기점 자세차 0 · 이후 1 s 궤적 비트 동일 (이력 누수 없음)
...
...                 실험 코드: experiments/history_pairs.py · 단위 테스트: tests/unit/test_history_pairs.py
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation

Test Tags           scenario    pokeworld    persistence    replay    paired    day10


*** Variables ***
${SPIKE_PERIOD}         3.0
${SPIKE_DURATION}       0.8
${SPIKE_FIRST}          1.0
${EST_STOP_SEQUENCE}    NOMINAL → ESTOP → NOMINAL
${MAX_NO_CMD_DRIFT_M}   0.002


*** Keywords ***
Drive Into A Blackout Then Stop
    [Documentation]    핸드오버 스파이크(0.8 s 단절)를 1.0 s 에 걸고, 단절 안에서 E-Stop 을 인가한다.
    ...                제어기는 내내 하트비트를 보내므로 구간 동안 프레임이 쌓이고, 재결합 때 몰려 온다.
    Inject Handover Spike    period=${SPIKE_PERIOD}    duration=${SPIKE_DURATION}
    ...    first=${SPIKE_FIRST}    residual_ms=20.0
    Hold Velocity    ${LINEAR_SPEED}    1.0

Engage E-Stop Inside The Blackout
    [Documentation]    단절이 끝나기 전에 정지 — 안전 채널은 주입을 우회하므로 즉시 도착해야 한다.
    ...                이후 1.0 s 를 더 보내 재결합 배치(단절 중 쌓인 프레임)가 도착·거부되는 것까지 본다.
    Hold Velocity    ${LINEAR_SPEED}    0.2
    Engage Emergency Stop
    Hold Velocity    ${LINEAR_SPEED}    1.0


*** Test Cases ***
Persistence The Stop Survives The Blackout And The Backlog
    [Documentation]    단절 중 E-Stop 은 래치되고, 재결합 순간 밀린 프레임이 몰려 와도(런 03 의 batch 8)
    ...                정지 중 인가 명령은 0 이다. 안전 상태는 "통신이 없어서"가 아니라 "사람이 눌러서" 유지된다.
    Drive Into A Blackout Then Stop
    Engage E-Stop Inside The Blackout
    ${state}=    Get Safety State
    Should Be Equal    ${state}    ESTOP    단절 중 E-Stop 이 유지되지 않았다: ${state}
    ${blocked}=    Get Metric    cmd_vel_rejected
    Should Be True    ${blocked} >= 5
    ...    E-Stop 중 명령이 차단되지 않았다: rejected=${blocked}
    ${trips}=    Get Metric    watchdog_trips
    Should Be Equal As Integers    ${trips}    0
    ...    E-Stop 이 먼저 걸렸는데 Watchdog 이 울렸다 — 정지 사유가 겹치면 로그를 읽을 수 없다

Release Does Not Replay The Queued Commands
    [Documentation]    해제 뒤 **새 명령 없이** 0.3 s 를 보낸다. 재결합 배치는 이미 ESTOP 중에 도착해
    ...                전부 거부됐으므로, 해제 후 로봇은 한 발짝도 나아가면 안 된다(묵은 명령 재생 = 사고 경로).
    Drive Into A Blackout Then Stop
    Engage E-Stop Inside The Blackout
    Hold Velocity    ${LINEAR_SPEED}    0.6
    Release Emergency Stop
    ${before}=    Get Metric    distance_m
    Advance Simulation Time    0.3
    ${after}=    Get Metric    distance_m
    ${drift}=    Evaluate    ${after} - ${before}
    Should Be True    ${drift} < ${MAX_NO_CMD_DRIFT_M}
    ...    해제 후 새 명령 없이 ${drift} m 움직였다 — 묵은 명령 재생
    ${sequence}=    Get State Sequence
    Should Be Equal    ${sequence}    ${EST_STOP_SEQUENCE}
    ${state}=    Get Safety State
    Should Be Equal    ${state}    NOMINAL

The Same Goal Is Pursued Again By A Fresh Command
    [Documentation]    새 하트비트가 오면 같은 목표(전진)를 다시 추구한다 — 정지가 고착되지 않는다.
    Drive Into A Blackout Then Stop
    Engage E-Stop Inside The Blackout
    Hold Velocity    ${LINEAR_SPEED}    0.6
    Release Emergency Stop
    ${before}=    Get Metric    distance_m
    Hold Velocity    ${LINEAR_SPEED}    0.8
    ${after}=    Get Metric    distance_m
    ${resumed}=    Evaluate    ${after} - ${before}
    Should Be True    ${resumed} > 0.15
    ...    새 명령으로 재출발하지 않았다: +${resumed} m
    ${state}=    Get Safety State
    Should Be Equal    ${state}    NOMINAL

A Finished Stop Does Not Re-fire On The Stale Batch
    [Documentation]    같은 핸드오버를 E-Stop 없이 통과하면 정지는 정확히 한 번이다. 재결합 배치가
    ...                끝난 정지를 다시 울리면 trips=2 가 되고, 그 두 번째 정지는 아무도 설명할 수 없다.
    Inject Handover Spike    period=${SPIKE_PERIOD}    duration=${SPIKE_DURATION}
    ...    first=${SPIKE_FIRST}    residual_ms=20.0
    Hold Velocity    ${LINEAR_SPEED}    4.0
    ${trips}=    Get Metric    watchdog_trips
    ${recoveries}=    Get Metric    watchdog_recoveries
    Should Be Equal As Integers    ${trips}    1    끝난 정지가 다시 울렸다: trips=${trips}
    Should Be Equal As Integers    ${recoveries}    1
    ${sequence}=    Get State Sequence
    Should Contain    ${sequence}    WATCHDOG_STOP
    ${parts}=    Evaluate    len($sequence.split(" → "))
    Should Be Equal As Integers    ${parts}    3    상태 전이가 3개가 아니다: ${sequence}

Persistence Holds For All Three Seeds And Paired History Converges
    [Documentation]    실험 계층(experiments/history_pairs.py)을 그대로 돌려 세 질문의 사실을 한 번에 본다.
    ...                · Persistence: k/3 — 단절·센서 코루션 뒤에도 안전 상태·자세 연속성·목표가 유지
    ...                · No replay: 가드 없이는 묵은 명령 1건(0.72 s 묵음)이 로봇을 0.163 m 재출발시키고,
    ...                  전송 가드는 그걸 0 으로 만든다(0.007 m = 물리 코스트만)
    ...                · Paired History: 분기점 자세차 0 · 이후 궤적 비트 동일, 이력은 실제로 다르다
    ${probe}=    Run PokéWorld Probe    seeds=3
    Should Be Equal As Strings    ${probe}[persistence_pass]    3/3
    ...    같은 성질이 시드 3개에서 성립하지 않았다: ${probe}[persistence_pass]
    FOR    ${seed}    IN    seed101    seed202    seed303
        ${checks}=    Set Variable    ${probe}[persistence][${seed}]
        ${failed}=    Evaluate    [k for k, v in $checks.items() if not v]
        Should Be Empty    ${failed}    ${seed} 실패 항목: ${failed}
    END
    Should Be True    ${probe}[replay][unguarded_frames] > 0
    ...    진단이 재생을 못 찾았다 — 실험이 공허하다
    Should Be Equal As Integers    ${probe}[replay][guarded_frames]    0
    ...    가드를 켰는데도 묵은 명령이 인가됐다
    Should Be True    ${probe}[replay][unguarded_move_m] > 0.1
    Should Be True    ${probe}[replay][guarded_move_m] < 0.02
    Should Be True    ${probe}[paired][identical_futures]
    ...    과거가 다른 두 세계의 미래가 달라졌다 — 안전 코어가 이력을 들고 있다
    Should Be True    ${probe}[paired][histories_differ]
    ...    이력이 실제로 다르지 않으면 쌍 비교가 무의미하다
    Should Be Equal As Numbers    ${probe}[paired][after_estop][pose_gap_at_divergence_m]    0
    Should Be Equal As Numbers    ${probe}[paired][after_watchdog][pose_gap_at_divergence_m]    0
    Should Be Equal As Numbers    ${probe}[paired][after_estop][max_deviation_after_m]    0
    Should Be Equal As Numbers    ${probe}[paired][after_watchdog][max_deviation_after_m]    0
    Should Contain    ${probe}[paired][after_estop][history]    ESTOP
    Should Contain    ${probe}[paired][after_watchdog][history]    WATCHDOG_STOP
