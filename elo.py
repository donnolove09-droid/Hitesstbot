#!/usr/bin/env python3
"""sysinfo.py - Kiểm tra thông số máy chạy iSH (Alpine, chỉ dùng thư viện chuẩn).

Cách dùng: python3 sysinfo.py [-b] [-n] [-h]
  -b  đo nhanh tốc độ CPU và ghi đĩa (mất vài giây)
  -n  kiểm tra internet và IP public (cần mạng)
  -h  xem trợ giúp
"""
import os
import re
import sys
import time

PROC = os.environ.get("PROC", "/proc")
USAGE = (
    "Cách dùng: python3 sysinfo.py [-b] [-n]\n"
    "  -b  đo nhanh tốc độ CPU và ghi đĩa\n"
    "  -n  kiểm tra internet và IP public"
)

# Màu: chỉ bật khi chạy trực tiếp trên terminal
COLOR = sys.stdout.isatty() and os.environ.get("TERM", "dumb") != "dumb"
BOLD, GREEN, YELLOW, RED, CYAN = "1", "32", "33", "31", "1;36"


def paint(code, text):
    return f"\033[{code}m{text}\033[0m" if COLOR else str(text)


def section(title):
    print("\n" + paint(CYAN, f"== {title} =="))


def row(label, value):
    print(f"  {label:<10} {value}")


def read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def which(cmd):
    for d in os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin").split(":"):
        p = os.path.join(d, cmd)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def run(cmd, timeout=20):
    import subprocess  # import muộn cho khởi động nhanh hơn

    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=timeout)
        return r.stdout.strip()
    except Exception:
        return ""


def hr(kb):
    """Đổi KB sang chuỗi dễ đọc (KB/MB/GB)."""
    if kb >= 1048576:
        return f"{kb / 1048576:.2f} GB"
    if kb >= 1024:
        return f"{kb / 1024:.0f} MB"
    return f"{kb:.0f} KB"


def bar(p):
    n = max(0, min(10, int(p / 10 + 0.5)))
    return "[" + "#" * n + "-" * (10 - n) + "]"


def usage(used, total):
    """'đã dùng / tổng  [####------] 40%' (đơn vị KB), tô màu theo mức dùng."""
    p = max(0.0, used * 100 / total)
    code = RED if p >= 85 else YELLOW if p >= 60 else GREEN
    return f"{hr(used)} / {hr(total)}  " + paint(code, f"{bar(p)} {int(p)}%")


def bits_of(machine):
    if machine in ("x86_64", "amd64", "aarch64", "arm64"):
        return "64-bit"
    if machine.startswith(("i386", "i486", "i586", "i686", "x86", "arm")):
        return "32-bit"
    return "?"


def uptime_text():
    parts = read(f"{PROC}/uptime").split()
    try:
        s = int(float(parts[0]))
    except (IndexError, ValueError):
        return run(["uptime"]) or "?"
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    if d:
        return f"{d} ngày {h} giờ {m} phút"
    if h:
        return f"{h} giờ {m} phút"
    return f"{m} phút"


def show_system():
    section("Hệ thống")
    name = "không rõ"
    for line in read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            name = line.split("=", 1)[1].strip().strip('"')
            break
    u = os.uname()
    bits = bits_of(u.machine)
    host = read(f"{PROC}/sys/kernel/hostname").strip() or u.nodename
    row("OS", name)
    row("Kernel", f"{u.sysname} {u.release}")
    row("Arch", f"{u.machine} ({bits})")
    row("Hostname", host or "?")
    row("Uptime", uptime_text())
    load = read(f"{PROC}/loadavg").split()[:3]
    if load:
        row("Load", " ".join(load) + "  (1/5/15 phút)")
    return bits


def show_cpu():
    section("CPU")
    text = read(f"{PROC}/cpuinfo")
    if not text:
        row("CPU", f"không đọc được {PROC}/cpuinfo")
        return
    model = vendor = ""
    flags = []
    cores = 0
    for line in text.splitlines():
        key, _, val = line.partition(":")
        key, val = key.strip(), val.strip()
        if key == "processor":
            cores += 1
        elif key in ("model name", "Hardware") and not model:
            model = val
        elif key == "vendor_id" and not vendor:
            vendor = val
        elif key == "flags" and not flags:
            flags = val.split()
    row("Model", model or vendor or "không rõ")
    row("Cores", cores or "?")
    if not flags:
        row("SIMD", "không đọc được flags")
        return
    parts = []
    for name in ("sse2", "ssse3", "sse4_1", "sse4_2", "avx"):
        ok = name in flags
        parts.append(f"{name}=" + paint(GREEN if ok else RED, "có" if ok else "không"))
    row("SIMD", "  ".join(parts))
    if "sse2" not in flags:
        print("  " + paint(YELLOW, "! Thiếu SSE2: Node.js bản mới có thể báo Illegal instruction"))


def show_ram():
    section("RAM")
    info = {}
    for line in read(f"{PROC}/meminfo").splitlines():
        k, _, v = line.partition(":")
        p = v.split()
        if p and p[0].isdigit():
            info[k.strip()] = int(p[0])
    total = info.get("MemTotal", 0)
    if not total:
        row("RAM", f"không đọc được {PROC}/meminfo")
        return
    avail = info.get("MemAvailable")
    if avail is None:
        avail = info.get("MemFree", 0) + info.get("Buffers", 0) + info.get("Cached", 0)
    row("RAM", usage(total - avail, total))
    row("Avail", hr(avail))
    swap = info.get("SwapTotal", 0)
    if swap > 0:
        row("Swap", f"{hr(swap - info.get('SwapFree', 0))} / {hr(swap)}")
    else:
        row("Swap", "không có")


