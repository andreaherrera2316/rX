// drone-pico — motor controller + USB mic streaming
//
// Components:
//   mx-motor → ESC PWM on GP4 / PWM_SLICE2
//   mx-mic   → ADC mic on GP26 / ADC0, streamed over USB serial
//
// Invoke mic: "maquina de la chamba, yo te invoco"
//
// ── FUTURE ROVER REFERENCE ───────────────────────────────────────────────────
// The motor control here (mx-motor on GP4, arm/throttle/stop) is the reference
// implementation for the Ground Scout (rover). When the rover is built, a new
// device (devices/ground-scout-pico/) imports mx-motor and adapts this pattern
// with a servo for steering. DO NOT delete or modify for rover purposes here —
// the rover gets its own device directory.
// ─────────────────────────────────────────────────────────────────────────────

#![no_std]
#![no_main]

use embassy_executor::Spawner;
use embassy_rp::bind_interrupts;
use embassy_rp::peripherals::USB;
use embassy_rp::pwm::Pwm;
use embassy_rp::usb::{Driver, InterruptHandler as UsbInterruptHandler};
use embassy_rp::adc::{Adc, Channel, Config as AdcConfig, InterruptHandler as AdcInterruptHandler};
use embassy_rp::gpio::Pull;
use embassy_usb::class::cdc_acm::{CdcAcmClass, State};
use embassy_usb::UsbDevice;
use embassy_time::with_timeout;
use static_cell::StaticCell;
use {defmt_rtt as _, panic_probe as _};

use mx_motor::{Motor, esc_config};

bind_interrupts!(struct Irqs {
    USBCTRL_IRQ  => UsbInterruptHandler<USB>;
    ADC_IRQ_FIFO => AdcInterruptHandler;
});

#[embassy_executor::task]
async fn usb_task(mut device: UsbDevice<'static, Driver<'static, USB>>) -> ! {
    device.run().await
}

#[embassy_executor::main]
async fn main(spawner: Spawner) -> ! {
    let p = embassy_rp::init(Default::default());
    defmt::info!("drone-pico boot");

    // ── USB serial ──────────────────────────────────────
    static STATE:       StaticCell<State<'static>>  = StaticCell::new();
    static CFG_DESC:    StaticCell<[u8; 256]>       = StaticCell::new();
    static BOS_DESC:    StaticCell<[u8; 256]>       = StaticCell::new();
    static MSOS_DESC:   StaticCell<[u8; 256]>       = StaticCell::new();
    static CTRL_BUF:    StaticCell<[u8; 64]>        = StaticCell::new();

    let driver = Driver::new(p.USB, Irqs);
    let mut usb_cfg = embassy_usb::Config::new(0x2e8a, 0x000a);
    usb_cfg.manufacturer      = Some("mX");
    usb_cfg.product           = Some("drone-pico");
    usb_cfg.serial_number     = Some("001");
    usb_cfg.max_power         = 100;
    usb_cfg.max_packet_size_0 = 64;

    let mut builder = embassy_usb::Builder::new(
        driver, usb_cfg,
        CFG_DESC.init([0; 256]),
        BOS_DESC.init([0; 256]),
        MSOS_DESC.init([0; 256]),
        CTRL_BUF.init([0; 64]),
    );
    let mut serial = CdcAcmClass::new(&mut builder, STATE.init(State::new()), 64);
    spawner.spawn(usb_task(builder.build())).unwrap();

    // ── Motor — mx-motor component ──────────────────────
    let cfg  = esc_config();
    let pwm  = Pwm::new_output_a(p.PWM_SLICE2, p.PIN_4, cfg.clone());
    let mut motor = Motor::new(pwm, cfg);

    // ── Mic — mx-mic component ──────────────────────────
    let mut adc    = Adc::new(p.ADC, Irqs, AdcConfig::default());
    let mut mic_ch = Channel::new_pin(p.PIN_26, Pull::None);

    defmt::info!("Ready — motor GP4, mic GP26");

    // ── Command loop ────────────────────────────────────
    let mut cmd_buf: [u8; 64] = [0; 64];
    let mut cmd_len: usize;
    let mut throttle: f32     = 0.0;
    let mut skip_lf:  bool;

    loop {
        serial.wait_connection().await;
        defmt::info!("USB connected");

        write_str(&mut serial, "\r\n=== drone-pico ===\r\n").await;
        write_str(&mut serial, "  arm | throttle N | fly N | stop | status | reboot | help\r\n").await;
        write_str(&mut serial, "  mic: \"maquina de la chamba, yo te invoco\"\r\n\r\n> ").await;

        cmd_len = 0;
        skip_lf = false;

        'read: loop {
            let mut buf = [0u8; 64];
            match serial.read_packet(&mut buf).await {
                Ok(n) if n > 0 => {
                    for i in 0..n {
                        let byte = buf[i];
                        if byte == b'\n' && skip_lf { skip_lf = false; continue; }
                        skip_lf = false;

                        match byte {
                            b'\r' | b'\n' => {
                                if byte == b'\r' { skip_lf = true; }
                                if cmd_len == 0 {
                                    write_str(&mut serial, "\r\n> ").await;
                                    continue;
                                }
                                write_str(&mut serial, "\r\n").await;
                                let cmd = core::str::from_utf8(&cmd_buf[..cmd_len])
                                    .unwrap_or("").trim();

                                if cmd == "reboot" {
                                    write_str(&mut serial, "Rebooting...\r\n").await;
                                    embassy_time::Timer::after(
                                        embassy_time::Duration::from_millis(100)).await;
                                    embassy_rp::rom_data::reset_to_usb_boot(0, 0);

                                } else if mx_mic::is_invoke(cmd) {
                                    // ── Stream mic over USB using mx-mic ──
                                    write_str(&mut serial, "La maquina despierta...\r\nMIC_READY\n").await;
                                    stream_mic_usb(&mut adc, &mut mic_ch, &mut serial).await;
                                    write_str(&mut serial, "La maquina descansa.\r\n> ").await;

                                } else {
                                    let resp = motor_cmd(cmd, &mut motor, &mut throttle);
                                    write_str(&mut serial, resp.as_str()).await;
                                    write_str(&mut serial, "\r\n> ").await;
                                }
                                cmd_len = 0;
                            }
                            0x7f | 0x08 => {
                                if cmd_len > 0 {
                                    cmd_len -= 1;
                                    let _ = serial.write_packet(b"\x08 \x08").await;
                                }
                            }
                            0x03 => {
                                motor.stop();
                                throttle = 0.0;
                                write_str(&mut serial, "\r\n!! STOP !!\r\n> ").await;
                                cmd_len = 0;
                            }
                            _ => {
                                if cmd_len < cmd_buf.len() - 1 {
                                    cmd_buf[cmd_len] = byte;
                                    cmd_len += 1;
                                    let _ = serial.write_packet(&[byte]).await;
                                }
                            }
                        }
                    }
                }
                Ok(_)  => continue,
                Err(_) => break 'read,
            }
        }
        defmt::info!("USB disconnected");
    }
}

