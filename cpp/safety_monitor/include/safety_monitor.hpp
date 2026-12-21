// C++17 robot safety monitor — watchdog, joint limits, contact debounce/hysteresis, E-stop latch.
//
// The monitor is a pure state machine over caller-supplied simulation/controller time
// (no wall clock, no threads), so the same inputs always produce the same verdict.
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace safety_monitor {

// Latched reason flags. A bit stays set until reset() succeeds.
enum class Fault : std::uint32_t {
  kNone = 0,
  kJointLimit = 1u << 0,  // position outside [pos_min, pos_max]
  kVelocity = 1u << 1,    // |velocity| > vel_max
  kTorque = 1u << 2,      // |torque| > torque_max
  kWatchdog = 1u << 3,    // no fresh command within the watchdog timeout
  kContact = 1u << 4,     // contact force held above the trip threshold
  kEstop = 1u << 5,       // emergency stop asserted by the operator
  kInvalid = 1u << 6,     // NaN/inf, vector size mismatch, or time going backwards
};

inline Fault operator|(Fault a, Fault b) noexcept {
  return static_cast<Fault>(static_cast<std::uint32_t>(a) | static_cast<std::uint32_t>(b));
}

inline Fault operator&(Fault a, Fault b) noexcept {
  return static_cast<Fault>(static_cast<std::uint32_t>(a) & static_cast<std::uint32_t>(b));
}

inline Fault operator~(Fault a) noexcept {
  return static_cast<Fault>(~static_cast<std::uint32_t>(a));
}

inline Fault& operator|=(Fault& a, Fault b) noexcept {
  a = a | b;
  return a;
}

inline bool has_flag(Fault mask, Fault flag) noexcept {
  return (mask & flag) != Fault::kNone;
}

// Human-readable flag names, e.g. "joint_limit|torque" or "none".
std::string describe(Fault mask);

// Per-joint hard limits. Boundaries are inclusive: a value exactly at a limit is allowed.
struct JointLimits {
  double pos_min = 0.0;    // rad
  double pos_max = 0.0;    // rad
  double vel_max = 0.0;    // rad/s
  double torque_max = 0.0; // N*m
};

struct ContactConfig {
  double trip_force = 60.0;   // N — at or above this a contact candidate starts
  double clear_force = 20.0;  // N — a latched contact clears only below this (hysteresis)
  int debounce_ticks = 3;     // consecutive ticks at/above trip_force required to trip
};

struct WatchdogConfig {
  double timeout_s = 0.5;  // maximum age of the latest command
  bool enabled = true;
};

struct MonitorConfig {
  std::vector<JointLimits> joints;
  ContactConfig contact{};
  WatchdogConfig watchdog{};
};

// One control-loop sensor sample.
struct RobotSample {
  double time_s = 0.0;          // monotonic controller/simulation time
  std::vector<double> position; // rad, one entry per joint
  std::vector<double> velocity; // rad/s, one entry per joint
  std::vector<double> torque;   // N*m, one entry per joint
  double contact_force = 0.0;   // N
};

enum class State {
  kOperational,  // motion allowed
  kLatched,      // a fault is latched and blocks motion until a safe reset()
};

class SafetyMonitor {
 public:
  // Throws std::invalid_argument when the configuration is not usable
  // (empty joints, inverted limits, non-positive limits, clear_force > trip_force, ...).
  explicit SafetyMonitor(MonitorConfig config);

  // Record a fresh command heartbeat at time_s (the controller issued a command).
  void note_command(double time_s) noexcept;

  // Emergency stop line. assert_estop() latches kEstop immediately; release_estop()
  // only releases the line — the latch stays until reset().
  void assert_estop() noexcept;
  void release_estop() noexcept;

  // Evaluate one sensor sample. Every live violation is latched and blocks motion.
  // Returns the latched fault mask.
  Fault step(const RobotSample& sample);

  // Clear the latches only when every live condition is clear.
  // Returns true when the monitor is operational afterwards, false when a condition
  // (E-stop still asserted, violation still live) refused the reset.
  bool reset() noexcept;

  State state() const noexcept { return state_; }
  bool motion_allowed() const noexcept { return state_ == State::kOperational; }

  Fault fault_mask() const noexcept { return latched_; }       // latched faults
  Fault live_violations() const noexcept { return live_; }     // conditions true at the last evaluation

  const MonitorConfig& config() const noexcept { return config_; }
  double last_time_s() const noexcept { return last_time_s_; }
  bool has_sample() const noexcept { return has_sample_; }
  bool has_command() const noexcept { return has_command_; }

 private:
  MonitorConfig config_;
  State state_ = State::kOperational;
  Fault latched_ = Fault::kNone;
  Fault live_ = Fault::kNone;

  bool has_command_ = false;
  double last_cmd_time_s_ = 0.0;

  bool has_sample_ = false;
  double last_time_s_ = 0.0;

  bool estop_asserted_ = false;

  bool contact_active_ = false;
  int contact_streak_ = 0;
};

}  // namespace safety_monitor
