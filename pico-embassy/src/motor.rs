// motor.rs — Brushless motor control via ESC
//
// This module abstracts PWM hardware into a simple interface:
//   motor.arm();               // start sending min throttle signal
//   motor.set_throttle(50.0);  // half speed
//   motor.stop();              // emergency stop
//
// Internally it converts a percentage to a PWM pulse width
// that the ESC understands (1000μs to 2000μs at 50Hz).

use embassy_rp::pwm::{Config as PwmConfig, Pwm};

// ── Constants ──────────────────────────────────────────
//
// Clock math:
//   125 MHz ÷ 125 divider = 1 MHz = 1μs per tick
//   TOP = 20,000 ticks = 20ms period = 50Hz

pub const CLOCK_DIVIDER: u16 = 125;
pub const PWM_TOP: u16 = 20_000;
pub const MIN_PULSE_US: u16 = 1000;  // motor off
pub const MAX_PULSE_US: u16 = 2000;  // full throttle

// ── Motor struct ───────────────────────────────────────
//
// Wraps a pre-configured PWM driver. The caller creates the Pwm
// with the right slice/pin, and Motor handles throttle logic.
//
// `'d` = lifetime — this Motor borrows PWM hardware and the
// compiler ensures it can't outlive that hardware.

pub struct Motor<'d> {
    pwm: Pwm<'d>,
    config: PwmConfig,
    armed: bool,
}

impl<'d> Motor<'d> {
    /// Create a motor controller from an already-configured PWM driver.
    ///
    /// The PWM should have been created with the right slice and pin
    /// by the caller (main.rs). Motor just handles the throttle logic.
    pub fn new(pwm: Pwm<'d>, config: PwmConfig) -> Self {
        defmt::info!("Motor initialized (not armed)");
        Self {
            pwm,
            config,
            armed: false,
        }
    }

    /// Arm the ESC — sends minimum throttle signal (1000μs).
    ///
    /// The ESC needs to see this for ~2 seconds before it responds
    /// to throttle commands. You'll hear confirmation beeps.
    pub fn arm(&mut self) {
        self.config.compare_a = MIN_PULSE_US;
        self.pwm.set_config(&self.config);
        self.armed = true;
        defmt::info!("Motor armed (sending 1000us)");
    }

    /// Set throttle: 0.0% (off) to 100.0% (max).
    /// Returns the pulse width in microseconds.
    pub fn set_throttle(&mut self, percent: f32) -> u16 {
        if !self.armed {
            defmt::warn!("Not armed!");
            return 0;
        }

        // Clamp to 0-100
        let clamped = if percent < 0.0 { 0.0 }
            else if percent > 100.0 { 100.0 }
            else { percent };

        // 0% → 1000μs, 50% → 1500μs, 100% → 2000μs
        let range = (MAX_PULSE_US - MIN_PULSE_US) as f32;
        let pulse_us = MIN_PULSE_US + (range * clamped / 100.0) as u16;

        self.config.compare_a = pulse_us;
        self.pwm.set_config(&self.config);

        pulse_us
    }

    /// Emergency stop — drops to minimum throttle and disarms.
    pub fn stop(&mut self) {
        self.config.compare_a = MIN_PULSE_US;
        self.pwm.set_config(&self.config);
        self.armed = false;
        defmt::warn!("MOTOR STOPPED");
    }

    pub fn is_armed(&self) -> bool {
        self.armed
    }
}

/// Build the standard ESC PWM config: 50Hz, 1μs resolution.
/// Use this when creating the Pwm driver in main.rs.
pub fn esc_config() -> PwmConfig {
    use fixed::traits::ToFixed;

    let mut config = PwmConfig::default();
    config.top = PWM_TOP;
    config.divider = CLOCK_DIVIDER.to_fixed();
    config.compare_a = MIN_PULSE_US;
    config
}