def show_disk():
    section("Lưu trữ")
    try:
        st = os.statvfs("/")
    except OSError:
        row("Disk", "không đọc được (statvfs)")
        return
    unit = st.f_frsize or st.f_bsize
    total = st.f_blocks * unit / 1024
    used = (st.f_blocks - st.f_bfree) * unit / 1024
    avail = st.f_bavail * unit / 1024
    if total <= 0:
        row("Disk", "không đọc được (statvfs)")
        return
    row("Disk", usage(used, total))
    row("Avail", f"{hr(avail)}  (/)")


def local_ips():
    ips = []
    try:
        import socket

        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1)
        s.connect(("8.8.8.8", 80))  # UDP: chỉ chọn route, không gửi gói tin nào
        ip = s.getsockname()[0]
        s.close()
        if ip and ip != "0.0.0.0":
            ips.append(ip)
    except Exception:
        pass
    if not ips:
        for cmd in (["ip", "-4", "-o", "addr", "show"], ["ifconfig"]):
            if which(cmd[0]):
                for line in run(cmd).splitlines():
                    m = re.search(r"inet\s+(?:addr:)?(\d+\.\d+\.\d+\.\d+)", line)
                    if m and not m.group(1).startswith("127."):
                        ips.append(m.group(1))
            if ips:
                break
    return ips


def show_net(check):
    section("Mạng")
    ips = local_ips()
    row("IP local", ", ".join(ips) if ips else "không đọc được (iSH hạn chế lệnh mạng)")
    if not check:
        row("Internet", "bỏ qua (thêm -n để kiểm tra)")
        return
    import urllib.request

    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen("http://api.ipify.org", timeout=6) as r:
            pub = r.read(64).decode("ascii", "replace").strip()
    except Exception:
        pub = ""
    dt = time.perf_counter() - t0
    if pub and all(ch in "0123456789." for ch in pub):
        row("Internet", paint(GREEN, "có kết nối") + f" ({dt:.2f} giây)")
        row("IP public", pub)
    else:
        row("Internet", paint(RED, "không kết nối được"))


def tool(name, *args):
    if not which(name):
        row(name, paint(YELLOW, "chưa cài"))
        return
    out = run([name, *args])
    row(name, paint(GREEN, out.splitlines()[0] if out else "đã cài"))


def show_tools():
    section("Công cụ")
    tool("node", "-v")
    if which("npm"):
        m = re.search(r'"version"\s*:\s*"([^"]+)"', read("/usr/lib/node_modules/npm/package.json"))
        ver = m.group(1) if m else (run(["npm", "-v"]).splitlines() or ["đã cài"])[0]
        row("npm", paint(GREEN, ver))
    else:
        row("npm", paint(YELLOW, "chưa cài"))
    row("python3", paint(GREEN, f"Python {sys.version.split()[0]}") + "  (đang chạy script này)")
    tool("git", "--version")
    tool("gcc", "-dumpversion")
    others = ("curl", "wget", "ssh", "vim", "bash", "make")
    have = [t for t in others if which(t)]
    miss = [t for t in others if t not in have]
    row("Installed", " ".join(have) or "-")
    row("Missing", " ".join(miss) or "-")
    if which("apk"):
        row("Packages", f"{len(run(['apk', 'info']).splitlines())} gói apk")


def show_terminal():
    section("Terminal")
    try:
        sz = os.get_terminal_size()
        size = f"{sz.columns} cột x {sz.lines} dòng"
    except (OSError, ValueError):
        size = "? cột x ? dòng"
    row("TERM", os.environ.get("TERM", "?"))
    row("Size", size)
    row("Shell", os.environ.get("SHELL", "sh"))
    row("Locale", os.environ.get("LANG", "chưa đặt"))


def show_bench():
    section("Đo nhanh")
    print("  Đang đo, chờ vài giây...")
    t0 = time.perf_counter()
    s = 0
    for i in range(500000):
        s += i * 2
    row("CPU", f"{time.perf_counter() - t0:.2f} giây cho 500.000 vòng lặp Python")

    import tempfile

    path = None
    try:
        fd, path = tempfile.mkstemp(prefix=".sysinfo_bench_")
        block = b"\0" * 65536
        t0 = time.perf_counter()
        with os.fdopen(fd, "wb") as f:
            for _ in range(64):  # 64 x 64 KB = 4 MB
                f.write(block)
            f.flush()
            os.fsync(f.fileno())
        dt = max(time.perf_counter() - t0, 0.01)
        row("Disk", f"{4 / dt:.1f} MB/s (ghi 4 MB)")
    except OSError as e:
        row("Disk", f"lỗi khi ghi thử: {e}")
    finally:
        if path and os.path.exists(path):
            os.remove(path)


def main(argv):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    do_bench = do_net = False
    for a in argv:
        if a == "-b":
            do_bench = True
        elif a == "-n":
            do_net = True
        elif a in ("-h", "--help"):
            print(USAGE)
            return 0
        else:
            print(f"Tùy chọn không hợp lệ: {a} (xem -h)", file=sys.stderr)
            return 1

    print(paint(BOLD, "iSH System Check") + "  " + time.strftime("%d/%m/%Y %H:%M:%S %Z"))
    bits = show_system()
    show_cpu()
    show_ram()
    show_disk()
    show_net(do_net)
    show_tools()
    show_terminal()
    if do_bench:
        show_bench()

    section("Ghi chú")
    dash = paint(YELLOW, "-")
    if bits == "32-bit":
        print(f"  {dash} CPU 32-bit: Claude Code và Codex CLI cần x64/ARM64 nên không chạy được.")
    print(f"  {dash} Đời iPhone và phiên bản iOS thường không đọc được từ trong iSH.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
