// Unit tests for the C++17 safety monitor.
//
// Each test pins one safety property a robot joint/controller supervisor must hold:
// nominal pass-through, inclusive boundary values, limit violations, contact debounce and
// hysteresis, watchdog timeout, E-stop latching, and the explicit safe reset rule.
#include <gtest/gtest.h>

#include <cmath>
#include <limits>
#include <stdexcept>

#include "safety_monitor.hpp"

namespace safety_monitor {
namespace {

MonitorConfig default_config() {
  MonitorConfig cfg;
  cfg.joints = {{-1.5, 1.5, 2.0, 30.0}, {-2.0, 2.0, 1.5, 20.0}};
  cfg.contact = ContactConfig{60.0, 20.0, 3};   // trip 60 N, clear 20 N, 3 consecutive ticks
  cfg.watchdog = WatchdogConfig{0.5, true};     // 0.5 s timeout
  return cfg;
}

RobotSample clean_sample(double t) {
  RobotSample s;
  s.time_s = t;
  s.position = {0.0, 0.0};
  s.velocity = {0.0, 0.0};
  s.torque = {0.0, 0.0};
  s.contact_force = 0.0;
  return s;
}

class SafetyMonitorTest : public ::testing::Test {
 protected:
  SafetyMonitorTest() : monitor(default_config()) {
    monitor.note_command(0.0);
    monitor.step(clean_sample(0.0));  // bring the monitor into a known operational state
  }

