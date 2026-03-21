// mx-wifi — ESP-01 WiFi streaming driver
//
// Connects an ESP-01 module to a WiFi network and streams raw bytes
// to a TCP server using AT command passthrough mode.
//
// Hardware-agnostic: works with any async UART via embedded-io-async.
// On RP2040 with embassy-rp 0.9+, use BufferedUart which implements both
// embedded_io_async::Read and Write:
//   let uart = BufferedUart::new(p.UART0, p.PIN_0, p.PIN_1, Irqs, tx_buf, rx_buf, cfg);
//   let mut wifi = WifiStream::new(uart);
//
// AT command sequence:
//   AT              → alive check
//   AT+RST          → soft reset (ensures clean state)
//   AT+CWMODE=1     → station mode (connect to AP, not create one)
//   AT+CWJAP        → join WiFi network
//   AT+CIPSTART TCP → open TCP connection to relay server
//   AT+CIPMODE=1    → passthrough mode (raw bytes go directly to TCP)
//   AT+CIPSEND      → enter data mode (module shows ">")
//   [stream bytes]  → every byte written goes to TCP immediately
//
// Why passthrough mode?
//   Normal AT mode: AT+CIPSEND=N, then N bytes, wait SEND OK — overhead per packet
//   Passthrough:    one setup command, then raw bytes forever — zero overhead
//   At 115200 baud (stock ESP-01): passthrough is the only way to sustain 8kHz audio

#![no_std]

use core::fmt::Write as FmtWrite;
use embedded_io_async::{Read, Write};
use embassy_time::{Duration, Instant, Timer};
use heapless::String;

// How long to wait for each AT response before giving up
const AT_TIMEOUT_MS: u64 = 8_000;
const WIFI_TIMEOUT_MS: u64 = 20_000;  // WiFi join can be slow

pub struct WifiStream<U> {
    uart: U,
}

impl<U: Read + Write> WifiStream<U> {
    pub fn new(uart: U) -> Self {
        Self { uart }
    }

    // ── Public API ───────────────────────────────────────

    /// Connect to WiFi and open a TCP stream to the relay.
    /// Returns true if ready to stream, false on any failure.
    ///
    /// After this returns true, call send() continuously with audio data.
    pub async fn connect(
        &mut self,
        ssid:       &str,
        password:   &str,
        relay_host: &str,
        relay_port: u16,
    ) -> bool {
        defmt::info!("WiFi: starting AT sequence");

        // 1. Alive check
        if !self.at(b"AT", b"OK", AT_TIMEOUT_MS).await {
            defmt::error!("ESP-01 not responding");
            return false;
        }
        defmt::info!("WiFi: ESP-01 alive");

        // 2. Soft reset — ensures clean state
        self.send_raw(b"AT+RST\r\n").await;
        if !self.wait_for(b"ready", 5_000).await {
            defmt::warn!("WiFi: RST did not return 'ready', continuing anyway");
        }
        Timer::after(Duration::from_millis(500)).await;
        defmt::info!("WiFi: reset done");

        // 3. Station mode
        if !self.at(b"AT+CWMODE=1", b"OK", AT_TIMEOUT_MS).await {
            defmt::error!("WiFi: CWMODE failed");
            return false;
        }

        // 4. Join WiFi
        let mut cmd: String<128> = String::new();
        write!(cmd, "AT+CWJAP=\"{}\",\"{}\"", ssid, password).ok();
        self.send_raw(cmd.as_bytes()).await;
        self.send_raw(b"\r\n").await;
        if !self.wait_for(b"GOT IP", WIFI_TIMEOUT_MS).await {
            defmt::error!("WiFi: CWJAP failed — check SSID/password");
            return false;
        }
        defmt::info!("WiFi: joined network");

        // 5. Open TCP connection to relay
        let mut cmd: String<128> = String::new();
        write!(cmd, "AT+CIPSTART=\"TCP\",\"{}\",{}", relay_host, relay_port).ok();
        self.send_raw(cmd.as_bytes()).await;
        self.send_raw(b"\r\n").await;
        if !self.wait_for(b"CONNECT", AT_TIMEOUT_MS).await {
            defmt::error!("WiFi: CIPSTART failed — relay not reachable?");
            return false;
        }
        defmt::info!("WiFi: TCP connected to relay");

        // 6. Enable passthrough mode
        if !self.at(b"AT+CIPMODE=1", b"OK", AT_TIMEOUT_MS).await {
            defmt::error!("WiFi: CIPMODE=1 failed");
            return false;
        }

        // 7. Enter data mode — module shows ">" when ready
        self.send_raw(b"AT+CIPSEND\r\n").await;
        if !self.wait_for(b">", AT_TIMEOUT_MS).await {
            defmt::error!("WiFi: CIPSEND did not show prompt");
            return false;
        }

        defmt::info!("WiFi: in passthrough — streaming");
        true
    }

    /// Send raw bytes. Call only after connect() succeeds.
    /// In passthrough mode every byte goes directly to the TCP stream.
    pub async fn send(&mut self, data: &[u8]) {
        self.uart.write_all(data).await.ok();
    }

    // ── AT command helpers ────────────────────────────────

    async fn send_raw(&mut self, data: &[u8]) {
        self.uart.write_all(data).await.ok();
    }

    async fn at(&mut self, cmd: &[u8], expect: &[u8], timeout_ms: u64) -> bool {
        self.send_raw(cmd).await;
        self.send_raw(b"\r\n").await;
        self.wait_for(expect, timeout_ms).await
    }

    /// Read bytes from UART until `target` appears in the stream,
    /// or `timeout_ms` elapses. Returns true if found.
    async fn wait_for(&mut self, target: &[u8], timeout_ms: u64) -> bool {
        let deadline = Instant::now() + Duration::from_millis(timeout_ms);
        let mut matched = 0usize;  // how many bytes of target we've matched so far
        let mut buf = [0u8; 1];

        loop {
            if Instant::now() >= deadline {
                return false;
            }

            // Read one byte with a 100ms sub-timeout so we re-check deadline
            let read_result = embassy_time::with_timeout(
                Duration::from_millis(100),
                self.uart.read(&mut buf),
            ).await;

            match read_result {
                Ok(Ok(_)) => {
                    // KMP-lite: if this byte matches target[matched], advance.
                    // If it doesn't, reset (simple version — fine for short AT responses)
                    if buf[0] == target[matched] {
                        matched += 1;
                        if matched == target.len() {
                            return true;  // found it
                        }
                    } else {
                        matched = 0;
                        // Re-check first byte in case this byte starts a new match
                        if buf[0] == target[0] {
                            matched = 1;
                        }
                    }
                }
                _ => {} // sub-timeout or error — loop and re-check deadline
            }
        }
    }
}
