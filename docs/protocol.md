# pico-main Serial Protocol

All communication over USB CDC serial at 115200 baud.

## Mode: CLI (default)

ASCII text, line-terminated with `\r\n`.

| Direction | Format | Meaning |
|---|---|---|
| host → Pico | `arm\r` | Arm ESC |
| host → Pico | `throttle 25\r` | Set throttle to 25% |
| host → Pico | `fly 25\r` | Arm + throttle in one step |
| host → Pico | `stop\r` | Emergency stop |
| host → Pico | `status\r` | Query state |
| host → Pico | `0x03` (Ctrl+C) | Emergency stop (any time) |
| Pico → host | plain text | Human-readable response |
| host → Pico | anything containing `"invoco"` | Enter mic mode |

## Mode: Mic streaming

Triggered by sending the invocation phrase. Pico responds, then streams binary audio.

### Entry
```
host → Pico:  "maquina de la chamba, yo te invoco\r"
Pico → host:  "La maquina despierta...\r\n"  (text)
Pico → host:  "MIC_READY\n"                  (text — marks start of binary stream)
```

### Stream
```
Pico → host:  [u8; 64] packets, continuous
              Each packet = 32 × uint16 little-endian samples
              Sample range: 0–4095 (12-bit ADC)
              Silence center: 2048 (VCC/2 ≈ 1.65V)
              Sample rate: 8000 Hz
              Bit rate: ~16 KB/s
```

### Detecting audio vs marker bytes
Valid audio samples are 12-bit: high byte is always `0x00`–`0x0F`.
Any byte with high nibble `> 0x0F` is part of an ASCII marker, not audio.

### Exit
```
host → Pico:  any single byte (e.g. b"s")    (stop signal)
Pico → host:  "MIC_DONE\n"                   (text — marks end of stream)
Pico → host:  "La maquina descansa.\r\n"     (text)
Pico → host:  "> "                            (returns to CLI prompt)
```

## Adding a new mode

1. Define a trigger phrase or command in `firmware/pico-main/src/main.rs`
2. Add the binary/text protocol here
3. Add the host-side handler in `host/`
