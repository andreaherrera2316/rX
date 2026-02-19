// main.rs — Drone Motor Controller
//
// ── DATA FLOW WALKTHROUGH ──────────────────────────────
//
// Here's exactly how data moves through this program:
//
// YOUR MAC                          USB CABLE                    PICO
// ─────────                         ─────────                    ────
// 1. You type "throttle 25"
//    in screen/terminal
//
// 2. Each keystroke is sent ──────────────────────────→ 3. USB hardware
//    as a USB packet (1-64 bytes)                          fires an interrupt
//                                                          (USBCTRL_IRQ)
//
//                                                      4. InterruptHandler
//                                                         wakes up usb_task
//
//                                                      5. CdcAcmClass.read_packet()
//                                                         returns the bytes
//
//                                                      6. Our loop in main()
//                                                         accumulates bytes in
//                                                         cmd_buf until Enter (\r)
//
//                                                      7. process_command() parses
//                                                         "throttle 25"
//
//                                                      8. motor.set_throttle(25.0)
//                                                         writes 1250 to PWM
//                                                         compare register
//
//                                                      9. PWM HARDWARE (not CPU!)
//                                                         now outputs 1250μs pulses
//                                                         on GP4 at 50Hz, forever,
//                                                         until we write a new value
//
//                                                      10. ESC reads the pulse width
//                                                          → spins motor at 25%
//
// 11. Response "Throttle: 25%  ←──────────────────── 12. write_str() sends response
//     (1250us)" appears in                               back over USB serial
//     your terminal

#![no_std]
#![no_main]

mod motor;

use embassy_executor::Spawner;
use embassy_rp::bind_interrupts;
use embassy_rp::peripherals::USB;
use embassy_rp::pwm::Pwm;
use embassy_rp::usb::{Driver, InterruptHandler};
use embassy_usb::class::cdc_acm::{CdcAcmClass, State};
use embassy_usb::UsbDevice;
use static_cell::StaticCell;
use {defmt_rtt as _, panic_probe as _};

use motor::{Motor, esc_config};

bind_interrupts!(struct Irqs {
    USBCTRL_IRQ => InterruptHandler<USB>;
});

#[embassy_executor::task]
async fn usb_task(mut device: UsbDevice<'static, Driver<'static, USB>>) -> ! {
    device.run().await
}

