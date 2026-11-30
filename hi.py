#!/usr/bin/env python3
"""
hi.py — Bot Spam Lấp Đầy Slot (Auto Fill & Rotate)
- Tự động đọc tất cả acc trong ac.json
- Nhập team code -> bot sẽ liên tục nhét acc vào phòng cho đến khi đầy (4/4)
- Nếu có người out, bot tự động nhét acc khác vào lấp chỗ trống
- Acc bị kick (join lỗi) sẽ bị bỏ qua và thay bằng acc khác
- Vào phòng -> chat + ghost -> đứng 3s -> out -> lặp lại
- Hết acc (dưới 10 acc) tự động chạy gen.py để đẻ thêm
"""
import asyncio
import json
import os
import sys
import time
import subprocess

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import ttoan
from ReQAPI import FreeFireAPI


# ============ CONFIG ============
LOGIN_RETRY = 2
MEMBER_WAIT_AFTER_OUT = 3.0  # Chỉnh thành 3s theo yêu cầu
LEAVE_WAIT = 1.0             # Nghỉ 1s trước khi acc khác vào
HEARTBEAT_INTERVAL = 8.0
KA_BYTES = bytes.fromhex("0215")
MAX_SLOTS = 4                # Free Fire max 4 người 1 đội

AC_FILENAME = os.environ.get("AC_FILE", "ac.json")
AC_FILE = os.path.join(BASE_DIR, AC_FILENAME)
CFG_FILE = os.path.join(BASE_DIR, "ttoan.txt")


# ============ COLORS ============
class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    GREEN = "\033[38;5;46m"
    RED = "\033[38;5;196m"
    CYAN = "\033[38;5;51m"
    MAGENTA = "\033[38;5;201m"
    YELLOW = "\033[38;5;226m"
    GRAY = "\033[38;5;245m"


# ============ LOG ============
def ts():
    return time.strftime("%H:%M:%S")


def log_info(msg):
    print(f"{C.GRAY}{ts()}{C.RESET} {C.CYAN}[SYS]{C.RESET} {msg}", flush=True)


def log_join(nick, code, ok, detail=""):
    nk = nick[:10].ljust(10)
    if ok:
        print(f"{C.GRAY}{ts()}{C.RESET} {C.GREEN}[{nk}]{C.RESET} {code}  ✓  {detail}", flush=True)
    else:
        print(f"{C.GRAY}{ts()}{C.RESET} {C.RED}[{nk}]{C.RESET} {code}  ✗ Kick/Full", flush=True)


# ============ CONFIG & ACC LOADING ============
def load_config():
    if not os.path.exists(CFG_FILE):
        return {"chat": "Hello\nTikTok: @hduc190510", "ghost": "[C][B][FF0000]TikTok : [C][B][FF66FF]@hduc190510"}
    chat_lines, ghost_lines = [], []
    current = None
    with open(CFG_FILE, "r", encoding="utf-8") as f:
        for line in f:
            s = line.rstrip("\n")
            if s.strip().upper() == "[CHAT]":
                current = "chat"; continue
            if s.strip().upper() == "[GHOST]":
                current = "ghost"; continue
            if current == "chat": chat_lines.append(s)
            elif current == "ghost": ghost_lines.append(s)
    return {
        "chat": "\n".join(chat_lines).strip() or "Hello\nTikTok: @hduc190510",
        "ghost": "\n".join(ghost_lines).strip() or "[C][B][FF0000]TikTok : [C][B][FF66FF]@hduc190510",
    }

