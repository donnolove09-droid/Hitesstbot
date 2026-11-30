#!/usr/bin/env python3
"""
telegram_bot.py — Telegram control cho Free Fire spam bot
Lệnh:
  /qdonenlite <team_code>  → Chạy hi.py spam lấp đầy slot (code 7 số)
  /stop [code]             → Dừng job (của bạn hoặc theo code)
  /status                  → Xem job đang chạy
  /acc                     → Số account hiện có
  /gen on|off              → Bật/tắt gen.py (tạo account)
  /start                   → Hướng dẫn
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from typing import Optional

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AC_FILE = os.path.join(BASE_DIR, os.environ.get("AC_FILE", "ac.json"))
HI_SCRIPT = os.path.join(BASE_DIR, "hi.py")
GEN_SCRIPT = os.path.join(BASE_DIR, "gen.py")

# ============ CONFIG ============
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()

# Chỉ cho phép các user_id này. Để trống = ai cũng dùng được.
# Lấy user_id: nhắn @userinfobot
ALLOWED_USERS: set = set()
# Ví dụ: ALLOWED_USERS = {123456789, 987654321}

MAX_CONCURRENT_JOBS = 3
JOB_TIMEOUT_MINUTES = 60  # Tự dừng job sau X phút (0 = không giới hạn)


class Job:
    def __init__(self, chat_id: int, user_id: int, team_code: str, proc: subprocess.Popen):
        self.chat_id = chat_id
        self.user_id = user_id
        self.team_code = team_code
        self.proc = proc
        self.started = datetime.now()


class JobManager:
    def __init__(self):
        self.jobs = {}  # key = f"{chat_id}:{code}"
        self.gen_proc = None
        self.lock = asyncio.Lock()

    def _key(self, chat_id: int, code: str) -> str:
        return f"{chat_id}:{code}"

    async def _cleanup_dead(self):
        dead = [k for k, j in self.jobs.items() if j.proc.poll() is not None]
        for k in dead:
            self.jobs.pop(k, None)

    def _kill_proc(self, proc: subprocess.Popen):
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    async def start_job(self, chat_id: int, user_id: int, team_code: str):
        async with self.lock:
            await self._cleanup_dead()

            running = [j for j in self.jobs.values() if j.proc.poll() is None]
            if len(running) >= MAX_CONCURRENT_JOBS:
                return False, f"Đã có {len(running)} job đang chạy (tối đa {MAX_CONCURRENT_JOBS}). Dùng /stop trước."

            key = self._key(chat_id, team_code)
            if key in self.jobs and self.jobs[key].proc.poll() is None:
                return False, f"Bạn đang chạy code `{team_code}` rồi. Dùng /stop {team_code}"

            user_jobs = [j for j in running if j.user_id == user_id]
            if len(user_jobs) >= 2:
                return False, "Bạn đang chạy quá nhiều job. Dùng /stop trước."

            env = os.environ.copy()
            env.update({
                "PYTHONUNBUFFERED": "1",
                "PYTHONUTF8": "1",
                "NO_CLEAR": "1",
                "TERM": "dumb",
            })

            try:
                proc = subprocess.Popen(
                    [sys.executable, "-u", HI_SCRIPT, team_code],
                    cwd=BASE_DIR,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                )
            except Exception as e:
                return False, f"Không start được process: {e}"

            self.jobs[key] = Job(chat_id, user_id, team_code, proc)
            return True, f"Đã bắt đầu spam code `{team_code}` (pid={proc.pid})"

    async def stop_job(self, chat_id: int, team_code: Optional[str] = None):
        async with self.lock:
            await self._cleanup_dead()

            to_stop = []
            if team_code:
                key = self._key(chat_id, team_code)
                if key in self.jobs:
                    to_stop.append(self.jobs[key])
            else:
                to_stop = [j for j in self.jobs.values() if j.chat_id == chat_id]

            if not to_stop:
                return "Không tìm thấy job nào để dừng."

            stopped = []
            for job in to_stop:
                key = self._key(job.chat_id, job.team_code)
                self.jobs.pop(key, None)
                self._kill_proc(job.proc)
                stopped.append(job.team_code)

            return "Đã dừng: " + ", ".join(f"`{c}`" for c in stopped)

    async def status(self, chat_id: int) -> str:
        async with self.lock:
            await self._cleanup_dead()
            gen_alive = self.gen_proc is not None and self.gen_proc.poll() is None
            gen_status = "🟢 đang chạy" if gen_alive else "🔴 tắt"

            if not self.jobs:
                return f"Không có job spam nào đang chạy.\nGen account: {gen_status}"

            lines = ["📊 *Job đang chạy:*"]
            for j in self.jobs.values():
                alive = "🟢" if j.proc.poll() is None else "🔴"
                mins = int((datetime.now() - j.started).total_seconds() // 60)
                owner = "bạn" if j.chat_id == chat_id else f"user {j.user_id}"
                lines.append(f"{alive} `{j.team_code}` — {owner} — {mins} phút")

            lines.append(f"\nGen account: {gen_status}")
            return "\n".join(lines)

    async def start_gen(self):
        async with self.lock:
            if self.gen_proc and self.gen_proc.poll() is None:
                return False, "Gen đang chạy rồi."

            env = os.environ.copy()
            env.update({"PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", "NO_CLEAR": "1"})

            try:
                self.gen_proc = subprocess.Popen(
                    [sys.executable, "-u", GEN_SCRIPT],
                    cwd=BASE_DIR,
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True, f"Đã bật gen.py (pid={self.gen_proc.pid})"
            except Exception as e:
                return False, f"Lỗi start gen: {e}"

    async def stop_gen(self):
        async with self.lock:
            if not self.gen_proc or self.gen_proc.poll() is not None:
                self.gen_proc = None
                return "Gen đang không chạy."
            self._kill_proc(self.gen_proc)
            self.gen_proc = None
            return "Đã tắt gen.py."

    async def auto_timeout_checker(self, app: Application):
        while True:
            await asyncio.sleep(60)
            if JOB_TIMEOUT_MINUTES <= 0:
                continue
            async with self.lock:
                now = datetime.now()
                to_kill = []
                for job in list(self.jobs.values()):
                    if job.proc.poll() is not None:
                        continue
                    mins = (now - job.started).total_seconds() / 60
                    if mins >= JOB_TIMEOUT_MINUTES:
                        to_kill.append(job)
                for job in to_kill:
                    key = self._key(job.chat_id, job.team_code)
                    self.jobs.pop(key, None)
                    self._kill_proc(job.proc)
                    try:
                        await app.bot.send_message(
                            job.chat_id,
                            f"⏰ Job `{job.team_code}` đã chạy {JOB_TIMEOUT_MINUTES} phút → tự dừng.",
                            parse_mode=ParseMode.MARKDOWN,
                        )
                    except Exception:
                        pass


job_manager = JobManager()


def is_allowed(user_id: int) -> bool:
    if not ALLOWED_USERS:
        return True
    return user_id in ALLOWED_USERS


def count_accounts() -> int:
    try:
        if not os.path.exists(AC_FILE):
            return 0
        with open(AC_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return len(data) if isinstance(data, dict) else 0
    except Exception:
        return 0


# ============ HANDLERS ============
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền dùng bot này.")
        return

    text = (
        "🔥 *Free Fire Spam Bot*\n\n"
        "*Lệnh chính:*\n"
        "`/qdonenlite <code>` — Spam lấp đầy slot (code 7 số)\n"
        "`/stop` — Dừng tất cả job của bạn\n"
        "`/stop <code>` — Dừng job theo code\n"
        "`/status` — Xem job đang chạy\n"
        "`/acc` — Số account hiện có\n"
        "`/gen on` — Bật tạo account\n"
        "`/gen off` — Tắt tạo account\n\n"
        "Ví dụ:\n"
        "`/qdonenlite 1234567`"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def qdonenlite_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat_id = update.effective_chat.id

    if not is_allowed(user.id):
        await update.message.reply_text("❌ Bạn không có quyền dùng bot này.")
        return

    if not context.args:
        await update.message.reply_text(
            "Cú pháp: `/qdonenlite <team_code>`\nVí dụ: `/qdonenlite 1234567`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    team_code = context.args[0].strip()
    if not team_code.isdigit() or len(team_code) != 7:
        await update.message.reply_text("❌ Team code phải là *7 chữ số*.", parse_mode=ParseMode.MARKDOWN)
        return

    n_acc = count_accounts()
    warning = ""
    if n_acc < 8:
        warning = f"\n⚠️ Chỉ còn *{n_acc}* account. Nên `/gen on` trước."

    ok, msg = await job_manager.start_job(chat_id, user.id, team_code)
    if ok:
        await update.message.reply_text(
            f"✅ {msg}\n"
            f"📦 Account: *{n_acc}*{warning}\n"
            f"Dùng `/stop {team_code}` để dừng.",
            parse_mode=ParseMode.MARKDOWN,
        )
    else:
        await update.message.reply_text(f"❌ {msg}", parse_mode=ParseMode.MARKDOWN)


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền dùng bot này.")
        return

    team_code = context.args[0].strip() if context.args else None
    if team_code and (not team_code.isdigit() or len(team_code) != 7):
        await update.message.reply_text("❌ Code không hợp lệ.")
        return

    msg = await job_manager.stop_job(update.effective_chat.id, team_code)
    await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền dùng bot này.")
        return

    msg = await job_manager.status(update.effective_chat.id)
    await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)


async def acc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền dùng bot này.")
        return

    n = count_accounts()
    await update.message.reply_text(f"📦 Hiện có *{n}* account trong `ac.json`.", parse_mode=ParseMode.MARKDOWN)


async def gen_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền dùng bot này.")
        return

    if not context.args:
        await update.message.reply_text(
            "Cú pháp:\n`/gen on` — Bật tạo account\n`/gen off` — Tắt tạo account",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    action = context.args[0].lower().strip()
    if action in ("on", "start", "1", "bật"):
        ok, msg = await job_manager.start_gen()
        icon = "✅" if ok else "⚠️"
        await update.message.reply_text(f"{icon} {msg}", parse_mode=ParseMode.MARKDOWN)
    elif action in ("off", "stop", "0", "tắt"):
        msg = await job_manager.stop_gen()
        await update.message.reply_text(f"🛑 {msg}", parse_mode=ParseMode.MARKDOWN)
    else:
        await update.message.reply_text("Chỉ nhận `on` hoặc `off`.")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    print(f"[TG ERROR] {context.error}", flush=True)


async def post_init(app: Application):
    asyncio.create_task(job_manager.auto_timeout_checker(app))
    print("[TG] Bot ready.", flush=True)


def main():
    if not BOT_TOKEN:
        print("=" * 55)
        print("  CHƯA CÓ TELEGRAM_BOT_TOKEN")
        print("  1. Tạo bot với @BotFather → lấy token")
        print("  2. Set env: TELEGRAM_BOT_TOKEN=123456:ABC...")
        print("     hoặc sửa trực tiếp BOT_TOKEN trong file này")
        print("=" * 55)
        sys.exit(1)

    print(f"[TG] Starting... token=...{BOT_TOKEN[-8:]}", flush=True)
    print(f"[TG] Allowed users: {ALLOWED_USERS or 'ALL'}", flush=True)
    print(f"[TG] Max concurrent jobs: {MAX_CONCURRENT_JOBS}", flush=True)

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", start_cmd))
    app.add_handler(CommandHandler("qdonenlite", qdonenlite_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("acc", acc_cmd))
    app.add_handler(CommandHandler("gen", gen_cmd))
    app.add_error_handler(error_handler)

    print("[TG] Polling...", flush=True)
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