#[embassy_executor::main]
async fn main(spawner: Spawner) -> ! {
    let p = embassy_rp::init(Default::default());

    defmt::info!("=== Drone Motor Controller ===");

    // ── USB Serial Setup ───────────────────────────────
    static STATE: StaticCell<State<'static>> = StaticCell::new();
    static CONFIG_DESC: StaticCell<[u8; 256]> = StaticCell::new();
    static BOS_DESC: StaticCell<[u8; 256]> = StaticCell::new();
    static MSOS_DESC: StaticCell<[u8; 256]> = StaticCell::new();
    static CONTROL_BUF: StaticCell<[u8; 64]> = StaticCell::new();

    let driver = Driver::new(p.USB, Irqs);

    let mut config = embassy_usb::Config::new(0x2e8a, 0x000a);
    config.manufacturer = Some("DroneCtrl");
    config.product = Some("Motor Controller");
    config.serial_number = Some("001");
    config.max_power = 100;
    config.max_packet_size_0 = 64;

    let mut builder = embassy_usb::Builder::new(
        driver,
        config,
        CONFIG_DESC.init([0; 256]),
        BOS_DESC.init([0; 256]),
        MSOS_DESC.init([0; 256]),
        CONTROL_BUF.init([0; 64]),
    );

    let mut serial = CdcAcmClass::new(&mut builder, STATE.init(State::new()), 64);

    let usb_device = builder.build();
    spawner.spawn(usb_task(usb_device)).unwrap();

    // ── Motor Setup ────────────────────────────────────
    let esc_cfg = esc_config();
    let pwm = Pwm::new_output_a(p.PWM_SLICE2, p.PIN_4, esc_cfg.clone());
    let mut motor1 = Motor::new(pwm, esc_cfg);

    defmt::info!("Motor on GP4 ready.");

    // ── Command Loop ───────────────────────────────────
    //
    // Two nested loops:
    //   Outer: waits for USB serial connection (your Mac opens screen)
    //   Inner: reads and processes commands until real disconnect
    //
    // The key difference from the buggy version:
    //   Ok(0) = no data yet, keep waiting (NOT a disconnect)
    //   Err(_) = actual USB error = real disconnect

    let mut cmd_buf = [0u8; 64];
    let mut cmd_len: usize;
    let mut current_throttle: f32 = 0.0;
    let mut ignore_next_lf = false;  // prevents double-processing \r\n

    loop {
        serial.wait_connection().await;
        defmt::info!("Serial connected!");

        write_str(&mut serial, "\r\n=== Drone Motor Controller ===\r\n").await;
        write_str(&mut serial, "Commands:\r\n").await;
        write_str(&mut serial, "  arm          Arm the ESC\r\n").await;
        write_str(&mut serial, "  throttle N   Set throttle to N% (0-100)\r\n").await;
        write_str(&mut serial, "  fly N        Arm + set throttle in one step\r\n").await;
        write_str(&mut serial, "  stop         Emergency stop\r\n").await;
        write_str(&mut serial, "  status       Show current state\r\n").await;
        write_str(&mut serial, "  help         Show this message\r\n").await;
        write_str(&mut serial, "\r\n> ").await;

        cmd_len = 0;
        ignore_next_lf = false;

        'read: loop {
            let mut buf = [0u8; 64];
            match serial.read_packet(&mut buf).await {
                // ── GOT DATA ──
                Ok(n) if n > 0 => {
                    for i in 0..n {
                        let byte = buf[i];

                        // Handle \r\n sequences: if we just processed \r,
                        // skip the \n that follows it
                        if byte == b'\n' && ignore_next_lf {
                            ignore_next_lf = false;
                            continue;
                        }
                        ignore_next_lf = false;

                        match byte {
                            // Enter key — process the command
                            b'\r' | b'\n' => {
                                // If this was \r, the terminal might send \n next
                                if byte == b'\r' {
                                    ignore_next_lf = true;
                                }

                                if cmd_len > 0 {
                                    write_str(&mut serial, "\r\n").await;

                                    let response = process_command(
                                        &cmd_buf[..cmd_len],
                                        &mut motor1,
                                        &mut current_throttle,
                                    );

                                    write_str(&mut serial, response.as_str()).await;
                                    write_str(&mut serial, "\r\n> ").await;
                                    cmd_len = 0;
                                } else {
                                    // Empty enter — just show a new prompt
                                    write_str(&mut serial, "\r\n> ").await;
                                }
                            }
                            // Backspace
                            0x7f | 0x08 => {
                                if cmd_len > 0 {
                                    cmd_len -= 1;
                                    let _ = serial.write_packet(b"\x08 \x08").await;
                                }
                            }
                            // Ctrl+C — emergency stop shortcut
                            0x03 => {
                                motor1.stop();
                                current_throttle = 0.0;
                                write_str(&mut serial, "\r\n!! EMERGENCY STOP !!\r\n> ").await;
                                cmd_len = 0;
                            }
                            // Normal character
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
                // ── NO DATA (zero-length read) ──
                // This is normal for USB CDC — NOT a disconnect.
                // The old code had `_ => break` here which killed the connection.
                Ok(_) => {
                    // Do nothing, just loop back and read again
                    continue;
                }
                // ── ACTUAL ERROR ──
                // This means real USB disconnect.
                Err(_) => {
                    defmt::info!("Serial disconnected.");
                    break 'read;
                }
            }
        }
    }
}

// ── Write helper ───────────────────────────────────────
async fn write_str(
    serial: &mut CdcAcmClass<'static, Driver<'static, USB>>,
    s: &str,
) {
    let bytes = s.as_bytes();
    let mut offset = 0;
    while offset < bytes.len() {
        let end = core::cmp::min(offset + 64, bytes.len());
        match serial.write_packet(&bytes[offset..end]).await {
            Ok(()) => { offset = end; }
            Err(_) => return,  // write failed = disconnected, bail out
        }
    }
}

// ── Command Parser ─────────────────────────────────────
fn process_command(
    input: &[u8],
    motor: &mut Motor<'_>,
    current_throttle: &mut f32,
) -> heapless::String<128> {
    use core::fmt::Write;

    let mut response = heapless::String::<128>::new();
    let cmd = core::str::from_utf8(input).unwrap_or("").trim();

    if cmd == "arm" {
        motor.arm();
        let _ = write!(response, "ESC armed (1000us). Wait for beeps.");

    } else if cmd == "stop" {
        motor.stop();
        *current_throttle = 0.0;
        let _ = write!(response, "!! STOPPED. Motor disarmed.");

    } else if cmd == "status" {
        let armed = if motor.is_armed() { "YES" } else { "NO" };
        let _ = write!(response, "Armed: {}  |  Throttle: {}%", armed, *current_throttle as u32);

    } else if cmd == "help" {
        let _ = write!(response, "arm | throttle N | fly N | stop | status | help\r\nCtrl+C = emergency stop");

    } else if cmd.starts_with("throttle ") {
        let num_str = &cmd[9..];
        match parse_f32(num_str) {
            Some(val) => {
                if !motor.is_armed() {
                    let _ = write!(response, "Not armed! Type 'arm' first.");
                } else {
                    let pulse = motor.set_throttle(val);
                    *current_throttle = val;
                    let _ = write!(response, "Throttle: {}% ({}us)", val as u32, pulse);
                }
            }
            None => {
                let _ = write!(response, "Bad number. Usage: throttle 25");
            }
        }

    } else if cmd.starts_with("fly ") {
        // fly N = arm (if needed) + set throttle in one command
        let num_str = &cmd[4..];
        match parse_f32(num_str) {
            Some(val) => {
                if !motor.is_armed() {
                    motor.arm();
                }
                let pulse = motor.set_throttle(val);
                *current_throttle = val;
                let _ = write!(response, "Flying at {}% ({}us)", val as u32, pulse);
            }
            None => {
                let _ = write!(response, "Bad number. Usage: fly 25");
            }
        }

    } else if !cmd.is_empty() {
        let _ = write!(response, "Unknown: '{}'. Type 'help'.", cmd);
    }

    response
}

// ── Float parser ───────────────────────────────────────
fn parse_f32(s: &str) -> Option<f32> {
    let s = s.trim();
    if s.is_empty() {
        return None;
    }

    let mut result: f32 = 0.0;
    let mut decimal = false;
    let mut decimal_places: f32 = 1.0;

    for byte in s.bytes() {
        match byte {
            b'0'..=b'9' => {
                let digit = (byte - b'0') as f32;
                if decimal {
                    decimal_places *= 10.0;
                    result += digit / decimal_places;
                } else {
                    result = result * 10.0 + digit;
                }
            }
            b'.' => {
                if decimal { return None; }
                decimal = true;
            }
            _ => return None,
        }
    }

    Some(result)
}
