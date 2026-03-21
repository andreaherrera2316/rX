// mx-motor — Brushless motor control via ESC
//
// Converts throttle percentage to ESC PWM pulse width.
// Works on any RP2040 PWM slice/pin combination.
//
// Usage:
//   let cfg = esc_config();
//   let pwm = Pwm::new_output_a(p.PWM_SLICE2, p.PIN_4, cfg.clone());
//   let mut motor = Motor::new(pwm, cfg);
//   motor.arm();
//   motor.set_throttle(50.0);  // half speed
//   motor.stop();

#![no_std]

use embassy_rp::pwm::{Config as PwmConfig, Pwm};

// ── PWM math ─────────────────────────────────────────────
//
// 125 MHz ÷ 125 divider = 1 MHz → 1 tick = 1µs
// TOP = 20,000 ticks = 20ms = 50 Hz
// 0%  → 1000µs (ESC minimum, motor off)
// 100% → 2000µs (ESC maximum, full throttle)

pub const CLOCK_DIVIDER: u16 = 125;
pub const PWM_TOP:       u16 = 20_000;
pub const MIN_PULSE_US:  u16 = 1_000;
pub const MAX_PULSE_US:  u16 = 2_000;

// ── Motor ─────────────────────────────────────────────────

pub struct Motor<'d> {
    pwm:    Pwm<'d>,
    config: PwmConfig,
    armed:  bool,
}

impl<'d> Motor<'d> {
    pub fn new(pwm: Pwm<'d>, config: PwmConfig) -> Self {
        defmt::info!("Motor initialized (disarmed)");
        Self { pwm, config, armed: false }
    }

    /// Send minimum throttle signal — ESC will beep to confirm arm.
    pub fn arm(&mut self) {
        self.config.compare_a = MIN_PULSE_US;
        self.pwm.set_config(&self.config);
        self.armed = true;
        defmt::info!("Motor armed (1000µs)");
    }

    /// Set throttle 0–100%. Returns actual pulse width in µs.
    pub fn set_throttle(&mut self, percent: f32) -> u16 {
        if !self.armed {
            defmt::warn!("Not armed!");
            return 0;
        }
        let clamped  = percent.clamp(0.0, 100.0);
        let range    = (MAX_PULSE_US - MIN_PULSE_US) as f32;
        let pulse_us = MIN_PULSE_US + (range * clamped / 100.0) as u16;
        self.config.compare_a = pulse_us;
        self.pwm.set_config(&self.config);
        pulse_us
    }

    /// Emergency stop — drop to minimum throttle and disarm.
    pub fn stop(&mut self) {
        self.config.compare_a = MIN_PULSE_US;
        self.pwm.set_config(&self.config);
        self.armed = false;
        defmt::warn!("MOTOR STOPPED");
    }

    pub fn is_armed(&self) -> bool { self.armed }
}

/// Build the standard ESC PWM config (50Hz, 1µs resolution).
/// Call this once, then pass the config to Pwm::new_output_a and Motor::new.
pub fn esc_config() -> PwmConfig {
    use fixed::traits::ToFixed;
    let mut config = PwmConfig::default();
    config.top       = PWM_TOP;
    config.divider   = CLOCK_DIVIDER.to_fixed();
    config.compare_a = MIN_PULSE_US;
    config
}
