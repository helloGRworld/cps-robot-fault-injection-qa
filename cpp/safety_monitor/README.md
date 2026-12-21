# safety_monitor — C++17 + GoogleTest 로봇 안전 감시 미니 모듈

관절 로봇 제어기가 명령을 내보내기 전에 거쳐야 하는 **결정론적 안전 감시** 상태기계다.
시계는 호출자가 넘기는 제어기·시뮬레이션 시간만 쓰고, 스레드도 벽시계도 전역 상태도 없다 —
같은 입력이면 같은 판정이 나온다.

## 빌드·실행 3줄

```bash
cmake -S cpp/safety_monitor -B cpp/safety_monitor/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/safety_monitor/build
ctest --test-dir cpp/safety_monitor/build --output-on-failure
```

- 요구: CMake ≥ 3.16, C++17 컴파일러(`g++`/`clang++`), GoogleTest.
- GoogleTest가 시스템에 있으면 `find_package(GTest)`로 쓰고, 없으면 CMake가
  `v1.15.2`를 `FetchContent`로 자동으로 받아 빌드한다(네트워크 필요).
  네트워크도 없고 직접 설치만 하겠다면 `-DSAFETY_MONITOR_FETCH_GTEST=OFF`로 끄고
  `libgtest-dev` 같은 패키지를 설치하면 된다.
- 테스트 실행 파일만 바로 돌려도 된다: `cpp/safety_monitor/build/test_safety_monitor`
  (30 tests from 2 test suites, **30 passed**).

## 설계 의도

DDS·ROS2 어댑터나 실기 드라이버와 분리된 **순수 C++ 코어**다. 호출자는 매 제어 주기마다
명령 하트비트(`note_command(t)`)와 센서 샘플(`RobotSample`)을 넣고, `motion_allowed()`가
true일 때만 명령을 내보낸다. 위반은 모두 **래치(fault mask)** 되어 조건이 사라져도
명시적이고 안전한 `reset()` 전까지 동작을 막는다.

| 감시 | 규칙 | 결과 플래그 |
|---|---|---|
| Watchdog | 마지막 `note_command(t)` 이후 샘플 시간과의 차이가 `timeout_s` **초과**면 위반. 명령을 한 번도 못 받은 기동 직후도 fail-safe(위반)다. 경계값 `age == timeout_s`는 허용 | `kWatchdog` |
| 관절 한계 | 관절별 위치 `[pos_min, pos_max]`(포함), `|velocity| ≤ vel_max`, `|torque| ≤ torque_max`. 경계값 정확히 일치는 허용 | `kJointLimit` · `kVelocity` · `kTorque` |
| 접촉/충돌 | `contact_force ≥ trip_force`가 `debounce_ticks`번 **연속**이어야 트립(단발 스파이크·간헐 노이즈는 무시). 트립 후에는 `contact_force < clear_force`가 되기 전까지 유지(히스테리시스 밴드) | `kContact` |
| 비상정지 | `assert_estop()`은 즉시 래치. `release_estop()`은 라인만 내릴 뿐 래치는 유지 — `reset()`이 필요하다 | `kEstop` |
| 잘못된 입력 | NaN/Inf, 관절 벡터 길이 불일치, 시간 역행 | `kInvalid` |

**안전한 리셋.** `reset()`은 다음 조건을 모두 만족할 때만 성공한다 —
E-stop 라인이 내려가 있고, 가장 최근 샘플에서 살아 있는 위반(`live_violations()`)이
하나도 없을 때. 위반이 살아 있는 동안 `reset()`은 `false`를 돌려주고 래치를 그대로 둔다.

```cpp
safety_monitor::MonitorConfig cfg;
cfg.joints = {{-1.5, 1.5, 2.0, 30.0}};              // pos_min, pos_max, vel_max, torque_max
cfg.contact = {60.0, 20.0, 3};                       // trip N, clear N, debounce ticks
cfg.watchdog = {0.5, true};                          // timeout s, enabled

safety_monitor::SafetyMonitor monitor(cfg);
monitor.note_command(0.0);                           // 제어기가 보낸 명령 하트비트
const auto fault = monitor.step(sample);             // 매 제어 주기
if (!monitor.motion_allowed()) {
  // 정지 명령을 내보낸다. 조건이 풀린 뒤에도 monitor.reset()이 true일 때까지 유지.
}
```

## 파일

| 파일 | 내용 |
|---|---|
| `include/safety_monitor.hpp` | 공개 API — 설정 구조체, `Fault` 비트 마스크, `SafetyMonitor` |
| `src/safety_monitor.cpp` | 상태기계 구현과 설정 검증 |
| `tests/test_safety_monitor.cpp` | GoogleTest 30건 — 정상·경계값·한계 위반·디바운스/히스테리시스·워치독·E-stop 래치·리셋 거부/성공·잘못된 입력·설정 검증 |
| `CMakeLists.txt` | `safety_monitor` 정적 라이브러리 + GoogleTest(로컬 또는 FetchContent) |

## 한계

- 실기 드라이버·RT 스케줄러·ROS2 메시지 어댑터는 범위 밖이다(이 저장소의 Python 안전 코어가
  같은 원칙을 ROS2 쪽에서 검증한다).
- 힘·토크 센서 잡음 모델이나 필터는 넣지 않았다 — 들어오는 샘플은 이미 필터링된 값으로 본다.
