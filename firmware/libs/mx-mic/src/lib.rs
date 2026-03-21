// mx-mic — Microphone sampling library
//
// Reusable across all RP2040 devices with an ADC mic.
//
// Hardware assumed:
//   GY-MAX4466 electret amplifier
//   OUT → any ADC-capable GPIO (GP26 = ADC0 on most boards)
//   VCC → 3.3V,  GND → GND
//
// Two sample formats:
//   16-bit (read_sample)  → 0–4095 range, 2048 = silence
//   8-bit  (to_8bit)      → 0–255 range,  128 = silence  ← used for WiFi streaming

#![no_std]

use embassy_rp::adc::{Adc, Async, Channel as AdcChannel};
use embassy_time::{Duration, Ticker};

// ── Constants ────────────────────────────────────────────
pub const SAMPLE_RATE_HZ:     u32 = 8_000;
pub const SAMPLE_INTERVAL_US: u64 = 1_000_000 / SAMPLE_RATE_HZ as u64; // 125µs
pub const SILENCE_12BIT:      u16 = 2048;
pub const SILENCE_8BIT:        u8 = 128;

// ── Wake-word detection ──────────────────────────────────
//
// Returns true if the command string looks like an invocation.
// Matches on key substrings — typos in the rest are fine:
//   "maquina de la chamba, yo te invoco"  ✓
//   "invoco"                               ✓

pub fn is_invoke(cmd: &str) -> bool {
    contains_ci(cmd, b"invoco")
        || (contains_ci(cmd, b"maquina") && contains_ci(cmd, b"chamba"))
}

// Case-insensitive substring search (no_std, no regex)
fn contains_ci(haystack: &str, needle: &[u8]) -> bool {
    let h = haystack.as_bytes();
    if needle.len() > h.len() { return false; }
    'outer: for i in 0..=(h.len() - needle.len()) {
        for j in 0..needle.len() {
            if h[i + j].to_ascii_lowercase() != needle[j] {
                continue 'outer;
            }
        }
        return true;
    }
    false
}

// ── Sampling ─────────────────────────────────────────────

/// Read one raw 12-bit ADC sample (0–4095, 2048 = silence).
pub async fn read_sample(adc: &mut Adc<'_, Async>, pin: &mut AdcChannel<'_>) -> u16 {
    adc.read(pin).await.unwrap_or(SILENCE_12BIT)
}

/// Convert a 12-bit ADC sample to 8-bit unsigned (0–255, 128 = silence).
/// Used for WiFi streaming — halves bandwidth vs 16-bit, still voice-quality.
pub fn to_8bit(sample_12bit: u16) -> u8 {
    (sample_12bit >> 4) as u8
}

/// Convert 8-bit sample back to 16-bit signed for host-side processing.
/// host: `(sample as i16 - 128) << 8`  or use this fn.
pub fn to_16bit_signed(sample_8bit: u8) -> i16 {
    ((sample_8bit as i16) - 128) << 8
}

// ── Streaming ────────────────────────────────────────────

/// Stream 8-bit samples at 8kHz, filling 64-byte batches.
/// Calls `on_batch(&[u8; 64])` with each full batch (~8ms of audio).
/// Calls `should_stop()` before each batch — return true to halt.
///
/// Use this for WiFi streaming (max-node-pico).
pub async fn stream_8bit<F, S>(
    adc:         &mut Adc<'_, Async>,
    pin:         &mut AdcChannel<'_>,
    mut on_batch: F,
    mut should_stop: S,
)
where
    F: FnMut(&[u8; 64]),
    S: FnMut() -> bool,
{
    let mut ticker = Ticker::every(Duration::from_micros(SAMPLE_INTERVAL_US));
    let mut batch  = [SILENCE_8BIT; 64];
    let mut pos    = 0usize;

    loop {
        ticker.next().await;

        if pos == 0 && should_stop() {
            break;
        }

        let raw   = read_sample(adc, pin).await;
        batch[pos] = to_8bit(raw);
        pos += 1;

        if pos >= 64 {
            on_batch(&batch);
            pos = 0;
        }
    }
}

/// Stream 16-bit samples at 8kHz, filling 64-byte batches (32 uint16-LE samples).
/// Calls `on_batch(&[u8; 64])` with each full batch.
/// Calls `should_stop()` before each batch — return true to halt.
///
/// Use this for USB serial streaming (drone-pico).
pub async fn stream_16bit<F, S>(
    adc:         &mut Adc<'_, Async>,
    pin:         &mut AdcChannel<'_>,
    mut on_batch: F,
    mut should_stop: S,
)
where
    F: FnMut(&[u8; 64]),
    S: FnMut() -> bool,
{
    let mut ticker = Ticker::every(Duration::from_micros(SAMPLE_INTERVAL_US));
    let mut batch  = [0u8; 64];
    let mut pos    = 0usize;

    loop {
        ticker.next().await;

        if pos == 0 && should_stop() {
            break;
        }

        let raw    = read_sample(adc, pin).await;
        batch[pos]     = (raw & 0xFF) as u8;  // little-endian uint16
        batch[pos + 1] = (raw >> 8)   as u8;
        pos += 2;

        if pos >= 64 {
            on_batch(&batch);
            pos = 0;
        }
    }
}
