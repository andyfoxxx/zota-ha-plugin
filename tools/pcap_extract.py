"""Extract ZOTA LAN module TCP streams from a pcap capture.

Usage:
    python tools/pcap_extract.py captures/sniffer.pcap [--host 192.168.88.28] [--port 1977]

Prints each TCP segment payload as hex + ASCII, grouped per stream and direction.
Works with libpcap files produced by MikroTik /tool sniffer or Wireshark/tcpdump.
Only stdlib is used.
"""

from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

# Link types we expect from MikroTik/Wireshark captures.
LINKTYPE_ETHERNET = 1
LINKTYPE_RAW = 101
LINKTYPE_LINUX_SLL = 113
LINKTYPE_IPV4 = 228


@dataclass
class Segment:
    ts: float
    src: str
    dst: str
    sport: int
    dport: int
    seq: int
    payload: bytes


def hexdump(data: bytes, width: int = 16) -> str:
    lines = []
    for off in range(0, len(data), width):
        chunk = data[off : off + width]
        hexpart = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"    {off:04x}  {hexpart:<{width * 3}}  {asc}")
    return "\n".join(lines)


def parse_ipv4(buf: bytes) -> tuple[str, str, bytes] | None:
    if len(buf) < 20 or buf[0] >> 4 != 4:
        return None
    ihl = (buf[0] & 0x0F) * 4
    proto = buf[9]
    src = ".".join(str(b) for b in buf[12:16])
    dst = ".".join(str(b) for b in buf[16:20])
    return src, dst, proto, buf[ihl:]


def iter_tcp_segments(path: Path):
    with path.open("rb") as f:
        magic = f.read(4)
        if magic == b"\xd4\xc3\xb2\xa1":
            endian, nano = "<", False
        elif magic == b"\xa1\xb2\xc3\xd4":
            endian, nano = ">", False
        elif magic == b"\x4d\x3c\xb2\xa1":
            endian, nano = "<", True
        elif magic == b"\xa1\xb2\x3c\x4d":
            endian, nano = ">", True
        elif magic in (b"\x0a\x0d\x0d\x0a",):  # pcapng
            raise SystemExit(
                "pcapng не поддерживается: экспортируйте как .pcap "
                "(в Wireshark: File -> Export Specified Packets -> pcap)"
            )
        else:
            raise SystemExit(f"Неизвестный формат файла: {magic!r}")

        ver_maj, ver_min, tz, sig, snap, linktype = struct.unpack(
            endian + "HHiIII", f.read(20)
        )
        while True:
            hdr = f.read(16)
            if len(hdr) < 16:
                break
            ts_sec, ts_frac, incl_len, orig_len = struct.unpack(endian + "IIII", hdr)
            buf = f.read(incl_len)
            ts = ts_sec + ts_frac / (1e9 if nano else 1e6)

            if linktype == LINKTYPE_ETHERNET:
                if len(buf) < 14:
                    continue
                ethertype = struct.unpack("!H", buf[12:14])[0]
                off = 14
                while ethertype in (0x8100, 0x88A8):  # VLAN tags
                    if len(buf) < off + 4:
                        break
                    ethertype = struct.unpack("!H", buf[off + 2 : off + 4])[0]
                    off += 4
                if ethertype != 0x0800:
                    continue
                ip_buf = buf[off:]
            elif linktype in (LINKTYPE_RAW, LINKTYPE_IPV4):
                ip_buf = buf
            elif linktype == LINKTYPE_LINUX_SLL:
                ip_buf = buf[16:]
            else:
                continue

            parsed = parse_ipv4(ip_buf)
            if not parsed:
                continue
            src, dst, proto, payload = parsed
            if proto != 6 or len(payload) < 20:  # TCP
                continue
            sport, dport, seq = struct.unpack("!HHI", payload[:8])
            data_off = (payload[12] >> 4) * 4
            data = payload[data_off:]
            if data:
                yield Segment(ts, src, dst, sport, dport, seq, data)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pcap", type=Path)
    ap.add_argument("--host", default="192.168.88.28")
    ap.add_argument("--port", type=int, default=1977)
    args = ap.parse_args()

    count = 0
    for seg in iter_tcp_segments(args.pcap):
        if args.host not in (seg.src, seg.dst):
            continue
        if args.port not in (seg.sport, seg.dport):
            continue
        count += 1
        direction = "->" if seg.dst == args.host else "<-"
        print(
            f"\n[{seg.ts:.6f}] {seg.src}:{seg.sport} {direction} "
            f"{seg.dst}:{seg.dport}  len={len(seg.payload)}"
        )
        print(hexdump(seg.payload))
    print(f"\n{count} TCP-сегментов с данными")
    if count == 0:
        print(
            "Сегментов не найдено. Проверьте, что в захвате есть трафик "
            f"{args.host}:{args.port} и что файл — обычный .pcap",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