  SafetyMonitor monitor;
};

// ── Nominal and boundaries ──────────────────────────────────────────────────────────────
TEST_F(SafetyMonitorTest, NominalOperationKeepsMonitorOperational) {
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_TRUE(monitor.motion_allowed());
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
  EXPECT_EQ(monitor.live_violations(), Fault::kNone);
  EXPECT_EQ(describe(Fault::kNone), "none");

  EXPECT_EQ(monitor.step(clean_sample(0.01)), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);
}

TEST_F(SafetyMonitorTest, BoundaryValuesExactlyAtLimitsAreAllowed) {
  RobotSample s = clean_sample(0.01);
  s.position = {-1.5, 2.0};   // joint 0 at pos_min, joint 1 at pos_max
  s.velocity = {2.0, -1.5};   // |velocity| exactly vel_max
  s.torque = {30.0, -20.0};   // |torque| exactly torque_max

  EXPECT_EQ(monitor.step(s), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_TRUE(monitor.motion_allowed());
}

// ── Joint limits ────────────────────────────────────────────────────────────────────────
TEST_F(SafetyMonitorTest, JointPositionAboveMaxTripsJointLimit) {
  RobotSample s = clean_sample(0.01);
  s.position = {1.5 + 1e-6, 0.0};

  const Fault mask = monitor.step(s);
  EXPECT_TRUE(has_flag(mask, Fault::kJointLimit));
  EXPECT_EQ(mask, Fault::kJointLimit);
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_FALSE(monitor.motion_allowed());
  EXPECT_EQ(describe(mask), "joint_limit");
}

TEST_F(SafetyMonitorTest, JointPositionBelowMinTripsJointLimit) {
  RobotSample s = clean_sample(0.01);
  s.position = {0.0, -2.0 - 1e-6};

  const Fault mask = monitor.step(s);
  EXPECT_EQ(mask, Fault::kJointLimit);
  EXPECT_TRUE(has_flag(monitor.fault_mask(), Fault::kJointLimit));
}

TEST_F(SafetyMonitorTest, VelocityAboveMaxTripsVelocity) {
  RobotSample s = clean_sample(0.01);
  s.velocity = {2.0 + 1e-6, 0.0};

  const Fault mask = monitor.step(s);
  EXPECT_EQ(mask, Fault::kVelocity);
  EXPECT_EQ(describe(mask), "velocity");
  EXPECT_EQ(monitor.state(), State::kLatched);
}

TEST_F(SafetyMonitorTest, NegativeVelocityBeyondLimitTripsVelocity) {
  RobotSample s = clean_sample(0.01);
  s.velocity = {0.0, -1.5 - 1e-6};

  EXPECT_EQ(monitor.step(s), Fault::kVelocity);
  EXPECT_EQ(monitor.state(), State::kLatched);
}

TEST_F(SafetyMonitorTest, TorqueAboveMaxTripsTorque) {
  RobotSample s = clean_sample(0.01);
  s.torque = {0.0, 20.0 + 1e-6};

  const Fault mask = monitor.step(s);
  EXPECT_EQ(mask, Fault::kTorque);
  EXPECT_EQ(describe(mask), "torque");
  EXPECT_EQ(monitor.state(), State::kLatched);
}

// ── Contact debounce and hysteresis ─────────────────────────────────────────────────────
TEST_F(SafetyMonitorTest, SingleSampleContactSpikeIsIgnoredByDebounce) {
  RobotSample spike = clean_sample(0.01);
  spike.contact_force = 250.0;  // one-frame noise burst

  EXPECT_EQ(monitor.step(spike), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);

  EXPECT_EQ(monitor.step(clean_sample(0.02)), Fault::kNone);
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
}

TEST_F(SafetyMonitorTest, ContactTripRequiresConsecutiveDebounceTicks) {
  RobotSample hit = clean_sample(0.01);
  hit.contact_force = 60.0;  // at the trip threshold, tick 1 of 3
  EXPECT_EQ(monitor.step(hit), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);

  hit.time_s = 0.02;  // tick 2 of 3
  EXPECT_EQ(monitor.step(hit), Fault::kNone);

  hit.time_s = 0.03;  // tick 3 of 3 -> trip
  const Fault mask = monitor.step(hit);
  EXPECT_EQ(mask, Fault::kContact);
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_FALSE(monitor.motion_allowed());
}

TEST_F(SafetyMonitorTest, IntermittentContactSpikesNeverTrip) {
  double t = 0.01;
  for (int i = 0; i < 12; ++i) {
    RobotSample spike = clean_sample(t);
    spike.contact_force = 120.0;  // below debounce_ticks, then back to zero
    EXPECT_EQ(monitor.step(spike), Fault::kNone);
    t += 0.01;
    EXPECT_EQ(monitor.step(clean_sample(t)), Fault::kNone);
    t += 0.01;
  }
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
}

TEST_F(SafetyMonitorTest, ContactHysteresisHoldsFaultUntilBelowClearForce) {
  for (int i = 1; i <= 3; ++i) {
    RobotSample hit = clean_sample(0.01 * i);
    hit.contact_force = 80.0;
    monitor.step(hit);
  }
  ASSERT_EQ(monitor.fault_mask(), Fault::kContact);

  // Still inside the hysteresis band: below trip_force (60 N) but not below clear_force (20 N).
  RobotSample band = clean_sample(0.04);
  band.contact_force = 40.0;
  EXPECT_EQ(monitor.step(band), Fault::kContact);
  EXPECT_TRUE(has_flag(monitor.live_violations(), Fault::kContact));
  EXPECT_FALSE(monitor.reset());  // live contact -> reset refused
  EXPECT_EQ(monitor.state(), State::kLatched);

  // At clear_force exactly the contact is still held (clears strictly below).
  band.time_s = 0.05;
  band.contact_force = 20.0;
  monitor.step(band);
  EXPECT_TRUE(has_flag(monitor.live_violations(), Fault::kContact));
  EXPECT_FALSE(monitor.reset());

  // Below clear_force the live condition ends and reset succeeds.
  band.time_s = 0.06;
  band.contact_force = 19.9;
  monitor.step(band);
  EXPECT_EQ(monitor.live_violations(), Fault::kNone);
  EXPECT_TRUE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
}

TEST_F(SafetyMonitorTest, ContactRetripsAfterResetWhenForceReturns) {
  for (int i = 1; i <= 3; ++i) {
    RobotSample hit = clean_sample(0.01 * i);
    hit.contact_force = 80.0;
    monitor.step(hit);
  }
  ASSERT_TRUE(has_flag(monitor.fault_mask(), Fault::kContact));

  RobotSample clear = clean_sample(0.04);
  clear.contact_force = 0.0;
  monitor.step(clear);
  ASSERT_TRUE(monitor.reset());
  ASSERT_EQ(monitor.state(), State::kOperational);

  // Debounce starts from zero again: one tick is not enough, three consecutive ticks are.
  RobotSample hit = clean_sample(0.05);
  hit.contact_force = 80.0;
  EXPECT_EQ(monitor.step(hit), Fault::kNone);
  hit.time_s = 0.06;
  EXPECT_EQ(monitor.step(hit), Fault::kNone);
  hit.time_s = 0.07;
  EXPECT_EQ(monitor.step(hit), Fault::kContact);
}

// ── Watchdog ────────────────────────────────────────────────────────────────────────────
TEST_F(SafetyMonitorTest, WatchdogTripsWhenNoCommandWasEverReceived) {
  SafetyMonitor fresh(default_config());
  const Fault mask = fresh.step(clean_sample(0.0));
  EXPECT_EQ(mask, Fault::kWatchdog);
  EXPECT_EQ(fresh.state(), State::kLatched);
  EXPECT_FALSE(fresh.motion_allowed());

  fresh.note_command(0.0);
  EXPECT_EQ(fresh.step(clean_sample(0.01)), Fault::kWatchdog);  // still latched
  EXPECT_EQ(fresh.live_violations(), Fault::kNone);
  EXPECT_TRUE(fresh.reset());
  EXPECT_EQ(fresh.state(), State::kOperational);
}

TEST_F(SafetyMonitorTest, WatchdogAllowsCommandExactlyAtTimeoutBoundary) {
  RobotSample s = clean_sample(0.5);  // age == timeout_s (0.5) -> still fresh
  EXPECT_EQ(monitor.step(s), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);
}

TEST_F(SafetyMonitorTest, WatchdogTripsWhenCommandExceedsTimeout) {
  RobotSample s = clean_sample(0.500001);
  const Fault mask = monitor.step(s);
  EXPECT_EQ(mask, Fault::kWatchdog);
  EXPECT_EQ(describe(mask), "watchdog");
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_FALSE(monitor.motion_allowed());
}

TEST_F(SafetyMonitorTest, FreshCommandKeepsLatchUntilExplicitReset) {
  ASSERT_EQ(monitor.step(clean_sample(0.6)), Fault::kWatchdog);

  monitor.note_command(0.6);  // link is back
  const Fault mask = monitor.step(clean_sample(0.61));
  EXPECT_EQ(mask, Fault::kWatchdog);                 // latch persists
  EXPECT_EQ(monitor.live_violations(), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_FALSE(monitor.motion_allowed());

  EXPECT_TRUE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
}

TEST(SafetyMonitorConfigTest, DisabledWatchdogNeverTrips) {
  MonitorConfig cfg = default_config();
  cfg.watchdog = WatchdogConfig{0.0, false};
  SafetyMonitor monitor(cfg);

  EXPECT_EQ(monitor.step(clean_sample(10.0)), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);
}

// ── E-stop latch and reset ──────────────────────────────────────────────────────────────
TEST_F(SafetyMonitorTest, EstopLatchesImmediatelyAndBlocksMotion) {
  monitor.assert_estop();
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_FALSE(monitor.motion_allowed());
  EXPECT_TRUE(has_flag(monitor.fault_mask(), Fault::kEstop));
  EXPECT_TRUE(has_flag(monitor.live_violations(), Fault::kEstop));

  // A clean sensor sample does not release the E-stop.
  EXPECT_TRUE(has_flag(monitor.step(clean_sample(0.01)), Fault::kEstop));
  EXPECT_EQ(monitor.state(), State::kLatched);
}

TEST_F(SafetyMonitorTest, ResetIsRejectedWhileEstopLineIsStillAsserted) {
  monitor.assert_estop();
  monitor.step(clean_sample(0.01));

  EXPECT_FALSE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_TRUE(has_flag(monitor.fault_mask(), Fault::kEstop));
}

TEST_F(SafetyMonitorTest, ReleaseEstopThenResetReturnsToOperational) {
  monitor.assert_estop();
  monitor.release_estop();

  EXPECT_EQ(monitor.state(), State::kLatched);  // release alone does not clear the latch
  EXPECT_FALSE(monitor.motion_allowed());
  EXPECT_TRUE(has_flag(monitor.fault_mask(), Fault::kEstop));

  EXPECT_TRUE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_TRUE(monitor.motion_allowed());
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
}

TEST_F(SafetyMonitorTest, ResetIsRejectedWhileViolationIsStillLive) {
  RobotSample over = clean_sample(0.01);
  over.position = {1.6, 0.0};
  ASSERT_EQ(monitor.step(over), Fault::kJointLimit);

  over.time_s = 0.02;
  ASSERT_EQ(monitor.step(over), Fault::kJointLimit);

  EXPECT_FALSE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_TRUE(has_flag(monitor.fault_mask(), Fault::kJointLimit));
}

TEST_F(SafetyMonitorTest, ResetSucceedsAfterConditionClears) {
  RobotSample over = clean_sample(0.01);
  over.position = {1.6, 0.0};
  ASSERT_EQ(monitor.step(over), Fault::kJointLimit);

  // Condition cleared: latched faults still block motion until reset().
  EXPECT_EQ(monitor.step(clean_sample(0.02)), Fault::kJointLimit);
  EXPECT_EQ(monitor.live_violations(), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_FALSE(monitor.motion_allowed());

  EXPECT_TRUE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
  EXPECT_TRUE(monitor.motion_allowed());
}

TEST_F(SafetyMonitorTest, ResetWithoutFaultIsSafeNoOp) {
  ASSERT_EQ(monitor.state(), State::kOperational);
  EXPECT_TRUE(monitor.reset());
  EXPECT_EQ(monitor.state(), State::kOperational);
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
}

TEST_F(SafetyMonitorTest, MultipleFaultsAccumulateAndClearTogetherOnReset) {
  RobotSample bad = clean_sample(0.01);
  bad.position = {1.6, 0.0};   // joint limit on joint 0
  bad.torque = {0.0, 25.0};    // torque on joint 1
  const Fault first = monitor.step(bad);
  EXPECT_TRUE(has_flag(first, Fault::kJointLimit));
  EXPECT_TRUE(has_flag(first, Fault::kTorque));
  EXPECT_EQ(first, Fault::kJointLimit | Fault::kTorque);
  EXPECT_EQ(describe(first), "joint_limit|torque");

  // Watchdog joins the same mask once the command goes stale.
  const Fault all = monitor.step(clean_sample(0.6));
  EXPECT_EQ(all, Fault::kJointLimit | Fault::kTorque | Fault::kWatchdog);

  monitor.note_command(0.6);
  EXPECT_EQ(monitor.step(clean_sample(0.61)), all);     // still latched
  EXPECT_EQ(monitor.live_violations(), Fault::kNone);
  EXPECT_TRUE(monitor.reset());
  EXPECT_EQ(monitor.fault_mask(), Fault::kNone);
  EXPECT_EQ(monitor.state(), State::kOperational);
}

TEST_F(SafetyMonitorTest, LiveViolationsDifferFromLatchedMask) {
  RobotSample bad = clean_sample(0.01);
  bad.torque = {31.0, 0.0};
  monitor.step(bad);
  EXPECT_EQ(monitor.live_violations(), Fault::kTorque);
  EXPECT_EQ(monitor.fault_mask(), Fault::kTorque);

  monitor.step(clean_sample(0.02));
  EXPECT_EQ(monitor.live_violations(), Fault::kNone);
  EXPECT_EQ(monitor.fault_mask(), Fault::kTorque);   // latched stays
  EXPECT_EQ(monitor.state(), State::kLatched);
}

// ── Invalid input ───────────────────────────────────────────────────────────────────────
TEST_F(SafetyMonitorTest, NonFiniteReadingTripsInvalidFault) {
  RobotSample nan_pos = clean_sample(0.01);
  nan_pos.position[0] = std::numeric_limits<double>::quiet_NaN();
  EXPECT_EQ(monitor.step(nan_pos), Fault::kInvalid);
  EXPECT_EQ(monitor.state(), State::kLatched);
  EXPECT_EQ(describe(Fault::kInvalid), "invalid");

  SafetyMonitor other(default_config());
  other.note_command(0.0);
  RobotSample inf_force = clean_sample(0.0);
  inf_force.contact_force = std::numeric_limits<double>::infinity();
  EXPECT_EQ(other.step(inf_force), Fault::kInvalid);
}

TEST_F(SafetyMonitorTest, SampleSizeMismatchTripsInvalidFault) {
  RobotSample short_vec = clean_sample(0.01);
  short_vec.position = {0.0};  // two joints are configured

  EXPECT_EQ(monitor.step(short_vec), Fault::kInvalid);
  EXPECT_EQ(monitor.state(), State::kLatched);
}

TEST_F(SafetyMonitorTest, NonMonotonicTimeTripsInvalidFault) {
  ASSERT_EQ(monitor.step(clean_sample(0.10)), Fault::kNone);
  EXPECT_EQ(monitor.step(clean_sample(0.05)), Fault::kInvalid);
  EXPECT_EQ(monitor.state(), State::kLatched);
}

// ── Configuration and formatting ────────────────────────────────────────────────────────
TEST(SafetyMonitorConfigTest, InvalidConfigurationIsRejected) {
  EXPECT_THROW(SafetyMonitor(MonitorConfig{}), std::invalid_argument);  // no joints

  {
    MonitorConfig cfg = default_config();
    cfg.joints[0].pos_min = 1.0;
    cfg.joints[0].pos_max = -1.0;
    EXPECT_THROW((void)SafetyMonitor(cfg), std::invalid_argument);
  }
  {
    MonitorConfig cfg = default_config();
    cfg.joints[0].vel_max = 0.0;
    EXPECT_THROW((void)SafetyMonitor(cfg), std::invalid_argument);
  }
  {
    MonitorConfig cfg = default_config();
    cfg.joints[1].torque_max = -1.0;
    EXPECT_THROW((void)SafetyMonitor(cfg), std::invalid_argument);
  }
  {
    MonitorConfig cfg = default_config();
    cfg.contact.clear_force = 70.0;  // above trip_force
    EXPECT_THROW((void)SafetyMonitor(cfg), std::invalid_argument);
  }
  {
    MonitorConfig cfg = default_config();
    cfg.contact.debounce_ticks = 0;
    EXPECT_THROW((void)SafetyMonitor(cfg), std::invalid_argument);
  }
  {
    MonitorConfig cfg = default_config();
    cfg.watchdog.timeout_s = 0.0;  // enabled watchdog needs a positive timeout
    EXPECT_THROW((void)SafetyMonitor(cfg), std::invalid_argument);
  }
  {
    MonitorConfig cfg = default_config();
    cfg.watchdog = WatchdogConfig{0.0, false};  // disabled -> no constraint
    EXPECT_NO_THROW((void)SafetyMonitor(cfg));
  }
}

TEST(SafetyMonitorConfigTest, DescribeNamesEveryFlag) {
  EXPECT_EQ(describe(Fault::kJointLimit), "joint_limit");
  EXPECT_EQ(describe(Fault::kVelocity), "velocity");
  EXPECT_EQ(describe(Fault::kTorque), "torque");
  EXPECT_EQ(describe(Fault::kWatchdog), "watchdog");
  EXPECT_EQ(describe(Fault::kContact), "contact");
  EXPECT_EQ(describe(Fault::kEstop), "estop");
  EXPECT_EQ(describe(Fault::kInvalid), "invalid");
  EXPECT_EQ(describe(Fault::kContact | Fault::kEstop), "contact|estop");
}

}  // namespace
}  // namespace safety_monitor