// ── USB mic streaming (device-specific — uses 16-bit over USB) ──────────
//
// Samples the ADC at 8kHz, packs 32 samples into 64-byte batches (uint16-LE),
// and writes each batch to USB. Stops when the host sends any byte.
//
// Inline async loop — avoids block_on inside sync closures which would
// deadlock Embassy's single-threaded executor.
async fn stream_mic_usb(
    adc:    &mut embassy_rp::adc::Adc<'_, embassy_rp::adc::Async>,
    pin:    &mut embassy_rp::adc::Channel<'_>,
    serial: &mut CdcAcmClass<'static, Driver<'static, USB>>,
) {
    use embassy_time::{Duration, Ticker};

    let mut ticker = Ticker::every(Duration::from_micros(mx_mic::SAMPLE_INTERVAL_US));
    let mut batch  = [0u8; 64];
    let mut pos    = 0usize;

    loop {
        ticker.next().await;

        let raw        = mx_mic::read_sample(adc, pin).await;
        batch[pos]     = (raw & 0xFF) as u8;   // little-endian uint16
        batch[pos + 1] = (raw >> 8)   as u8;
        pos += 2;

        if pos >= 64 {
            // Write batch — break if USB disconnected
            if serial.write_packet(&batch).await.is_err() {
                break;
            }
            pos = 0;

            // Check for stop signal — host sends any byte to end the stream
            let mut buf = [0u8; 8];
            if let Ok(Ok(n)) = with_timeout(
                Duration::from_millis(1),
                serial.read_packet(&mut buf),
            ).await {
                if n > 0 { break; }
            }
        }
    }

    let _ = serial.write_packet(b"MIC_DONE\n").await;
    defmt::info!("USB mic stream ended");
}

// ── Motor command parser ────────────────────────────────
fn motor_cmd(cmd: &str, motor: &mut Motor<'_>, throttle: &mut f32) -> heapless::String<128> {
    use core::fmt::Write;
    let mut r = heapless::String::<128>::new();
    match cmd {
        "arm"    => { motor.arm(); let _ = write!(r, "Armed."); }
        "stop"   => { motor.stop(); *throttle = 0.0; let _ = write!(r, "!! Stopped."); }
        "status" => { let _ = write!(r, "Armed: {}  Throttle: {}%",
            if motor.is_armed() { "yes" } else { "no" }, *throttle as u32); }
        "help"   => { let _ = write!(r, "arm | throttle N | fly N | stop | status | reboot"); }
        _ if cmd.starts_with("throttle ") => {
            match parse_f32(&cmd[9..]) {
                Some(v) if motor.is_armed() => {
                    let us = motor.set_throttle(v); *throttle = v;
                    let _ = write!(r, "Throttle {}% ({}us)", v as u32, us);
                }
                Some(_) => { let _ = write!(r, "Not armed!"); }
                None    => { let _ = write!(r, "Bad value."); }
            }
        }
        _ if cmd.starts_with("fly ") => {
            match parse_f32(&cmd[4..]) {
                Some(v) => {
                    if !motor.is_armed() { motor.arm(); }
                    let us = motor.set_throttle(v); *throttle = v;
                    let _ = write!(r, "Flying {}% ({}us)", v as u32, us);
                }
                None => { let _ = write!(r, "Bad value."); }
            }
        }
        _ => { let _ = write!(r, "Unknown: '{}'. Type help.", cmd); }
    }
    r
}

async fn write_str(serial: &mut CdcAcmClass<'static, Driver<'static, USB>>, s: &str) {
    let b = s.as_bytes();
    let mut off = 0;
    while off < b.len() {
        let end = core::cmp::min(off + 64, b.len());
        match serial.write_packet(&b[off..end]).await {
            Ok(()) => off = end,
            Err(_) => return,
        }
    }
}

fn parse_f32(s: &str) -> Option<f32> {
    let s = s.trim();
    if s.is_empty() { return None; }
    let mut n = 0.0f32; let mut dec = false; let mut dp = 1.0f32;
    for b in s.bytes() {
        match b {
            b'0'..=b'9' => {
                let d = (b - b'0') as f32;
                if dec { dp *= 10.0; n += d / dp; } else { n = n * 10.0 + d; }
            }
            b'.' => { if dec { return None; } dec = true; }
            _ => return None,
        }
    }
    Some(n)
}
