"""차량 SW QA #32 — CAN FD 오류 속박(TEC/REC · BUS_OFF · ESI · 중재) 단위 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.vehicle_sw.canfd_error_state import canfd_error_model as MD
    from experiments.vehicle_sw.canfd_error_state import canfd_error_sim as SIM
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.vehicle_sw.canfd_error_state import canfd_error_model as MD  # type: ignore
    from experiments.vehicle_sw.canfd_error_state import canfd_error_sim as SIM  # type: ignore


class TestConstants:
    def test_thresholds(self) -> None:
        assert MD.TEC_PASSIVE == 127
        assert MD.REC_PASSIVE == 127
        assert MD.TEC_BUSOFF == 255
        assert MD.TEC_STEP_UP == 8
        assert MD.REC_STEP_UP == 1
        assert MD.REC_STEP_UP_AFTER_FLAG == 8
        assert MD.REC_CLAMP == 127

    def test_recovery_bits(self) -> None:
        assert MD.BUSOFF_RECOVERY_SEQ == 128
        assert MD.BUSOFF_RECOVERY_SEQ_BITS == 11
        assert MD.BUSOFF_RECOVERY_TOTAL_BITS == 1408
        assert MD.BUSOFF_RECOVERY_US == 2816.0

    def test_reason_priority_order(self) -> None:
        assert MD.REASON_PRIORITY[0] == "ERROR_FLAG_POLARITY"
        prio = MD.REASON_PRIORITY
        assert prio.index("ESI_MISMATCH") < prio.index("CRC_WIDTH_MISMATCH")
        assert len(MD.REASON_PRIORITY) == 8


class TestArbitration:
    def test_std_beats_ext_on_same_base_id(self) -> None:
        res = MD.arbitrate(0x210, False, 0x08400001, True)
        assert res.winner == "A"
        assert res.diff_bit == 12
        assert res.field == "rrs_ide"

    def test_ext_vs_ext_decides_in_ext_id(self) -> None:
        res = MD.arbitrate(0x08400001, True, 0x08400002, True)
        assert res.winner == "A"
        assert res.diff_bit == 30
        assert res.field == "ext_id"

    def test_std_vs_std_last_base_bit(self) -> None:
        res = MD.arbitrate(0x211, False, 0x210, False)
        assert res.winner == "B"
        assert res.diff_bit == 11
        assert res.field == "base_id"

    def test_ext_base_id_differs(self) -> None:
        res = MD.arbitrate(0x08400001, True, 0x08440000, True)
        assert res.winner == "A"
        assert res.diff_bit == 11
        assert res.field == "base_id"

    def test_identical_std_frames_tie(self) -> None:
        res = MD.arbitrate(0x210, False, 0x210, False)
        assert res.winner == "TIE"

    def test_faulty_truncated_ext_arbitration_flips_winner(self) -> None:
        good = MD.arbitrate(0x08400001, True, 0x08400002, True)
        bad = MD.arbitrate_faulty("ext_id_truncated", 0x08400001, True, 0x08400002,
            True)
        assert good.winner == "A"
        assert bad.winner == "B"

    def test_faulty_truncated_still_compares_base_id(self) -> None:
        bad = MD.arbitrate_faulty("ext_id_truncated", 0x08400001, True, 0x08440000,
            True)
        assert bad.winner == "A"


class TestFrames:
    def test_ext_headers_lengths(self) -> None:
        assert len(MD.std_header(0x210, 0, 0, 8)) == 22
        assert len(MD.ext_header(0x08400001, 1, 0, 10)) == 41

    def test_ext_header_fields(self) -> None:
        bits = MD.ext_header(0x08400001, 1, 1, 10)
        assert bits[0] == 0
        assert sum(b << (10 - i) for i, b in enumerate(bits[1:12])) == 0x210
        assert bits[12] == 1 and bits[13] == 1
        assert sum(b << (17 - i) for i, b in enumerate(bits[14:32])) == 0x00001
        assert bits[-6] == 1  # BRS
        assert bits[-5] == 1  # ESI

    def test_crc_width_by_dlc(self) -> None:
        assert MD.crc_width_for_dlc(10) == 17
        assert MD.crc_width_for_dlc(11) == 21
        assert MD.crc_width_for_len(16) == 17
        assert MD.crc_width_for_len(20) == 21

    def test_std_frame_vector(self) -> None:
        enc = MD.encode_frame(MD.SPECS["A210"], esi=0)
        assert enc.ide == 0
        assert enc.crc_width == 17
        assert enc.crc == 0x019285
        assert enc.stuff_count == 3
        assert enc.bit_count == 129
        assert enc.duration_us == 258.0

    def test_ext16_frame_vector(self) -> None:
        enc = MD.encode_frame(MD.SPECS["C_EXT16"], esi=0)
        assert enc.ide == 1
        assert enc.base_id == 0x210
        assert enc.ext_id == 0x00001
        assert enc.crc_width == 17
        assert enc.crc == 0x00568E
        assert enc.duration_us == 181.5

    def test_ext24_frame_uses_crc21(self) -> None:
        enc = MD.encode_frame(MD.SPECS["D_EXT24"], esi=0)
        assert enc.crc_width == 21
        assert enc.crc == 0x1FDB42
        assert enc.data_len == 24

    def test_brs0_frame_runs_at_nominal(self) -> None:
        enc = MD.encode_frame(MD.SPECS["A210"], esi=0)
        assert enc.duration_us == enc.bit_count * MD.NOMINAL_BIT_US

    def test_ext_duration_shorter_than_nominal_when_brs(self) -> None:
        enc = MD.encode_frame(MD.SPECS["C_EXT16"], esi=0)
        assert enc.duration_us < enc.bit_count * MD.NOMINAL_BIT_US


class TestConfinement:
    def test_initial_state(self) -> None:
        node = MD.Confinement()
        assert node.mode() == MD.MODE_ACTIVE
        assert node.esi() == 0
        assert node.error_flag() == MD.ERROR_FLAG_ACTIVE

    def test_tec_passive_boundary(self) -> None:
        node = MD.Confinement()
        for _ in range(16):
            node.on_tx_error()
        assert node.tec == 128
        assert node.mode() == MD.MODE_PASSIVE
        assert node.esi() == 1
        assert node.error_flag() == MD.ERROR_FLAG_PASSIVE

    def test_tec_127_remains_active(self) -> None:
        node = MD.Confinement(tec=128)
        node.on_tx_ok()
        assert node.tec == 127
        assert node.mode() == MD.MODE_ACTIVE

    def test_tec_busoff_at_256(self) -> None:
        node = MD.Confinement()
        for _ in range(32):
            node.on_tx_error()
        assert node.tec == 256
        assert node.bus_off is True
        assert node.mode() == MD.MODE_BUSOFF

    def test_tec_255_not_busoff(self) -> None:
        node = MD.Confinement(tec=247)
        node.on_tx_error()
        assert node.tec == 255
        assert node.bus_off is False
        assert node.mode() == MD.MODE_PASSIVE

    def test_rec_passive_boundary(self) -> None:
        node = MD.Confinement()
        for _ in range(127):
            node.on_rx_error()
        assert node.rec == 127
        assert node.mode() == MD.MODE_ACTIVE
        node.on_rx_error()
        assert node.rec == 128
        assert node.mode() == MD.MODE_PASSIVE

    def test_rec_after_flag_increments_by_8(self) -> None:
        node = MD.Confinement()
        node.on_rx_error(after_flag=True)
        assert node.rec == 8

    def test_rec_clamps_to_127_on_success(self) -> None:
        node = MD.Confinement(rec=150)
        node.on_rx_ok()
        assert node.rec == 127
        assert node.mode() == MD.MODE_ACTIVE

    def test_passive_exit_needs_both_counters(self) -> None:
        node = MD.Confinement(tec=0, rec=128)
        node.on_tx_ok()
        assert node.mode() == MD.MODE_PASSIVE
        node.on_rx_ok()
        assert node.mode() == MD.MODE_ACTIVE

    def test_recover_resets_counters(self) -> None:
        node = MD.Confinement(tec=256, rec=40)
        node.bus_off = True
        node.recover()
        assert node.bus_off is False
        assert node.tec == 0
        assert node.rec == 0

    def test_fault_ack_uncounted(self) -> None:
        node = MD.Confinement(fault="ack_error_uncounted")
        for _ in range(20):
            node.on_tx_error("ack")
        assert node.tec == 0
        assert node.mode() == MD.MODE_ACTIVE

    def test_fault_ack_uncounted_still_counts_bit_errors(self) -> None:
        node = MD.Confinement(fault="ack_error_uncounted")
        node.on_tx_error("bit")
        assert node.tec == 8

    def test_fault_tec_step_1(self) -> None:
        node = MD.Confinement(fault="tec_step_1")
        node.on_tx_error()
        assert node.tec == 1

    def test_fault_tec_no_decay(self) -> None:
        node = MD.Confinement(fault="tec_no_decay", tec=160)
        for _ in range(40):
            node.on_tx_ok()
        assert node.tec == 160

    def test_fault_passive_entry_at_127(self) -> None:
        node = MD.Confinement(fault="passive_entry_at_127", tec=127)
        assert node.mode() == MD.MODE_PASSIVE
        assert MD.Confinement(tec=127).mode() == MD.MODE_ACTIVE

    def test_fault_passive_exit_ignores_rec(self) -> None:
        node = MD.Confinement(fault="passive_exit_ignores_rec", rec=150)
        assert node.mode() == MD.MODE_ACTIVE

    def test_fault_rec_step_8(self) -> None:
        node = MD.Confinement(fault="rec_step_8")
        node.on_rx_error()
        assert node.rec == 8

    def test_fault_rec_step_2_hidden(self) -> None:
        node = MD.Confinement(fault="rec_step_2")
        for _ in range(60):
            node.on_rx_error()
        assert node.rec == 120
        assert node.mode() == MD.MODE_ACTIVE

    def test_fault_error_flag_passive_active(self) -> None:
        node = MD.Confinement(fault="error_flag_passive_active", tec=128)
        assert node.mode() == MD.MODE_PASSIVE
        assert node.error_flag() == MD.ERROR_FLAG_ACTIVE

    def test_fault_busoff_at_255(self) -> None:
        node = MD.Confinement(fault="busoff_at_255", tec=247)
        node.on_tx_error()
        assert node.tec == 255
        assert node.bus_off is True

    def test_fault_busoff_no_reset(self) -> None:
        node = MD.Confinement(fault="busoff_no_reset", tec=256)
        node.bus_off = True
        node.recover()
        assert node.bus_off is False
        assert node.tec == 256
        assert node.mode() == MD.MODE_PASSIVE

    def test_fault_recovery_thresholds(self) -> None:
        short = MD.Confinement(fault="busoff_recovery_127").recovery_threshold_bits()
        assert short == 1397
        none_thr = MD.Confinement(fault="busoff_no_recovery").recovery_threshold_bits()
        assert none_thr is None
        assert MD.Confinement().recovery_threshold_bits() == 1408


class TestSimulation:
    def test_single_run_zero_violation(self) -> None:
        res = SIM._run_timeline(SIM.BASE_SEED, "clean_full")
        assert res["violations"] == 0
        assert res["frames"] == 104

    def test_passive_roundtrip_transitions(self) -> None:
        res = SIM._run_timeline(SIM.BASE_SEED, "tx_burst20")
        assert res["violations"] == 0
        tr = res["transitions"]
        assert tr["dut_passive_enter_ms"] is not None
        assert tr["dut_passive_exit_ms"] is not None
        assert tr["dut_passive_enter_ms"] < tr["dut_passive_exit_ms"]

    def test_busoff_recovery_delay_is_2816us(self) -> None:
        res = SIM._run_timeline(SIM.BASE_SEED, "busoff_recovery")
        assert res["violations"] == 0
        assert res["transitions"]["dut_recovery_delay_us"] == MD.BUSOFF_RECOVERY_US

    def test_limit_scenario_not_detected(self) -> None:
        res = SIM._run_timeline(
            SIM.BASE_SEED, SIM.LIMIT_SPEC.stimulus, fault=SIM.LIMIT_SPEC.fault,
            spec=SIM.LIMIT_SPEC,
        )
        assert res["detected"] is False
        assert res["violations"] == 0
        assert res["max_rec"] == 120

    def test_each_scenario_detects_with_expected_primary(self) -> None:
        for spec in SIM.SCENARIOS:
            res = SIM._run_timeline(
                SIM.BASE_SEED, spec.stimulus, fault=spec.fault, spec=spec,
            )
            assert res["detected"] is True, spec.key
            assert res["expected_ms"] is not None, spec.key

    def test_control_run_without_fault_has_no_violation(self) -> None:
        for spec in SIM.SCENARIOS:
            res = SIM._run_timeline(
                SIM.BASE_SEED, spec.stimulus, fault=spec.fault, spec=spec,
                    fault_enabled=False,
            )
            assert res["violations"] == 0, spec.key

    def test_events_are_sorted(self) -> None:
        events = SIM.build_events("busoff_recovery", SIM.BASE_SEED)
        times = [e.t_us for e in events]
        assert times == sorted(times)
