# Late-look futility stop + KD2 early anchor — first 8/8 (wireless day 36)

Season 2, episode 21. Day 35 closed at **7/8** with
`EB_X_ACDGLRS_AR_RA_RM`: G1 0.22 · G0 0.23 · G2 1.75 · G3 1.17 · B1 98.63 ·
B4 95.28 · B3 misattribution 0.33 · **savings 12.34 ✗**. The early-look anchor
(`RM_EA`) raised savings to 18.23 % but spent early alpha (G2 2.53 · G3 2.22).
Day 36 asks for a **savings lever that spends no alpha at all**: a late-look
**futility stop** — end a stream as "no regression" at look 6 when no column
can still reach the final boundary — plus the safe end of the early-anchor
frontier (KD2 curve, look ≤3).

Same fixed-seed Monte Carlo as #18~#35 (9 release-regression scenarios ×
30,000 reps, seeds 20261223+; synthetic streams, no bench measurements).

## 1. The lever — futility stop at look 6 (n = 380)

At look 6 an alive stream is ended as **no regression** (not a rejection) when
no column is "live". A column is live when its **projected final count at
look 7 (n = 765)** reaches γ × the boundary it would face there:

- boundary = the rate-anchored look-7 boundary at the observed background
  bucket and the **ρ = 0 row** (the narrowest row; 0.5 % → 11 · 1.0 % → 18 ·
  2.0 % → 28 = `_HI_FIXED[7]`). Using ρ_x would widen the boundary exactly for
  streams where one column is already up, stopping them too early.
- projection: the recent interval rate p_int (last interval, 191 ticks) plus
  λ × its rise over the running average p_avg, carried over the remaining 385
  ticks: `p_fut = p_int + λ (p_int − p_avg)`, `proj = K + 385 p_fut`.
  λ = 1 extrapolates the rising rate once (protects the B4 ramp); λ = 0 is the
  recent-interval rate only; λ = −1 is the plain average pace.
- an accepted level standout (`lv_hot`) is always live.
- because futility only **stops without rejecting**, it can never raise FWER
  (all four good scenarios move down or stay flat).

## 2. Rules

- **EB_X_ACDGLRS_AR_RA_RM_FS** — #35 RM + futility at look 6 (γ = 1.0, λ = 1.0).
- **EB_X_ACDGLRS_AR_RA_RM_FS_L56** — futility at looks 5 (γ = 0.5) and 6.
- **EB_X_ACDGLRS_AR_RA_RM_FS_KD2 (recommended)** — FS + KD2 early anchor
  (looks ≤ 6, persistence on) — **8/8**.
- **EB_X_ACDGLRS_AR_RA_RM_KD2** · **..._KD2_U3** — the safe end of the
  early-anchor frontier on its own (KD2 looks ≤ 6 / ≤ 3).
