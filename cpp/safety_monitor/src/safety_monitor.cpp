#include "safety_monitor.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace safety_monitor {
namespace {

bool is_finite(double x) noexcept { return std::isfinite(x); }

void require(bool ok, const char* what) {
  if (!ok) {
    throw std::invalid_argument(std::string("safety_monitor config: ") + what);
  }
}

void validate(const MonitorConfig& cfg) {
  require(!cfg.joints.empty(), "at least one joint limit is required");
  for (std::size_t i = 0; i < cfg.joints.size(); ++i) {
    const JointLimits& j = cfg.joints[i];
    require(is_finite(j.pos_min) && is_finite(j.pos_max) && j.pos_min < j.pos_max,
            "joint pos_min must be finite and below pos_max");
    require(is_finite(j.vel_max) && j.vel_max > 0.0, "joint vel_max must be positive");
    require(is_finite(j.torque_max) && j.torque_max > 0.0, "joint torque_max must be positive");
  }
  require(is_finite(cfg.contact.trip_force) && cfg.contact.trip_force > 0.0,
          "contact trip_force must be positive");
  require(is_finite(cfg.contact.clear_force) && cfg.contact.clear_force >= 0.0,
          "contact clear_force must be non-negative");
  require(cfg.contact.clear_force <= cfg.contact.trip_force,
          "contact clear_force must not exceed trip_force");
  require(cfg.contact.debounce_ticks >= 1, "contact debounce_ticks must be at least 1");
  if (cfg.watchdog.enabled) {
    require(is_finite(cfg.watchdog.timeout_s) && cfg.watchdog.timeout_s > 0.0,
            "watchdog timeout_s must be positive when enabled");
  }
}

bool all_finite(const std::vector<double>& v) noexcept {
  // 정적 분석 QA #2: raw loop 대신 std::all_of (cppcheck useStlAlgorithm 1건 정리).
  return std::all_of(v.begin(), v.end(),
                     [](double x) noexcept { return is_finite(x); });
}

}  // namespace

std::string describe(Fault mask) {
  if (mask == Fault::kNone) {
    return "none";
  }
  struct Entry {
    Fault flag;
    const char* name;
  };
  static const Entry kEntries[] = {
      {Fault::kJointLimit, "joint_limit"}, {Fault::kVelocity, "velocity"},
      {Fault::kTorque, "torque"},          {Fault::kWatchdog, "watchdog"},
      {Fault::kContact, "contact"},        {Fault::kEstop, "estop"},
      {Fault::kInvalid, "invalid"},
  };
  std::string out;
  for (const Entry& e : kEntries) {
    if (has_flag(mask, e.flag)) {
      if (!out.empty()) {
        out += '|';
      }
      out += e.name;
    }
  }
  return out;
}

SafetyMonitor::SafetyMonitor(MonitorConfig config) : config_(std::move(config)) {
  validate(config_);
}

void SafetyMonitor::note_command(double time_s) noexcept {
  if (!is_finite(time_s)) {
    return;
  }
  has_command_ = true;
  last_cmd_time_s_ = time_s;
}

void SafetyMonitor::assert_estop() noexcept {
  estop_asserted_ = true;
  live_ |= Fault::kEstop;
  latched_ |= Fault::kEstop;
  state_ = State::kLatched;
}

void SafetyMonitor::release_estop() noexcept {
  estop_asserted_ = false;
  live_ = live_ & ~Fault::kEstop;
}

Fault SafetyMonitor::step(const RobotSample& sample) {
  live_ = Fault::kNone;

  const std::size_t n = config_.joints.size();
  const bool sizes_ok = sample.position.size() == n && sample.velocity.size() == n &&
                        sample.torque.size() == n;
  const bool values_finite = is_finite(sample.time_s) && is_finite(sample.contact_force) &&
                             all_finite(sample.position) && all_finite(sample.velocity) &&
                             all_finite(sample.torque);
  const bool time_monotonic = !has_sample_ || !is_finite(sample.time_s) ||
                              sample.time_s >= last_time_s_;

  if (!sizes_ok || !values_finite || !time_monotonic) {
    live_ |= Fault::kInvalid;
  }

  if (sizes_ok && values_finite) {
    for (std::size_t i = 0; i < n; ++i) {
      const JointLimits& lim = config_.joints[i];
      const double p = sample.position[i];
      const double v = sample.velocity[i];
      const double t = sample.torque[i];
      if (p < lim.pos_min || p > lim.pos_max) {
        live_ |= Fault::kJointLimit;
      }
      if (std::fabs(v) > lim.vel_max) {
        live_ |= Fault::kVelocity;
      }
      if (std::fabs(t) > lim.torque_max) {
        live_ |= Fault::kTorque;
      }
    }
  }

  // Watchdog: the latest command must exist and be no older than timeout_s.
  if (config_.watchdog.enabled) {
    const bool fresh = has_command_ && is_finite(sample.time_s) &&
                       (sample.time_s - last_cmd_time_s_) <= config_.watchdog.timeout_s;
    if (!fresh) {
      live_ |= Fault::kWatchdog;
    }
  }

  // Contact: debounce the trip, then hold it until the force falls below clear_force.
  if (is_finite(sample.contact_force)) {
    const ContactConfig& c = config_.contact;
    if (sample.contact_force >= c.trip_force) {
      if (contact_streak_ < c.debounce_ticks) {
        ++contact_streak_;
      }
      if (contact_streak_ >= c.debounce_ticks) {
        contact_active_ = true;
      }
    } else {
      contact_streak_ = 0;
      if (contact_active_ && sample.contact_force < c.clear_force) {
        contact_active_ = false;
      }
    }
  } else {
    contact_streak_ = 0;
  }
  if (contact_active_) {
    live_ |= Fault::kContact;
  }

  if (estop_asserted_) {
    live_ |= Fault::kEstop;
  }

  latched_ |= live_;
  if (latched_ != Fault::kNone) {
    state_ = State::kLatched;
  }

  if (is_finite(sample.time_s) && time_monotonic) {
    last_time_s_ = sample.time_s;
    has_sample_ = true;
  }
  return latched_;
}

bool SafetyMonitor::reset() noexcept {
  if (estop_asserted_ || live_ != Fault::kNone) {
    return false;
  }
  latched_ = Fault::kNone;
  state_ = State::kOperational;
  contact_active_ = false;
  contact_streak_ = 0;
  return true;
}

}  // namespace safety_monitor
