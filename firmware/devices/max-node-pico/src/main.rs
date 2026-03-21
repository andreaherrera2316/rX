// max-node-pico — Ear node (wireless mic → brain)
//
// Components wired together here:
//
//   [GP26 ADC]  ──→  mx-mic  ──→  [audio channel]  ──→  mx-wifi  ──→  [ESP-01 UART0]
//
// The mic component samples at 8kHz and produces 8-bit audio batches.
// The wifi component streams those batches to the Pi 4 brain over TCP.
//
// Audio format over TCP: raw 8-bit PCM, 8kHz, mono, unsigned (128 = silence)
// The brain converts 8-bit → 16-bit signed before Whisper/resemblyzer.
//
// To retarget (different network, different brain IP, different pins):
//   Edit src/config.rs only. This file never changes for hardware swaps.
//
// Hardware (current):
//   Mic  → GP26 / ADC0       (GY-MAX4466 electret)
//   ESP-01 RX ← GP0 / UART0 TX
//   ESP-01 TX → GP1 / UART0 RX
//   Power from 3.3V rail + URGENEX 850mAh 1S LiPo on VSYS

#![no_std]
#![no_main]

mod config;
use config::*;

use embassy_executor::Spawner;
use embassy_rp::bind_interrupts;
use embassy_rp::adc::{Adc, Channel as AdcChannel, Config as AdcConfig, InterruptHandler as AdcIrq};
use embassy_rp::uart::{BufferedUart, BufferedInterruptHandler, Config as UartConfig};
use embassy_rp::gpio::Pull;
use embassy_rp::peripherals::UART0;
use embassy_time::{Duration, Timer};
use embassy_futures::join::join;
use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::channel::Channel;
use heapless::String;
use {defmt_rtt as _, panic_probe as _};

use mx_wifi::WifiStream;

// ── Audio pipeline buffer ─────────────────────────────────────────────────────
//
// Channel holds 8 batches of 64 bytes each = 512 bytes = 64ms of audio.
// Absorbs WiFi send jitter. Mic drops batches if WiFi falls behind.

type AudioBuf = [u8; 64];
static AUDIO_CH: Channel<CriticalSectionRawMutex, AudioBuf, 8> = Channel::new();

// ── UART buffers (static so they outlive main) ────────────────────────────────
//
// BufferedUart needs interrupt-driven buffers for async Read+Write.
// 256 bytes each: more than enough for AT command responses.

static mut UART_TX_BUF: [u8; 256] = [0u8; 256];
static mut UART_RX_BUF: [u8; 256] = [0u8; 256];

// ── Interrupt bindings ────────────────────────────────────────────────────────

bind_interrupts!(struct Irqs {
    ADC_IRQ_FIFO => AdcIrq;
    UART0_IRQ    => BufferedInterruptHandler<UART0>;
});

// ── Audio loops ───────────────────────────────────────────────────────────────
//
// Regular async functions (not Embassy tasks) — avoids the 'static lifetime
// requirement on task arguments. Both run concurrently via join() in main.

/// Mic loop — samples ADC at 8kHz, fills AUDIO_CH with 64-byte batches.
async fn mic_loop(mut adc: Adc<'_, embassy_rp::adc::Async>, mut pin: AdcChannel<'_>) {
    defmt::info!("mic_loop: starting 8kHz stream");
    mx_mic::stream_8bit(
        &mut adc,
        &mut pin,
        |batch| {
            // Try to send batch — drop if full (WiFi fell behind)
            AUDIO_CH.try_send(*batch).ok();
        },
        || false, // never stop
    ).await;
}

/// WiFi loop — connects to MaxNet, sends handshake, then drains AUDIO_CH to brain.
async fn wifi_loop(uart: BufferedUart) {
    let mut wifi = WifiStream::new(uart);

    loop {
        defmt::info!("wifi_loop: connecting to {} ...", WIFI_SSID);

        if wifi.connect(WIFI_SSID, WIFI_PASSWORD, BRAIN_HOST, BRAIN_PORT).await {
            defmt::info!("wifi_loop: connected — sending handshake");

            // ── Handshake: identify this peripheral to the brain ──────────
            // One JSON line, then switch to raw PCM stream.
            // Format: {"id":"ear_01","type":"ear","format":"pcm_8bit_8khz"}\n
            let mut hs: String<128> = String::new();
            use core::fmt::Write as _;
            write!(
                hs,
                "{{\"id\":\"{}\",\"type\":\"{}\",\"format\":\"{}\"}}\n",
                PERIPHERAL_ID, PERIPHERAL_TYPE, AUDIO_FORMAT
            ).ok();
            wifi.send(hs.as_bytes()).await;

            defmt::info!("wifi_loop: streaming audio");

            // ── Stream audio ──────────────────────────────────────────────
            loop {
                let batch = AUDIO_CH.receive().await;
                wifi.send(&batch).await;
            }
        } else {
            defmt::warn!("wifi_loop: connect failed, retrying in 5s");
            Timer::after(Duration::from_secs(5)).await;

            // Discard stale audio — don't send old data on reconnect
            while AUDIO_CH.try_receive().is_ok() {}
        }
    }
}

// ── Entry point ───────────────────────────────────────────────────────────────

#[embassy_executor::main]
async fn main(_spawner: Spawner) -> ! {
    let p = embassy_rp::init(Default::default());
    defmt::info!("max-node-pico (Ear) boot");

    // ── mx-mic: GP26 / ADC0 ──────────────────────────────────────────────────
    let adc = Adc::new(p.ADC, Irqs, AdcConfig::default());
    let pin = AdcChannel::new_pin(p.PIN_26, Pull::None);

    // ── mx-wifi: BufferedUart on UART0, GP0 TX / GP1 RX, 115200 baud ─────────
    // BufferedUart provides embedded_io_async::Read + Write for WifiStream.
    // 8kHz × 1 byte = 8000 bytes/sec < 11520 bytes/sec (115200 baud) ✓
    //
    // SAFETY: main() is the single entry point, called exactly once.
    //         These static buffers are only ever mutably referenced here.
    let mut uart_cfg = UartConfig::default();
    uart_cfg.baudrate = UART_BAUD;
    let uart = unsafe {
        BufferedUart::new(
            p.UART0, p.PIN_0, p.PIN_1, Irqs,
            &mut UART_TX_BUF,
            &mut UART_RX_BUF,
            uart_cfg,
        )
    };

    defmt::info!("Ear running — mic → channel → wifi → brain @ {}", BRAIN_HOST);

    // Run mic and wifi concurrently.
    // join() lets both futures share the same executor task without 'static bounds.
    join(mic_loop(adc, pin), wifi_loop(uart)).await;

    loop {
        Timer::after(Duration::from_secs(60)).await;
    }
}
