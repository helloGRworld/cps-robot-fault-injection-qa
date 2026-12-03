*** Settings ***
Documentation       Day 7 · 시나리오 05 — 센서 드리프트·노이즈와 복구(sensor noise / recovery).
...
...                 질문: "안전정지가 한 번도 안 났는데 로봇이 지도 밖에 있다. 어떤 지표가 그것을 말하는가?"
...
...                 드리프트는 물리를 건드리지 않고 **위치 추정만** 틀어놓는다(엔코더 스케일 오차 ·
...                 자이로 바이어스). 그래서 01~04 와 정반대의 실패 모양이 된다.
...                 · 안전정지 0회 — 경보기는 조용하다
...                 · 도착 간격 100 ms · 유실 0 % — 링크도 완벽하다
...                 · 그런데 /odom 은 4 s 만에 rms 46 mm · 최대 80 mm 어긋난다(정답 대비)
...                 "아무도 모르는 사이에 틀리는" 고장이라, 잡는 지표가 `odom_noise` 하나뿐이다.
...
...                 복구는 두 단계로 잰다.
...                 · 05-3 고장 해제 후 — rms 는 누적값이라 지우지 않고도 줄어든다(46.4 → 37.9 mm).
...                   새로 도착한 프레임에 바이어스가 없다는 뜻이다.
...                 · 05-4 해제 후 6 s 궤적이 클린 6 s 기준선과 **비트 단위로 같다**(final_x 1.77142 m).
...                   추정 오차는 물리에 아무 흔적도 남기지 않았다 — 위험은 "지도와의 불일치"에만 있다.
Resource            ../resources/common.resource

Suite Setup         Start Simulation
Suite Teardown      Stop Simulation

Test Setup          Start Fresh Simulation

Test Tags           scenario    sensor    drift    day7


*** Variables ***
${DRIFT_MMPS}       20.0
${DRIFT_YAW_MRADPS}    10.0
# 클린 6 s 기준선(Day 7 실측 — 01 스위트의 4 s 기준선을 6 s 로 늘린 값)
${CLEAN_6S_FINAL_X}     1.77142
${CLEAN_6S_DISTANCE}    1.7669


*** Keywords ***
Inject Drift And Drive
    [Documentation]    엔코더 드리프트(20 mm/s · yaw 10 mrad/s)를 얹고 `duration` 초 주행.
    [Arguments]    ${duration}=4.0
    Inject Sensor Drift    odom_mmps=${DRIFT_MMPS}    yaw_mradps=${DRIFT_YAW_MRADPS}
    Hold Velocity    ${LINEAR_SPEED}    ${duration}


*** Test Cases ***
Drift Worsens Odometry Without A Safety Stop
    [Documentation]    4 s 주행에서 /odom 오차 rms 46 mm · 최대 80 mm. 그런데 안전정지는 0회이고
    ...                상태는 `NOMINAL` 그대로다. 안전 로직만 보는 모니터링이 이 고장을 놓치는 이유.
    Inject Drift And Drive    4.0
    ${rms}=    Get Metric    odom_noise
    ${max}=    Get Metric    odom_noise_max
    ${samples}=    Get Metric    odom_noise.samples
    ${trips}=    Get Metric    watchdog_trips
    ${state}=    Get Safety State
    Should Be True    ${rms} >= 0.03
    ...    위치 추정 오차가 기대(46 mm rms)에 못 미친다: ${rms} m
    Should Be True    ${max} >= 0.06
    ...    최대 오차가 기대(80 mm)에 못 미친다: ${max} m
    Should Be True    ${samples} >= 150
    ...    짝지어진 odom 프레임이 너무 적다: ${samples} 쌍
    Should Be Equal As Integers    ${trips}    0    드리프트가 안전정지를 냈다(나면 안 된다)
    Should Be Equal    ${state}    NOMINAL

The Link Looks Perfect While The Estimate Is Wrong
    [Documentation]    같은 주행에서 링크 지표는 기준선과 같다 — 간격 100 ms · 유실 0 % · 재정렬 0.
    ...                "통신은 정상, 위치는 거짓"이 한 화면에 같이 있어야 05-1 의 rms 가 의미를 갖는다.
    Inject Drift And Drive    4.0
    ${gap}=    Get Metric    arrival_gap_ms
    ${loss}=    Get Metric    loss_pct
    ${reordered}=    Get Metric    reordered
    ${delivered}=    Get Metric    cmd_vel.delivered
    ${sent}=    Get Metric    cmd_vel.sent
    Should Be Equal As Integers    ${delivered}    ${sent}
    Should Be Equal As Numbers    ${loss}    0
    Should Be Equal As Integers    ${reordered}    0
    Should Be True    ${gap} >= 90 and ${gap} <= 110
    ...    드리프트가 링크 지표를 흔들었다(흔들면 안 된다): ${gap} ms

Clearing The Fault Stops The Error Accumulating
    [Documentation]    고장을 걷어내고 2 s 더 달리면 누적 rms 가 46.4 → 37.9 mm 로 줄어든다. rms 는
    ...                전체 프레임 평균이므로, 새 프레임에 바이어스가 없으면 평균이 끌려 내려간다 —
    ...                같은 실행 안에서 "회복이 시작됐다"를 보이는 가장 직접적인 지표다.
    Inject Drift And Drive    4.0
    ${rms_before}=    Get Metric    odom_noise
    Clear Injected Faults
    Hold Velocity    ${LINEAR_SPEED}    2.0
    ${rms_after}=    Get Metric    odom_noise
    ${samples}=    Get Metric    odom_noise.samples
    ${trips}=    Get Metric    watchdog_trips
    ${state}=    Get Safety State
    Should Be True    ${rms_before} > 0.04
    ...    해제 전 오차가 기대(46 mm)에 못 미친다: ${rms_before} m
    Should Be True    ${rms_after} < ${rms_before}
    ...    해제 후에도 누적 오차가 줄지 않았다(바이어스가 남아 있다): ${rms_after} m
    Should Be True    ${samples} >= 250
    ...    해제 후 프레임이 충분히 쌓이지 않았다: ${samples} 쌍
    Should Be Equal As Integers    ${trips}    0
    Should Be Equal    ${state}    NOMINAL

Recovery Restores The Nominal Trajectory
    [Documentation]    해제 후 6 s 의 최종 위치가 클린 6 s 기준선(1.77142 m)과 같다 — 추정 오차는
    ...                물리에 흔적을 남기지 않았다. 그래서 "드리프트가 위험한 이유"는 물리가 아니라
    ...                지도·경로 계획이 보는 좌표가 틀어진다는 데 있다(Day 8 리포트의 궤적 비교 대상).
    Inject Drift And Drive    4.0
    Clear Injected Faults
    Hold Velocity    ${LINEAR_SPEED}    2.0
    ${final_x}=    Get Metric    final_x_m
    ${distance}=    Get Metric    distance_m
    Should Be True    ${final_x} > ${CLEAN_6S_FINAL_X} - 0.001 and ${final_x} < ${CLEAN_6S_FINAL_X} + 0.001
    ...    해제 후 궤적이 클린 기준선(1.77142 m)과 다르다: ${final_x} m
    Should Be True    ${distance} > ${CLEAN_6S_DISTANCE} - 0.001 and ${distance} < ${CLEAN_6S_DISTANCE} + 0.001
    ...    해제 후 이동 거리가 클린 기준선(1.7669 m)과 다르다: ${distance} m
