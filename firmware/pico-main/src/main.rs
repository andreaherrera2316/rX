// main.rs — pico-main entry point
//
// Wires together hardware modules and runs the serial command loop.
// Heavy logic lives in motor.rs and mic.rs — this file just connects things.
//
// Mic mode invoke: type anything containing "invoco"
//   "maquina de la chamba, yo te invoco"  ← the canonical phrase
//   "invoco"                               ← also works

#![no_std]
#![no_main]

mod motor;
mod mic;

use embassy_executor::Spawner;
use embassy_rp::bind_interrupts;
use embassy_rp::peripherals::USB;
use embassy_rp::pwm::Pwm;
use embassy_rp::usb::{Driver, InterruptHandler as UsbInterruptHandler};
use embassy_rp::adc::{Adc, Channel, Config as AdcConfig, InterruptHandler as AdcInterruptHandler};
use embassy_rp::gpio::Pull;
use embassy_usb::class::cdc_acm::{CdcAcmClass, State};
use embassy_usb::UsbDevice;
use static_cell::StaticCell;
use {defmt_rtt as _, panic_probe as _};

use motor::{Motor, esc_config};

bind_interrupts!(struct Irqs {
    USBCTRL_IRQ => UsbInterruptHandler<USB>;
    ADC_IRQ_FIFO => AdcInterruptHandler;
});

#[embassy_executor::task]
async fn usb_task(mut device: UsbDevice<'static, Driver<'static, USB>>) -> ! {
    device.run().await
}

#[embassy_executor::main]
async fn main(spawner: Spawner) -> ! {
    let p = embassy_rp::init(Default::default());
    defmt::info!("Boot OK");

    // ── USB serial ─────────────────────────────────────
    static STATE:        StaticCell<State<'static>> = StaticCell::new();
    static CONFIG_DESC:  StaticCell<[u8; 256]>      = StaticCell::new();
    static BOS_DESC:     StaticCell<[u8; 256]>      = StaticCell::new();
    static MSOS_DESC:    StaticCell<[u8; 256]>      = StaticCell::new();
    static CONTROL_BUF:  StaticCell<[u8; 64]>       = StaticCell::new();

    let driver = Driver::new(p.USB, Irqs);

    let mut usb_cfg = embassy_usb::Config::new(0x2e8a, 0x000a);
    usb_cfg.manufacturer      = Some("DroneCtrl");
    usb_cfg.product           = Some("pico-main");
    usb_cfg.serial_number     = Some("001");
    usb_cfg.max_power         = 100;
    usb_cfg.max_packet_size_0 = 64;

    let mut builder = embassy_usb::Builder::new(
        driver, usb_cfg,
        CONFIG_DESC.init([0; 256]),
        BOS_DESC.init([0; 256]),
        MSOS_DESC.init([0; 256]),
        CONTROL_BUF.init([0; 64]),
    );

    let mut serial = CdcAcmClass::new(&mut builder, STATE.init(State::new()), 64);
    spawner.spawn(usb_task(builder.build())).unwrap();

    // ── Motor — GP4, PWM Slice 2A ──────────────────────
    let esc_cfg = esc_config();
    let pwm     = Pwm::new_output_a(p.PWM_SLICE2, p.PIN_4, esc_cfg.clone());
    let mut motor1 = Motor::new(pwm, esc_cfg);

    // ── Mic — GP26, ADC0 ───────────────────────────────
    let mut adc    = Adc::new(p.ADC, Irqs, AdcConfig::default());
    let mut mic_ch = Channel::new_pin(p.PIN_26, Pull::None);

    defmt::info!("Ready — motor GP4, mic GP26");

    // ── Command loop state ─────────────────────────────
    let mut cmd_buf: [u8; 64] = [0; 64];
    let mut cmd_len:  usize;
    let mut throttle: f32     = 0.0;
    let mut skip_lf:  bool;

    loop {
        serial.wait_connection().await;
        defmt::info!("Serial connected");

        write_str(&mut serial, "\r\n=== pico-main ===\r\n").await;
        write_str(&mut serial, "  arm / throttle N / fly N / stop / status / reboot / help\r\n").await;
        write_str(&mut serial, "  mic: \"maquina de la chamba, yo te invoco\"\r\n").await;
        write_str(&mut serial, "\r\n> ").await;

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
                            // ── Enter ──────────────────────────────────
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
                                    // ── Reboot into USB bootloader ─────
                                    write_str(&mut serial, "Rebooting to bootloader...\r\n").await;
                                    embassy_time::Timer::after(embassy_time::Duration::from_millis(100)).await;
                                    embassy_rp::rom_data::reset_to_usb_boot(0, 0);
                                } else if mic::is_mic_invoke(cmd) {
                                    // ── Invoke the machine ─────────────
                                    write_str(&mut serial, "La maquina despierta...\r\n").await;
                                    write_str(&mut serial, "MIC_READY\n").await;
                                    mic::stream(&mut adc, &mut mic_ch, &mut serial).await;
                                    write_str(&mut serial, "La maquina descansa.\r\n> ").await;
                                } else {
                                    // ── Motor command ──────────────────
                                    let resp = motor_cmd(cmd, &mut motor1, &mut throttle);
                                    write_str(&mut serial, resp.as_str()).await;
                                    write_str(&mut serial, "\r\n> ").await;
                                }

                                cmd_len = 0;
                            }

                            // ── Backspace ──────────────────────────────
                            0x7f | 0x08 => {
                                if cmd_len > 0 {
                                    cmd_len -= 1;
                                    let _ = serial.write_packet(b"\x08 \x08").await;
                                }
                            }

                            // ── Ctrl+C = emergency stop ─────────────────
                            0x03 => {
                                motor1.stop();
                                throttle = 0.0;
                                write_str(&mut serial, "\r\n!! STOP !!\r\n> ").await;
                                cmd_len = 0;
                            }

                            // ── Regular character ───────────────────────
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
                Ok(_)  => continue,    // empty read — not a disconnect
                Err(_) => break 'read, // real USB error = disconnected
            }
        }

        defmt::info!("Serial disconnected");
    }
}

