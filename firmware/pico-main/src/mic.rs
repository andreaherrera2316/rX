// mic.rs — Microphone streaming via ADC
//
// Hardware: GY-MAX4466 electret mic amplifier
//   VCC  → 3V3 (Pin 36)
//   GND  → GND (Pin 38)
//   OUT  → GP26 / ADC0 (Pin 31)
//
// How it works:
//   The MAX4466 amplifies the mic signal to 0–3.3V, centered at 1.65V (silence).
//   The RP2040's ADC reads it as a 12-bit integer: 0=0V, 2048=silence, 4095=3.3V.
//   We sample at 8kHz and stream raw uint16-LE samples over USB serial in 64-byte
//   batches. The host script (mic_monitor.py) displays, records, and transcribes.
//
// Protocol (see docs/protocol.md for full spec):
//   Pico → host: "MIC_READY\n"        (ASCII, signals stream start)
//   Pico → host: [u8; 64] batches     (binary, 32× uint16-LE samples each)
//   Host → Pico: any byte             (signals stop)
//   Pico → host: "MIC_DONE\n"         (ASCII, signals stream end)

use embassy_rp::adc::{Adc, Async, Channel};
use embassy_rp::usb::Driver;
use embassy_time::{Duration, Ticker, with_timeout};
use embassy_usb::class::cdc_acm::CdcAcmClass;
use embassy_rp::peripherals::USB;

// ── Invocation phrase matcher ──────────────────────────
//
// Returns true if the input string is the invocation.
// Matches on KEY WORDS so typos in the rest are fine:
//   ✓ "maquina de la chamba, yo te invoco"
//   ✓ "invoco"
//   ✓ "yo te invoco amigo"
//   ✓ "la maquina y la chamba"
pub fn is_mic_invoke(cmd: &str) -> bool {
    contains_ci(cmd, b"invoco")
        || (contains_ci(cmd, b"maquina") && contains_ci(cmd, b"chamba"))
}

// Case-insensitive substring search (no_std — no regex, no stdlib)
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

// ── Mic stream ─────────────────────────────────────────
//
// Samples ADC0 at 8kHz, sends 64-byte batches over USB until stopped.
// Call this after sending "MIC_READY\n" to the host.
pub async fn stream(
    adc: &mut Adc<'_, Async>,
    mic: &mut Channel<'_>,
    serial: &mut CdcAcmClass<'static, Driver<'static, USB>>,
) {
    defmt::info!("Mic stream started at 8kHz");

    // 8kHz = one sample every 125 microseconds
    let mut ticker = Ticker::every(Duration::from_micros(125));

    // 64-byte batch = 32 samples.
    // Matches USB full-speed max packet size — no fragmentation overhead.
    let mut batch = [0u8; 64];
    let mut pos: usize = 0;
    let mut count: u32 = 0;

    'stream: loop {
        ticker.next().await;

        // Read ADC — returns 12-bit value (0–4095)
        let sample = adc.read(mic).await.unwrap_or(2048);

        // Store as little-endian uint16 (low byte, then high byte)
        batch[pos]     = (sample & 0xFF) as u8;
        batch[pos + 1] = (sample >> 8)   as u8;
        pos += 2;
        count += 1;

        // Full batch → send it
        if pos >= 64 {
            if serial.write_packet(&batch).await.is_err() {
                break 'stream; // USB dropped
            }
            pos = 0;
        }

        // Every ~32ms (256 samples), check for a stop byte from the host.
        // with_timeout tries to read for 2ms — if nothing arrives, continue.
        if count % 256 == 0 {
            let mut stop_buf = [0u8; 8];
            match with_timeout(Duration::from_millis(2), serial.read_packet(&mut stop_buf)).await {
                Ok(Ok(n)) if n > 0 => {
                    defmt::info!("Mic stop received");
                    break 'stream;
                }
                _ => {} // timeout or empty = keep streaming
            }
        }
    }

    // Tell the host the stream is over
    serial.write_packet(b"MIC_DONE\n").await.ok();
    defmt::info!("Mic stream ended");
}
