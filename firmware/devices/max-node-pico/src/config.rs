// config.rs — all configuration for the Ear node
//
// To retarget this node (different network, different hardware):
//   Edit ONLY this file, recompile, flash.
//
// HAL: pin numbers and baud rates live here — never scattered through main.rs.

// ── Network ──────────────────────────────────────────────────────────────────

pub const WIFI_SSID:     &str = "MaxNet";
pub const WIFI_PASSWORD: &str = "MaxNetPassword";  // must match setup_hotspot.sh
pub const BRAIN_HOST:    &str = "192.168.4.1";     // Pi 4 MaxNet static IP
pub const BRAIN_PORT:     u16 = 5001;              // TCP audio port on brain

// ── Hardware pins ─────────────────────────────────────────────────────────────

pub const MIC_ADC_PIN: u8  = 26;     // GP26 = ADC0 → GY-MAX4466 OUT
pub const UART_TX_PIN: u8  = 0;      // GP0  = UART0 TX → ESP-01 RX
pub const UART_RX_PIN: u8  = 1;      // GP1  = UART0 RX ← ESP-01 TX
pub const UART_BAUD:   u32 = 115_200; // stock ESP-01 baud rate

// ── Audio ─────────────────────────────────────────────────────────────────────
//
// 8-bit PCM: 8kHz × 1 byte = 8000 bytes/sec < 11520 bytes/sec (115200 baud) ✓
// The brain converts 8-bit → 16-bit signed before feeding Whisper/resemblyzer.
// When upgraded to XIAO ESP32-S3 (native WiFi), switch to pcm_16bit_8khz here
// and update the handshake JSON below.

pub const AUDIO_FORMAT: &str = "pcm_8bit_8khz";

// ── Peripheral identity ───────────────────────────────────────────────────────

pub const PERIPHERAL_ID:   &str = "ear_01";
pub const PERIPHERAL_TYPE: &str = "ear";