// ── Motor command parser ───────────────────────────────
fn motor_cmd(
    cmd: &str,
    motor: &mut Motor<'_>,
    throttle: &mut f32,
) -> heapless::String<128> {
    use core::fmt::Write;
    let mut r = heapless::String::<128>::new();

    match cmd {
        "arm" => {
            motor.arm();
            let _ = write!(r, "Armed. Wait for ESC beeps.");
        }
        "stop" => {
            motor.stop();
            *throttle = 0.0;
            let _ = write!(r, "!! Stopped and disarmed.");
        }
        "status" => {
            let _ = write!(r, "Armed: {}  Throttle: {}%",
                if motor.is_armed() { "yes" } else { "no" },
                *throttle as u32);
        }
        "help" => {
            let _ = write!(r, "arm | throttle N | fly N | stop | status | reboot | help");
        }
        _ if cmd.starts_with("throttle ") => {
            match parse_f32(&cmd[9..]) {
                Some(v) if motor.is_armed() => {
                    let us = motor.set_throttle(v);
                    *throttle = v;
                    let _ = write!(r, "Throttle {}% ({}us)", v as u32, us);
                }
                Some(_) => { let _ = write!(r, "Not armed! Run 'arm' first."); }
                None    => { let _ = write!(r, "Bad value. Usage: throttle 25"); }
            }
        }
        _ if cmd.starts_with("fly ") => {
            match parse_f32(&cmd[4..]) {
                Some(v) => {
                    if !motor.is_armed() { motor.arm(); }
                    let us = motor.set_throttle(v);
                    *throttle = v;
                    let _ = write!(r, "Flying {}% ({}us)", v as u32, us);
                }
                None => { let _ = write!(r, "Bad value. Usage: fly 25"); }
            }
        }
        _ => { let _ = write!(r, "Unknown: '{}'. Type 'help'.", cmd); }
    }

    r
}

// ── Helpers ────────────────────────────────────────────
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
    let mut n = 0.0f32;
    let mut dec = false;
    let mut dp  = 1.0f32;
    for b in s.bytes() {
        match b {
            b'0'..=b'9' => {
                let d = (b - b'0') as f32;
                if dec { dp *= 10.0; n += d / dp; }
                else   { n = n * 10.0 + d; }
            }
            b'.' => { if dec { return None; } dec = true; }
            _ => return None,
        }
    }
    Some(n)
}