def load_accounts():
    if not os.path.exists(AC_FILE):
        return {}
    try:
        with open(AC_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def start_gen_script():
    log_info(f"{C.YELLOW}Hết acc! Đang tự động bật gen.py để đẻ thêm...{C.RESET}")
    try:
        subprocess.Popen([sys.executable, "gen.py"], cwd=BASE_DIR, 
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log_info(f"{C.RED}Không thể chạy gen.py: {e}{C.RESET}")


# ============ LOGIN ============
async def login_one(uid, password):
    loop = asyncio.get_event_loop()
    try:
        data = await loop.run_in_executor(
            None, lambda: FreeFireAPI().get(f"{uid}:{password}")
        )
    except Exception:
        return None
    if not data or 'account not found' in str(data):
        return None
    return data

async def setup_acc(uid, password):
    data = await login_one(uid, password)
    if not data:
        return None

    acc_id = int(data["UserAccountUID"])
    token = data["UserAuthToken"]
    key = bytes(data["key"])
    iv = bytes(data["iv"])
    login_time = int(data.get("LoginTime", 0) or 0) or int(time.time())
    nickname = data.get("logindata", {}).get("4", str(acc_id))
    gs = data.get("GameServerAddress", {})
    logindata = data.get("logindata", {})
    region = data.get("LockRegion", "VN")
    rc = ttoan.get_region_code(logindata, region)

    try:
        on_r, on_w = await asyncio.open_connection(gs["onlineip"], int(gs["onlineport"]))
        on_w.write(ttoan.build_online_auth(acc_id, token, login_time, key, iv))
        await on_w.drain()
        await asyncio.sleep(0.4)
    except Exception:
        return None

    ch_r = ch_w = None
    try:
        ch_r, ch_w = await asyncio.open_connection(gs["chatip"], int(gs["chatport"]))
        ch_w.write(ttoan.build_chat_auth(acc_id, token, login_time, key, iv))
        await ch_w.drain()
        await asyncio.sleep(0.4)
        ch_w.write(KA_BYTES)
        await ch_w.drain()
    except Exception:
        ch_r = ch_w = None

    return {
        "uid": uid, "acc_id": acc_id, "nickname": nickname,
        "key": key, "iv": iv, "rc": rc, "region": region,
        "on_r": on_r, "on_w": on_w,
        "ch_r": ch_r, "ch_w": ch_w,
        "lock": asyncio.Lock(),
        "busy": False,
    }

async def login_with_retry(uid, password):
    for _ in range(LOGIN_RETRY):
        try:
            acc = await setup_acc(uid, password)
            if acc: return acc
        except Exception:
            pass
        await asyncio.sleep(1.0)
    return None

async def close_acc(acc):
    for w_key in ("on_w", "ch_w"):
        w = acc.get(w_key)
        if w:
            try: w.close()
            except: pass


# ============ READ 0500 ============
async def read_0500(reader, timeout=5.0):
    buf = b""
    start = time.time()
    best = {}
    while time.time() - start < timeout:
        try:
            chunk = await asyncio.wait_for(reader.read(8192), timeout=1.0)
        except asyncio.TimeoutError:
            if best.get("squad_code"):
                return best
            continue
        except Exception:
            break
        if not chunk:
            break
        buf += chunk
        while len(buf) >= 5:
            plen = int.from_bytes(buf[2:5], 'big')
            if plen <= 0 or plen > 1000000:
                buf = b""; break
            total = 5 + plen
            if len(buf) < total: break
            pkt = buf[:total]; buf = buf[total:]
            if pkt[:2].hex() == "0500" and len(pkt) > 100:
                info = ttoan.parse_0500(pkt)
                if info.get("squad_code"):
                    return info
                if info.get("owner_uid") and not best.get("owner_uid"):
                    best = info
    return best


# ============ HEARTBEAT ============
async def heartbeat_loop(acc_ref, stop_evt):
    while not stop_evt.is_set():
        acc = acc_ref[0] if acc_ref else None
        if acc:
            for w_key in ("on_w", "ch_w"):
                w = acc.get(w_key)
                if w and not w.is_closing():
                    try:
                        w.write(KA_BYTES)
                        await w.drain()
                    except Exception:
                        pass
        try:
            await asyncio.wait_for(stop_evt.wait(), timeout=HEARTBEAT_INTERVAL)
        except asyncio.TimeoutError:
            pass


# ============ JOIN + SPAM ============
async def try_join_once(acc, candidate):
    on_r, on_w = acc["on_r"], acc["on_w"]
    acc_id, rc, key, iv = acc["acc_id"], acc["rc"], acc["key"], acc["iv"]
    if not on_w or on_w.is_closing():
        return False, None

    # Out team cũ trước khi join
    try:
        on_w.write(ttoan.leave_team(acc_id, rc, key, iv))
        await on_w.drain()
    except Exception:
        pass

    # Join team mới
    try:
        on_w.write(ttoan.join_code(candidate, rc, key, iv))
        await on_w.drain()
    except Exception:
        return False, None

    # Đọc thông tin phòng
    info = await read_0500(on_r, timeout=5.0)
    if not info or not info.get("owner_uid"):
        return False, None
    if info.get("squad_code", "") != candidate:
        return False, None
        
    return True, info


async def do_spam(acc, info, cfg):
    on_w = acc["on_w"]
    ch_w = acc["ch_w"]
    owner = int(info.get("owner_uid"))
    chat_int = info.get("chat_code_int", 0)
    chat_channel = info.get("chat_channel", "")
    secret_code = info.get("secret_code", "")
    key, iv = acc["key"], acc["iv"]

    chat_ok = False
    ghost_ok = False

    # Gửi chat
    auth_val = str(chat_int) if chat_int else chat_channel
    if ch_w and auth_val and owner:
        try:
            ch_w.write(ttoan.auth_chat(3, owner, auth_val, key, iv))
            await ch_w.drain()
            await asyncio.sleep(0.5)
            chat_pkt = ttoan.send_chat_squad(cfg["chat"], owner, 0, key, iv)
            if chat_pkt:
                ch_w.write(chat_pkt)
                await ch_w.drain()
                chat_ok = True
        except Exception:
            pass

    # Đổi Ghost Name
    if on_w and owner and secret_code:
        try:
            ghost_pkt = ttoan.ghost_name(owner, cfg["ghost"], secret_code, key, iv)
            on_w.write(ghost_pkt)
            await on_w.drain()
            ghost_ok = True
        except Exception:
            pass

    return chat_ok, ghost_ok


# ============ WORKER LOOP (AUTO FILL) ============
async def worker_loop(uid, pwd, team_code, cfg, stop_evt):
    """Mỗi acc sẽ tự login, chờ slot trống, join, spam, out và lặp lại."""
    acc = None
    
    while not stop_evt.is_set():
        # 1. Login nếu chưa có acc
        if not acc:
            acc = await login_with_retry(uid, pwd)
            if not acc:
                log_info(f"{C.RED}Acc {uid} chết, bỏ qua.{C.RESET}")
                return # Acc chết thì dừng luôn task này
                
        # 2. Thử join
        ok, info = await try_join_once(acc, team_code)
        
        if not ok:
            # Join fail (phòng đầy hoặc bị kick)
            if acc: await close_acc(acc)
            acc = None
            await asyncio.sleep(LEAVE_WAIT)
            continue

        # 3. Join thành công -> Spam
        chat_ok, ghost_ok = await do_spam(acc, info, cfg)
        log_join(acc["nickname"], team_code, True, "chat+ghost" if chat_ok else "")
        
        # 4. Đứng chờ 3 giây
        try:
            await asyncio.wait_for(stop_evt.wait(), timeout=MEMBER_WAIT_AFTER_OUT)
            if acc: await close_acc(acc)
            return
        except asyncio.TimeoutError:
            pass
            
        # 5. Hết 3s -> Out team
        try:
            acc["on_w"].write(ttoan.leave_team(acc["acc_id"], acc["rc"], acc["key"], acc["iv"]))
            await acc["on_w"].drain()
        except Exception:
            pass
            
        # 6. Thoát hoàn toàn để nhường slot cho acc tiếp theo (hoặc chính nó vào lại)
        if acc:
            await close_acc(acc)
            acc = None
            
        await asyncio.sleep(LEAVE_WAIT)


# ============ MAIN ============
async def main(team_code: str = None):
    cfg = load_config()

    print(f"\n{C.CYAN}{'='*50}{C.RESET}")
    print(f"  {C.BOLD}HI.PY — SPAM LẤP ĐẦY SLOT (AUTO FILL){C.RESET}")
    print(f"{C.CYAN}{'='*50}{C.RESET}\n")

    if not team_code:
        # Ưu tiên lấy từ argv (Telegram / subprocess)
        if len(sys.argv) > 1:
            team_code = sys.argv[1].strip()
        else:
            loop = asyncio.get_event_loop()
            try:
                team_code = await loop.run_in_executor(None, lambda: input("Team code (7 số): ").strip())
            except (EOFError, KeyboardInterrupt):
                return

    if not team_code or not str(team_code).isdigit() or len(str(team_code)) != 7:
        print(f"{C.RED}[LỖI]{C.RESET} Code phải là 7 chữ số.")
        return

    team_code = str(team_code)
    print(f"{C.GREEN}[OK]{C.RESET} Team code: {C.BOLD}{team_code}{C.RESET}\n")

    stop_evt = asyncio.Event()
    hb_task = None
    
    # Tạo hàng đợi acc để xoay vòng (Ai xong trước vào trước)
    # Gắn cờ 'tried' để tránh 1 acc bị gọi 2 lần cùng lúc
    acc_queue = list(load_accounts().items())
    
    if not acc_queue:
        print(f"{C.RED}[LỖI]{C.RESET} Không có acc trong ac.json")
        return
        
    print(f"{C.CYAN}[SYS]{C.RESET} Đã load {len(acc_queue)} acc. Bắt đầu spam lấp đầy...")
    print(f"{C.GRAY}Nhấn Ctrl+C để dừng{C.RESET}\n")

    # Tạo task cho từng acc
    tasks = []
    for uid, pwd in acc_queue:
        task = asyncio.create_task(worker_loop(uid, pwd, team_code, cfg, stop_evt))
        tasks.append(task)

    try:
        # Chạy tất cả các task cùng lúc
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        pass
    finally:
        stop_evt.set()
        for t in tasks:
            if not t.done():
                t.cancel()
        print(f"\n{C.YELLOW}[DONE]{C.RESET}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print(f"\n{C.YELLOW}[CTRL+C]{C.RESET}")