#!/usr/bin/env python3
"""
mX Audio Relay
==============
Bridges a Pico mic node and the brain (Mac / Pi 4) over the internet.

Port 5000 → Pico mic node connects here  (audio out)
Port 5001 → Brain connects here           (audio in, commands out)

Audio flows:  Pico → relay → Brain
Commands flow: Brain → relay → Pico  (future: mute, reboot, etc.)

Deployed at: 168.231.113.54
Managed by:  systemd (mx-relay.service)
Deploy with: ./infra/deploy.sh relay
"""
import socket, threading, time, select

MIC_PORT   = 5000
BRAIN_PORT = 5001
CHUNK      = 4096


def make_server(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port))
    s.listen(1)
    return s


def forward(src, dst, label):
    while True:
        try:
            data = src.recv(CHUNK)
            if not data:
                break
            dst.sendall(data)
        except Exception:
            break
    print(f"[relay] {label} ended")


def main():
    mic_srv   = make_server(MIC_PORT)
    brain_srv = make_server(BRAIN_PORT)
    print(f"[relay] listening — mic on :{MIC_PORT}  brain on :{BRAIN_PORT}")

    while True:
        pending = {mic_srv: None, brain_srv: None}
        waiting = list(pending.keys())

        print("[relay] waiting for mic and brain to connect...")
        while None in pending.values():
            ready, _, _ = select.select(waiting, [], [])
            for s in ready:
                conn, addr = s.accept()
                label = "mic" if s is mic_srv else "brain"
                print(f"[relay] {label} connected from {addr[0]}")
                pending[s] = conn
                waiting.remove(s)

        mic_conn   = pending[mic_srv]
        brain_conn = pending[brain_srv]
        print("[relay] both connected — bridging audio")

        t = threading.Thread(
            target=forward, args=(mic_conn, brain_conn, "mic→brain"), daemon=True)
        t.start()
        forward(brain_conn, mic_conn, "brain→mic")

        print("[relay] session ended — restarting")
        for c in (mic_conn, brain_conn):
            try: c.close()
            except: pass
        time.sleep(1)


if __name__ == "__main__":
    main()
