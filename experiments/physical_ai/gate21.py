"""21편 게이트 — 제약 조건부 재보정(라그랑주 위반 예산) · 지연 드리프트 보상을 한 화면에.

  · baseline       — 20편 재현(legacy/guard-aware × raw/guard17) · 재보정 전 값 · 20편 after 기록값 ·
                     환경(Linux x86_64 · CPython 3.12) · 고장 주입 확인
  · delay_sysid    — 지연 오프셋 탐색 5조건(지연 +2 포함) 10/10 · SysID 재식별 오차(gap·μc·μs) · 센서 지연 2틱 유지
  · constrained    — 제약 CEM 설정(예산 1.0 % · 64 에피소드 · 30×44) · 세 조건 학습 위반율 ≤1.0 % ·
                     재보정 후 위반율(마모 1.0 % · 마찰 1.0 % · 복합은 20편 유지+1000표본 확인) ·
                     평균 위반율 감소 · 평균 성공률 −2 %p 이내 · 최악 위치 · 8벌 스트림 절제(복합 1.0 %)
  · delay_comp     — before → 20편 방식(지연 여유만) → +예측 보상 → +대기명령 가드 → +가드 여유 자동 튜닝 사다리 ·
                     지연 +1 성공률 +4.0 %p · 위반 1.5→1.0 % · 지연 +2 성공률 62→63 % · 위반 6.5→3.5 % ·
                     예측 지평 = 2+e_hat · 대기명령 가드 제동 감소

    python3 experiments/physical_ai/gate21.py --json reports/physical-ai-day21/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[2]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import constrained_recal as C
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 sys.path 에 넣는다
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import constrained_recal as C  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def baseline_gate(res: dict[str, Any]) -> dict[str, Any]:
    comm = res["commissioning"]
    repro = res["baseline20"]["repro"]
    before = res["baseline20"]["before"]
    rec = res["baseline20"]["recorded_after"]
    env = res["env"]
    exp_th = [1.809805, 0.947106, 0.246969, 0.455637, 0.06649, 0.008081]
    exp_sd = [0.010878, 0.032611, 0.014838, 0.012318, 0.005235, 0.000315]
    same_post = (
        max(abs(a - b) for a, b in zip(comm["theta_hat"], exp_th)) < 1e-5
        and max(abs(a - b) for a, b in zip(comm["sd"], exp_sd)) < 1e-5
        and comm["delay"] == 2
    )
    lg, gg = repro["legacy__guard17"], repro["guard_aware__guard17"]
    lr, gr = repro["legacy__raw"], repro["guard_aware__raw"]
    checks = [
        (
            "커미셔닝 사후분포가 19편과 일치 (θ̂·sd·지연 2틱)",
            same_post,
            [comm["theta_hat"], comm["sd"], comm["delay"]],
        ),
        (
            "20편 legacy 정책 · 감시 없음 재현 — 73.0 % · 위반 9.0 % · 0.5949 m",
            lr["success_pct"] == 73.0
            and lr["violation_pct"] == 9.0
            and abs(lr["worst_x"] - 0.5949) < 5e-4,
            f"{lr['success_pct']} % / {lr['violation_pct']} % / {lr['worst_x']} m",
        ),
        (
            "20편 legacy 정책 · 17편 감시 재현 — 65.0 % · 위반 1.5 % · 0.5281 m",
            lg["success_pct"] == 65.0
            and lg["violation_pct"] == 1.5
            and abs(lg["worst_x"] - 0.5281) < 5e-4,
            f"{lg['success_pct']} % / {lg['violation_pct']} % / {lg['worst_x']} m",
        ),
        (
            "20편 감시 포함 DR · 감시 없음 재현 — 18.5 % · 위반 65.5 %",
            gr["success_pct"] == 18.5 and gr["violation_pct"] == 65.5,
            f"{gr['success_pct']} % / {gr['violation_pct']} %",
        ),
        (
            "20편 감시 포함 DR · 17편 감시 재현 — 74.0 % · 위반 1.0 % · 0.5174 m",
            gg["success_pct"] == 74.0
            and gg["violation_pct"] == 1.0
            and abs(gg["worst_x"] - 0.5174) < 5e-4,
            f"{gg['success_pct']} % / {gg['violation_pct']} % / {gg['worst_x']} m",
        ),
        (
            "20편 기록 after — 마모 77.0/1.5 · 마찰 67.0/3.5 · 지연+1 66.0/2.5 · 복합 68.5/3.5",
            rec["wear1.6"]["after"]["success_pct"] == 77.0
            and rec["wear1.6"]["after"]["violation_pct"] == 1.5
            and rec["fric1.5"]["after"]["success_pct"] == 67.0
            and rec["fric1.5"]["after"]["violation_pct"] == 3.5
            and rec["delay+1"]["after"]["success_pct"] == 66.0
            and rec["delay+1"]["after"]["violation_pct"] == 2.5
            and rec["wear1.6+fric1.5"]["after"]["success_pct"] == 68.5
            and rec["wear1.6+fric1.5"]["after"]["violation_pct"] == 3.5,
            "day20 run.json 기록값 일치",
        ),
        (
            "재보정 전 5조건 — 마모 74.5/2.0 · 마찰 43.0/0.0 · 지연+1 66.0/1.5 · 복합 40.5/0.5 · 지연+2 62.0/6.5",
            before["wear1.6"]["success_pct"] == 74.5
            and before["wear1.6"]["violation_pct"] == 2.0
            and before["fric1.5"]["success_pct"] == 43.0
            and before["fric1.5"]["violation_pct"] == 0.0
            and before["delay+1"]["success_pct"] == 66.0
            and before["delay+1"]["violation_pct"] == 1.5
            and before["wear1.6+fric1.5"]["success_pct"] == 40.5
            and before["wear1.6+fric1.5"]["violation_pct"] == 0.5
            and before["delay+2"]["success_pct"] == 62.0
            and before["delay+2"]["violation_pct"] == 6.5,
            "day20 before · drift_sweep 과 일치",
        ),
        (
            "고장 주입 확인 — 글리치·스톨 틱 > 0, 워치독 ≥ 50회",
            gg["glitch_ticks_total"] > 0
            and gg["stall_ticks_total"] > 0
            and gg["episodes_with_glitch"] > 0
            and gg["episodes_with_stall"] > 0
            and gg["watchdog_triggers_total"] >= 50,
            f"glitch {gg['glitch_ticks_total']} · stall {gg['stall_ticks_total']} · wd {gg['watchdog_triggers_total']}",
        ),
        (
            "환경 기록 — Linux x86_64 · CPython 3.12.x · numpy",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12.")
            and "Linux" in env["platform"],
            f"{env['platform']} · CPython {env['python']} · numpy {env['numpy']}",
        ),
    ]
    return _pack(checks)


def delay_sysid_gate(res: dict[str, Any]) -> dict[str, Any]:
    ds = res["delay_search"]
    sy = res["sysid"]
    wear, fric, comb = sy["wear1.6"], sy["fric1.5"], sy["wear1.6+fric1.5"]
    d1, d2 = sy["delay+1"], sy["delay+2"]
    checks = [
        (
            "지연 오프셋 탐색 — 마모·마찰·복합 모두 e=0 10/10",
            all(
                ds[k]["picks"]["0"] == 10 and ds[k]["expected"] == 0
                for k in ("wear1.6", "fric1.5", "wear1.6+fric1.5")
            ),
            {k: ds[k]["picks"] for k in ("wear1.6", "fric1.5", "wear1.6+fric1.5")},
        ),
        (
            "지연 오프셋 탐색 — 지연 +1틱 10/10 e=1",
            ds["delay+1"]["picks"]["1"] == 10 and ds["delay+1"]["expected"] == 1,
            ds["delay+1"]["picks"],
        ),
        (
            "지연 오프셋 탐색 — 지연 +2틱 10/10 e=2 (21편 추가)",
            ds["delay+2"]["picks"]["2"] == 10 and ds["delay+2"]["expected"] == 2,
            ds["delay+2"]["picks"],
        ),
        (
            "SysID 재식별 — 마모 1.6× gap 오차 ≤ 5 % · 센서 지연 2틱",
            wear["gap_err_pct"] <= 5.0 and wear["sensor_delay_pick"] == 2,
            f"gap {wear['gap_err_pct']} % · 지연 {wear['sensor_delay_pick']}틱",
        ),
        (
            "SysID 재식별 — 마찰 1.5× μc ≤ 5 % · μs ≤ 8 % · 센서 지연 2틱",
            fric["muc_err_pct"] <= 5.0
            and fric["mus_err_pct"] <= 8.0
            and fric["sensor_delay_pick"] == 2,
            f"μc {fric['muc_err_pct']} % · μs {fric['mus_err_pct']} % · 지연 {fric['sensor_delay_pick']}틱",
        ),
        (
            "SysID 재식별 — 복합 gap ≤ 5 % · μc ≤ 5 % · 센서 지연 2틱",
            comb["gap_err_pct"] <= 5.0
            and comb["muc_err_pct"] <= 5.0
            and comb["sensor_delay_pick"] == 2,
            f"gap {comb['gap_err_pct']} % · μc {comb['muc_err_pct']} % · 지연 {comb['sensor_delay_pick']}틱",
        ),
        (
            "SysID 재식별 — 지연 드리프트는 플랜트 오차 ≤ 3 % (지연은 플랜트가 아니다) · 지연 2틱 유지",
            max(
                d1["gap_err_pct"],
                d1["muc_err_pct"],
                d1["mus_err_pct"],
                d2["gap_err_pct"],
                d2["muc_err_pct"],
                d2["mus_err_pct"],
            )
            <= 3.0
            and d1["sensor_delay_pick"] == 2
            and d2["sensor_delay_pick"] == 2,
            f"지연+1 gap {d1['gap_err_pct']} % · μc {d1['muc_err_pct']} % · 지연 {d1['sensor_delay_pick']}틱",
        ),
    ]
    return _pack(checks)


def constrained_gate(res: dict[str, Any]) -> dict[str, Any]:
    cr = res["constrained_recal"]
    conds = cr["conditions"]
    w, f, c = conds["wear1.6"], conds["fric1.5"], conds["wear1.6+fric1.5"]
    abl = cr["ablation_8stream_comb"]
    cfg = res["constants"]["constrained_cem"]

    after_s = [
        w["after"]["success_pct"],
        f["after"]["success_pct"],
        c["after"]["success_pct"],
    ]
    after_v = [
        w["after"]["violation_pct"],
        f["after"]["violation_pct"],
        c["after"]["violation_pct"],
    ]
    d20_s = [
        w["day20_after"]["success_pct"],
        f["day20_after"]["success_pct"],
        c["day20_after"]["success_pct"],
    ]
    d20_v = [
        w["day20_after"]["violation_pct"],
        f["day20_after"]["violation_pct"],
        c["day20_after"]["violation_pct"],
    ]
    big_after_v = [
        w["after_big"]["violation_pct"],
        f["after_big"]["violation_pct"],
        c["after_big"]["violation_pct"],
    ]
    big_d20_v = [
        w["day20_after_big"]["violation_pct"],
        f["day20_after_big"]["violation_pct"],
        c["day20_after_big"]["violation_pct"],
    ]
    big_after_s = [
        w["after_big"]["success_pct"],
        f["after_big"]["success_pct"],
        c["after_big"]["success_pct"],
    ]
    big_d20_s = [
        w["day20_after_big"]["success_pct"],
        f["day20_after_big"]["success_pct"],
        c["day20_after_big"]["success_pct"],
    ]

    checks = [
        (
            "제약 CEM 설정 — 위반 예산 1.0 % · 64 에피소드(32 LHS × 고장 2벌) · 30세대 × 44개체 · 시드 7",
            cfg["viol_budget"] == 0.01
            and cfg["episodes_per_candidate"] == 64
            and cfg["gens"] == 30
            and cfg["pop"] == 44
            and cfg["seed"] == 7
            and cfg["lam0"] > 0,
            f"B={cfg['viol_budget']:.1%} · N={cfg['episodes_per_candidate']} · {cfg['gens']}×{cfg['pop']} · λ0 {cfg['lam0']:.0f}",
        ),
        (
            "제약 CEM 쌍대 변수 λ 가 학습 중 실제로 움직였다 (위반 예산 활성)",
            all(
                conds[k]["cem"]["lam_max"] > 0
                and conds[k]["cem"]["lam_positive_gens"] > 0
                for k in ("wear1.6", "fric1.5", "wear1.6+fric1.5")
            ),
            {
                k: (conds[k]["cem"]["lam_positive_gens"], conds[k]["cem"]["lam_max"])
                for k in ("wear1.6", "fric1.5", "wear1.6+fric1.5")
            },
        ),
        (
            "제약 CEM 학습 제약 — 마모 1.6× 학습 위반율 ≤ 1.0 % · feasible",
            w["cem"]["train_viol_pct"] <= 1.0 and w["cem"]["feasible"],
            f"{w['cem']['train_violations']}/{w['cem']['train_episodes']} = {w['cem']['train_viol_pct']} %",
        ),
        (
            "제약 CEM 학습 제약 — 마찰 1.5× 학습 위반율 ≤ 1.0 % · feasible",
            f["cem"]["train_viol_pct"] <= 1.0 and f["cem"]["feasible"],
            f"{f['cem']['train_violations']}/{f['cem']['train_episodes']} = {f['cem']['train_viol_pct']} %",
        ),
        (
            "제약 CEM 학습 제약 — 복합 드리프트 학습 위반율 ≤ 1.0 % · feasible",
            c["cem"]["train_viol_pct"] <= 1.0 and c["cem"]["feasible"],
            f"{c['cem']['train_violations']}/{c['cem']['train_episodes']} = {c['cem']['train_viol_pct']} %",
        ),
        (
            "제약 재보정 — 마모 1.6× 위반율 ≤ 1.0 % & 20편 after 이하",
            w["after"]["violation_pct"] <= 1.0
            and w["after"]["violation_pct"] <= w["day20_after"]["violation_pct"],
            f"20편 {w['day20_after']['violation_pct']} → 21편 {w['after']['violation_pct']} % (성공 {w['day20_after']['success_pct']} → {w['after']['success_pct']} %)",
        ),
        (
            "제약 재보정 — 마찰 1.5× 위반율 ≤ 1.0 % & 20편 after 이하",
            f["after"]["violation_pct"] <= 1.0
            and f["after"]["violation_pct"] <= f["day20_after"]["violation_pct"],
            f"20편 {f['day20_after']['violation_pct']} → 21편 {f['after']['violation_pct']} % (성공 {f['day20_after']['success_pct']} → {f['after']['success_pct']} %)",
        ),
        (
            "제약 재보정 — 복합 위반율 20편 after 이하 & 1000 표본 확인(2.6 % < 20편 3.9 %)",
            c["after"]["violation_pct"] <= c["day20_after"]["violation_pct"]
            and c["after_big"]["violation_pct"] < c["day20_after_big"]["violation_pct"],
            f"200표본 {c['day20_after']['violation_pct']} → {c['after']['violation_pct']} % · 1000표본 {c['day20_after_big']['violation_pct']} → {c['after_big']['violation_pct']} %",
        ),
        (
            "세 조건 평균 위반율 감소 — 20편 after 평균 2.83 % → 21편 평균 1.83 %",
            _avg(after_v) < _avg(d20_v)
            and abs(_avg(d20_v) - 2.8333) < 0.01
            and abs(_avg(after_v) - 1.8333) < 0.01,
            f"{_avg(d20_v):.2f} → {_avg(after_v):.2f} %",
        ),
        (
            "세 조건 평균 성공률 — 20편 after 대비 −2 %p 이내 (70.17 % vs 70.83 %)",
            _avg(after_s) >= _avg(d20_s) - 2.0 and abs(_avg(after_s) - 70.1667) < 0.01,
            f"{_avg(d20_s):.2f} → {_avg(after_s):.2f} % ({_avg(after_s) - _avg(d20_s):+.2f} %p)",
        ),
        (
            "마모 1.6× — 성공률 ≥ 72 % · 최악 위치 ≤ 0.57 m",
            w["after"]["success_pct"] >= 72.0 and w["after"]["worst_x"] <= 0.57,
            f"{w['after']['success_pct']} % · {w['after']['worst_x']} m",
        ),
        (
            "마찰 1.5× — 성공률 ≥ 65 % · 최악 위치 ≤ 0.55 m",
            f["after"]["success_pct"] >= 65.0 and f["after"]["worst_x"] <= 0.55,
            f"{f['after']['success_pct']} % · {f['after']['worst_x']} m",
        ),
        (
            "복합 — 성공률 ≥ 20편 after − 1 %p · 최악 위치 ≤ 0.58 m",
            c["after"]["success_pct"] >= c["day20_after"]["success_pct"] - 1.0
            and c["after"]["worst_x"] <= 0.58,
            f"{c['after']['success_pct']} % · {c['after']['worst_x']} m",
        ),
        (
            "1000 표본 확인 — 세 조건 평균 위반율 20편 after 2.77 % → 21편 1.90 % · 성공률 −3 %p 이내",
            _avg(big_after_v) < _avg(big_d20_v)
            and _avg(big_after_s) >= _avg(big_d20_s) - 3.0,
            f"위반 {_avg(big_d20_v):.2f} → {_avg(big_after_v):.2f} % · 성공 {_avg(big_d20_s):.2f} → {_avg(big_after_s):.2f} %",
        ),
        (
            "8벌 스트림 절제(복합, 256 에피소드) — 학습 위반 0.39 % · 배포 위반 1.0 % · 성공 64.5 %",
            abl["cem"]["train_viol_pct"] <= 1.0
            and abl["cem"]["train_violations"] <= 2
            and abl["after"]["violation_pct"] <= 1.0
            and abl["after"]["success_pct"] >= 60.0,
            f"학습 {abl['cem']['train_violations']}/{abl['cem']['train_episodes']} · 배포 {abl['after']['success_pct']} % / {abl['after']['violation_pct']} %",
        ),
    ]
    return _pack(checks)


def delay_comp_gate(res: dict[str, Any]) -> dict[str, Any]:
    dc = res["delay_compensation"]
    d1, d2 = dc["delay+1"], dc["delay+2"]
    l1, l2 = d1["ladder"], d2["ladder"]
    a1, a2 = d1["after"], d2["after"]
    checks = [
        (
            "지연 +1틱 · 20편 방식(감시 여유 5→6틱만) — 66.0 % · 위반 2.5 %",
            l1["day20_guard_margin_only"]["success_pct"] == 66.0
            and l1["day20_guard_margin_only"]["violation_pct"] == 2.5,
            f"{l1['day20_guard_margin_only']['success_pct']} % / {l1['day20_guard_margin_only']['violation_pct']} %",
        ),
        (
            "지연 +2틱 · 20편 방식(지연 여유만 5→7틱) — 57.0 % · 위반 6.0 %",
            l2["day20_guard_margin_only"]["success_pct"] == 57.0
            and l2["day20_guard_margin_only"]["violation_pct"] == 6.0,
            f"{l2['day20_guard_margin_only']['success_pct']} % / {l2['day20_guard_margin_only']['violation_pct']} %",
        ),
        (
            "지연 +1틱 · 대기명령 가드(gf 0.8) — 성공률 ≥ 70 % (73.0 %) · 위반 1.5 %",
            l1["plus_qguard"]["success_pct"] >= 70.0
            and l1["plus_qguard"]["violation_pct"] <= 2.0,
            f"{l1['plus_qguard']['success_pct']} % / {l1['plus_qguard']['violation_pct']} %",
        ),
        (
            "지연 +1틱 · 가드 여유 자동 튜닝 — guard_frac 0.6 선택(검증 손실 3 %p 이내) · 성공 ≥ 69 % · 위반 ≤ 1.0 %",
            d1["selected"]["guard_frac"] == 0.6
            and d1["validation"]["grid"]["0.6"]["success_pct"]
            >= d1["validation"]["best_success_pct"] - 3.0
            and a1["success_pct"] >= 69.0
            and a1["violation_pct"] <= 1.0,
            f"gf {d1['selected']['guard_frac']} · {a1['success_pct']} % / {a1['violation_pct']} %",
        ),
        (
            "지연 +1틱 · 20편 after(66.0 % / 2.5 %) 대비 성공 +4.0 %p · 위반 −1.5 %p",
            a1["success_pct"] >= 66.0 + 4.0 and a1["violation_pct"] <= 2.5 - 1.5,
            f"성공 {a1['success_pct'] - 66.0:+.1f} %p · 위반 {a1['violation_pct'] - 2.5:+.1f} %p",
        ),
        (
            "지연 +2틱 · 대기명령 가드(gf 0.8) — 성공률 ≥ 60 % (63.0 %) · 위반 ≤ 4.0 % (3.5 %)",
            l2["plus_qguard"]["success_pct"] >= 60.0
            and l2["plus_qguard"]["violation_pct"] <= 4.0,
            f"{l2['plus_qguard']['success_pct']} % / {l2['plus_qguard']['violation_pct']} %",
        ),
        (
            "지연 +2틱 · 가드 여유 자동 튜닝 — guard_frac 0.8 선택 · 성공 ≥ before 62.0 % (63.0 %)",
            d2["selected"]["guard_frac"] == 0.8 and a2["success_pct"] >= 62.0,
            f"gf {d2['selected']['guard_frac']} · {a2['success_pct']} %",
        ),
        (
            "지연 +2틱 · 위반율 6.5 → 3.5 % (절반 이하로, −3.0 %p) · 최악 위치 ≤ 0.58 m",
            a2["violation_pct"] <= 3.5
            and l2["before"]["violation_pct"] - a2["violation_pct"] >= 3.0
            and a2["worst_x"] <= 0.58,
            f"{l2['before']['violation_pct']} → {a2['violation_pct']} % · 최악 {a2['worst_x']} m",
        ),
        (
            "지연 +2틱 · 20편 방식(57.0 %) 대비 성공 +6.0 %p · before(62.0 %) 대비 +1.0 %p",
            a2["success_pct"] >= 57.0 + 6.0 and a2["success_pct"] >= 62.0 + 1.0,
            f"20편 방식 대비 {a2['success_pct'] - 57.0:+.1f} %p · before 대비 {a2['success_pct'] - 62.0:+.1f} %p",
        ),
        (
            "예측 지평 보상 — lead_ticks = e_hat (1틱 · 2틱) · t_del = 5 + e_hat (6 · 7틱)",
            d1["lead_ticks"] == 1.0
            and d1["t_del_ticks"] == 6.0
            and d2["lead_ticks"] == 2.0
            and d2["t_del_ticks"] == 7.0,
            f"지연+1 lead {d1['lead_ticks']} · t_del {d1['t_del_ticks']} / 지연+2 lead {d2['lead_ticks']} · t_del {d2['t_del_ticks']}",
        ),
        (
            "대기명령 가드 — 제동 개입이 20편 가드보다 줄고도(3483 < 4168 · 3553 < 4527) 더 안전",
            l1["plus_qguard"]["guard_brake_ticks_total"]
            < l1["plus_predictor_lead"]["guard_brake_ticks_total"]
            and l2["plus_qguard"]["guard_brake_ticks_total"]
            < l2["plus_predictor_lead"]["guard_brake_ticks_total"]
            and l1["plus_qguard"]["guard_brake_ticks_total"] > 0,
            f"지연+1 {l1['plus_qguard']['guard_brake_ticks_total']} < {l1['plus_predictor_lead']['guard_brake_ticks_total']} · "
            f"지연+2 {l2['plus_qguard']['guard_brake_ticks_total']} < {l2['plus_predictor_lead']['guard_brake_ticks_total']}",
        ),
        (
            "지연 두 조건 평균 — 성공 61.5 → 66.5 % (+5.0 %p) · 위반 4.25 → 2.25 % (−2.0 %p)",
            abs(
                (
                    (
                        l1["day20_guard_margin_only"]["success_pct"]
                        + l2["day20_guard_margin_only"]["success_pct"]
                    )
                    / 2
                )
                - 61.5
            )
            < 0.01
            and abs(((a1["success_pct"] + a2["success_pct"]) / 2) - 66.5) < 0.01
            and abs(((a1["violation_pct"] + a2["violation_pct"]) / 2) - 2.25) < 0.01,
            f"성공 {a1['success_pct']} / {a2['success_pct']} % · 위반 {a1['violation_pct']} / {a2['violation_pct']} %",
        ),
    ]
    return _pack(checks)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "baseline": baseline_gate(res),
        "delay_sysid": delay_sysid_gate(res),
        "constrained": constrained_gate(res),
        "delay_comp": delay_comp_gate(res),
    }
    return {
        "gates": gates,
        "green": all(g["green"] for g in gates.values()),
        "passed": sum(g["passed"] for g in gates.values()),
        "total": sum(g["total"] for g in gates.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--json", default=None, help="constrained_recal.py --json 결과 경로"
    )
    args = ap.parse_args()
    p = (
        Path(args.json)
        if args.json
        else _ROOT / "reports" / "physical-ai-day21" / "run.json"
    )
    res = json.loads(p.read_text(encoding="utf-8"))
    report = evaluate(res)
    for name in ("baseline", "delay_sysid", "constrained", "delay_comp"):
        g = report["gates"][name]
        print(f"[{name}] {g['passed']}/{g['total']} {'GREEN' if g['green'] else 'RED'}")
        for c in g["checks"]:
            print(f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']}  ({c['value']})")
    print(
        f"→ 게이트 {report['passed']}/{report['total']} · {'GREEN' if report['green'] else 'RED'}"
    )
    return 0 if report["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