- Reference rows: FS_SL000 (λ = 0) · FS_SL050 · FS_AVG · FS_G080 · FS_POC ·
  FS_KD2_U3 · POC_U3.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | α drift | α burst | B1 miss | B4 miss | B3 misattr | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| *RM (#35, standing)* | 0.22 | 0.23 | 1.75 | 1.17 | 1.37 | 4.72 | 0.33 | 12.34 ✗ | **7/8** |
| RM_EA (#35, Pocock early) | 0.25 | 0.35 | 2.53 | 2.22 | 1.23 | 4.79 | 0.75 | 18.23 ✗ | 7/8 |
| **RM_FS (futility alone)** | 0.19 | 0.17 | **1.68** | 1.16 | 1.66 | 7.77 | 0.33 | 17.53 ✗ | 7/8 |
| RM_FS_L56 | 0.19 | 0.16 | 1.68 | 1.16 | 1.77 | 8.29 | 0.33 | 17.73 ✗ | 7/8 |
| RM_KD2 | 0.23 | 0.25 | 2.23 | 1.68 | 1.23 | 4.72 | 0.51 | 17.28 ✗ | 7/8 |
| RM_KD2_U3 | 0.23 | 0.23 | 1.97 | 1.22 | 1.35 | 4.72 | 0.34 | 13.78 ✗ | 7/8 |
| **RM_FS_KD2 (recommended)** | **0.20** | **0.19** | **2.16** | **1.67** | **1.45** | **7.77** | **0.51** | **22.44 ✓** | **8/8** |

- **Gate: 17 rules · 98/136 cells · 1/17 GREEN (`RM_FS_KD2`) · 16/16 numeric
  contracts**; reference rows reaching 8/8: FS_SL000 (B4 miss 10.04 — on the
  10.0 line), FS_POC (G2 2.46, margin 0.04 %p).
- vs RM: savings 12.34 → **22.44 (+10.10 %p)** · B4 miss 4.72 → 7.77 ·
  G2 1.75 → 2.16 · G3 1.17 → 1.67 · B1 miss 1.37 → 1.45 · accuracy 86.15 →
  86.74 · pooled false alarm 0.84 → 1.06 · detection 73.14 → 74.53.
- Futility alone: savings +5.19 %p with **no alpha spent** — G2 1.75 → 1.68,
  G0 0.23 → 0.17 — the whole cost lands on the B4 ramp miss (4.72 → 7.77).
- Futility exit (streams %): G0 43.9 · G1 25.2 · G2 12.7 · G3 3.6 · B1 0.3 ·
  B4 3.6 · B5 0.0. Mean runs: G0 765 → 596.1 · G1 765 → 668.0 · G2 763 →
  714.4. RM_FS_KD2 mean runs: B1 332.6 · B2 427.3 · B3 700.8 · B4 680.2 ·
  B5 481.1 · G0 596.0 · G1 668.0 · G2 711.3 · G3 742.7.

## 4. Why the slope λ matters (sweeps at look 6)

| λ | B4 detection | B4 futility exit | savings (rule only) |
|---|---|---|---|
| −1 (average pace) | 84.6 | 12.3 | 23.42 (B4 red) |
| 0 (recent interval) | 90.0 | 6.3 | 21.35 (B4 10.04 on the line) |
| 0.5 | 91.4 | 4.6 | 19.88 |
| **1.0 (op)** | **92.2** | **3.6** | 17.53 |

- γ: 1.0 → G2 exit 12.7 % · 0.75 → B4 exit 2.5 % · 0.5 → exit 0.1 %
  (G1 runs back to 765, RM again).
- futility look: adding look 5 (γ5 0.5/0.35/0.25) changes B4 92.2 → 91.7 and
  buys almost no run (B4 683.1 → 680.2) — look 6 alone.
- early anchor on top of FS: Pocock ≤6 G2 2.46 · G3 2.21 · B1 run 321.7 ·
  KD1.5 ≤6 G2 2.28 · G3 1.77 · **KD2 ≤6 G2 2.16 · G3 1.67 · B1 run 332.6** ·
  KD2 ≤3 G2 1.90 · G3 1.21 · B1 run 411.3.
- drift σ0.30: RM_FS 1.85 · RM_FS_KD2 1.88 (RM 2.06) · burst λ0.30: 2.64 /
  2.66 (RM 2.69) · ramp 8 %: 92.26 / 92.25 (RM 95.38) · 12 %: 98.62 / 98.61.

## Files

- `futility_stop.py` — `futility_boundary_at`, `futility_gamma_for`,
  `futility_projection`, `_evaluate_futility`, `futility_profile`, sweeps,
  `run(reps, only)`. All #35 methods are delegated (`DELEGATED`).
- `gate36.py` — the eight criteria × 17 rules (ref rows 16), text/JSON reports,
  16 numeric contracts (exit 0 only if all hold).
- `tests/unit/test_futility_stop.py` — 21 unit tests.

```
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only scn --json reports/wireless-day36/part_scn.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only prof,drift --json reports/wireless-day36/part_prof_drift.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only burst,ramp --json reports/wireless-day36/part_burst_ramp.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only sw_a --json reports/wireless-day36/part_sw_a.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only sw_b --json reports/wireless-day36/part_sw_b.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only sw_c --json reports/wireless-day36/part_sw_c.json
# 여섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day36/gate36.py --from-json reports/wireless-day36/run.json \
    --json reports/wireless-day36/gate.json --txt reports/wireless-day36/gate-run.txt   # 98/136칸 · 1/17 GREEN · 계약 16/16
python3 experiments/wireless/day36/gate36.py --from-json reports/wireless-day36/run.json --method EB_X_ACDGLRS_AR_RA_RM_FS_KD2
python3 -m pytest tests/unit/test_futility_stop.py -q                                    # 21 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#37) question: futility converts 385 ticks of look-6 waiting into
savings at no alpha cost, but the lever is blunt — it cannot tell the B4 ramp
(K ≈ 9 at look 6) from null noise without the λ extrapolation, and λ buys that
at the price of stopping fewer null streams. A per-look conditional-power
futility (probability that look 7 clears the boundary given the data, instead
of a point projection) or a look-5 futility guarded by a trend test is the
next thing to try.
