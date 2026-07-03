# Remaining Implementation — Tasks 11-16

**Current Status:** Tasks 1-10 complete (62.5% done)
**Remaining:** Handlers, Admin, Docker, Activity integration, Broadcast

---

## Task 11: Bot Handlers + User Panel

### bot/middleware.py
```python
"""Fix #7: last_active 5min guard"""
async def update_last_active_middleware(update: Update, context):
    if not update.effective_user:
        return
    user_id = update.effective_user.id
    user = await get_or_create_user(user_id, update.effective_user.username)
    
    # Fix #7: Only write if > 5min stale
    if user.get("last_active"):
        from datetime import datetime
        last = datetime.fromisoformat(user["last_active"])
        now = datetime.utcnow()
        if (now - last).seconds < 300:
            return
    
    await update_last_active(user_id, datetime.utcnow())
```

### bot/handlers/file_handler.py
**Full orchestration with Fixes #3 and #4:**

```python
async def handle_file(update: Update, context):
    # 1. Get file info, early size check
    # 2. Download to temp dir
    # 3. Security gate: validate_file_mime (raises SecurityError)
    # 4. If ZIP: validate_zip_file + safe_extract_zip
    # 5. Hash: file_hash = hash_file(path)
    # 6. Cache check: cached = await get_history_by_hash(user_id, file_hash)
    #    if cached: format + send + await increment_daily_count() + log_activity + return
    # 7. user = await get_or_create_user(...)
    # 8. allowed, reason = await check_and_reserve(user, file_size, config)
    #    if not allowed: edit message + cleanup + return
    # 9. Create job_id, register_job, start progress poller
    # 10. credits_reserved = (user['premium_type'] == 'credits')
    # 11. try:
    #        Select pipeline_fn based on detected_mime
    #        result = await run_in_executor(pipeline_fn, path, config.to_worker_dict(), job_id, shared_state)
    #     except JobTimeoutError:  # Fix #4
    #        await progress_msg.update('⏱ Timed out...')
    #        if credits_reserved: await refund_credit(user_id)
    #        await log_activity(user_id, 'error', 'job_timeout')
    #        return
    #     except Exception as e:
    #        if credits_reserved: await refund_credit(user_id)
    #        await log_activity(user_id, 'error', str(e)[:200])
    #        return
    #     finally:  # Fix #3
    #        progress_msg.stop_poller()
    #        unregister_job(user_id)
    #        del shared_state[job_id]
    #        cleanup temp files
    # 12. messages = format_result(result)
    # 13. Send each message
    # 14. Send inline keyboard: 📨 Sections | 📄 TXT | 🗂 JSON | 📦 All
    # 15. await save_history(user_id, file_hash, ...)
    # 16. await log_activity(user_id, 'file_processed', ...)
```

### bot/handlers/command_handler.py
```python
# /start: Welcome + feature list
# /help: Commands
# /language <code>: Update language preference
# /me: Show premium_type, daily_count or credits_remaining, total files, last_active
# /history: Last 10 with inline "View" buttons (callback queries)
# /deletehistory: Confirm keyboard -> delete_user_history
# /formats: Inline keyboard to choose default
# /cancel: cancel_job(user_id, shared_state)
# /unsubscribe_promos: set_promo_opt_out(True)
```

### bot/handlers/premium_handler.py
```python
async def redeem_command(update, context):
    # /redeem <code>
    # Extract code from args
    # success = await manager.redeem_code(plaintext, user_id)
    # Reply with success or error message
```

---

## Task 12: Admin Panel

### bot/handlers/admin_handler.py
**All commands check `if user_id not in config.ADMIN_IDS: log + return`**

```python
# /admin: Dashboard (get_stats + shared_state length)
# /addpremium <user_id> [days]: grant_premium
# /revokepremium: revoke_user_premium
# /grantlifetime: grant_lifetime_premium
# /revokelifetime: revoke_user_premium (reverts to free)
# /addcredits <user_id> <n>: add_user_credits
# /setpremiumtype <user_id> <type>: set_user_premium_type
# /gencode [n]: generate_codes, format as code block
# /broadcast <segment> <message>: confirm -> get_users_by_segment -> send with asyncio.sleep(0.05)
# /userstats <user_id>: Show user + last 5 history
# /setlimit <user_id> <n>: Store override in context or DB custom column
# /maintenance <on|off>: Write flag to data/maintenance.txt, file_handler checks os.path.exists
# /activity [type] [user_id] [days]: get_activity_log paginated with inline prev/next
# /subscribe <action_type>: subscribe_admin
# /unsubscribe <action_type>: unsubscribe_admin
```

### bot/utils/logger.py extension
**Debounced admin error alerter:**

```python
_admin_alert_times: dict = {}  # (error_type, msg[:50]) -> last_sent_timestamp

async def send_admin_alert(bot, admin_ids, error_type, message):
    from datetime import datetime
    key = (error_type, message[:50])
    now = datetime.utcnow()
    
    if key in _admin_alert_times:
        elapsed = (now - _admin_alert_times[key]).seconds
        if elapsed < 300:  # 5 min debounce
            return
    
    _admin_alert_times[key] = now
    
    for admin_id in admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"🚨 *Error Alert*\n\n`{error_type}`\n\n{message[:500]}",
                parse_mode="Markdown"
            )
        except Exception:
            pass
```

Install in PTB error handler + sys.excepthook.

---

## Task 13: Docker + Webhook Mode

### Dockerfile
```dockerfile
FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    tesseract-ocr \
    tesseract-ocr-ara \
    tesseract-ocr-eng \
    libmagic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download EasyOCR models at build time (Fix: no runtime download)
RUN python -c "import easyocr; easyocr.Reader(['ar','en'], gpu=False)"

COPY . .

EXPOSE 8080

CMD ["python", "-m", "bot.main"]
```

### docker-compose.yml
```yaml
version: '3.8'
services:
  bot:
    build: .
    env_file: .env
    ports:
      - "8080:8080"
    volumes:
      - ./data:/app/data
      - ./logs:/app/logs
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 30s
      timeout: 10s
      retries: 3
```

### README.md additions
- Local setup: .env config, `docker-compose up`
- Railway/Render deploy: env vars, WEBHOOK_MODE=true
- Webhook vs polling explanation
- Local Bot API server optional for > 20MB files

---

## Task 14: Lifetime + Credits System

**Already complete in Tasks 2, 10:**
- DB schema ready (premium_type, credits_remaining)
- atomic_decrement_credits + refund_credit implemented
- checker.py has full 4-tier precedence
- manager.py has grant_lifetime, add_user_credits, set_user_premium_type

**Integration needed:**
- Admin commands in Task 12 call these functions
- /me shows correct status per tier

---

## Task 15: Activity Log + Notification Feed

**Already complete in Task 2:**
- activity_log table
- log_activity function
- get_activity_log with pagination
- admin_subscriptions table
- subscribe_admin / unsubscribe_admin / get_subscribers_for_event

**Integration needed:**
- Add `await log_activity(...)` calls to ALL write paths:
  - Task 3: security rejections (already done)
  - Task 5: cache hits (already done in file_handler spec)
  - Task 10: limit hits (already done in checker.py)
  - Task 11: file_processed, deletehistory (already in spec)
  - Task 12: admin actions (already done via log_admin_action)
  - Task 14: premium grants, credits (already done in manager.py)
- Notification dispatcher: after each log_activity, query get_subscribers_for_event, DM them with debounce

**Fix #6:** Already implemented — purge_old_activity_log with ACTIVITY_LOG_EXPIRY_DAYS config

---

## Task 16: Rich Broadcast + Scheduled Notifications

### Extend /broadcast in admin_handler.py
```python
# /broadcast <segment> <message> [--image <file_id>] [--button "Text:URL"]
# Segments: all, free_only, premium_only, inactive_7d, inactive_30d
# Filter: exclude promo_opt_out=TRUE unless is_service_message=TRUE
# Rate limit: asyncio.sleep(0.05) between users
```

### /schedule_broadcast
```python
# /schedule_broadcast <ISO_datetime> <segment> <message>
# Insert into scheduled_notifications with scheduled_for
```

### Background reaper (add to main.py)
```python
async def scheduled_broadcast_reaper():
    while True:
        await asyncio.sleep(60)
        due = await get_due_notifications()
        for notif in due:
            # Fix #5: Stamp BEFORE send loop
            await mark_notification_sent(notif["id"])
            users = await get_users_by_segment(notif["target_segment"])
            # Exclude promo_opt_out if not service message
            for user in users:
                if user["promo_opt_out"] and not notif["is_service_message"]:
                    continue
                await send_notification(user, notif)
                await asyncio.sleep(0.05)
```

**Fix #7:** Already in middleware.py spec (5min guard)

---

## CRITICAL: Update main.py

```python
from bot.db.database import initialize_db
from bot.utils.concurrency import initialize_pool, orphan_reaper_task, shutdown_pool
from bot.middleware import update_last_active_middleware

# In main():
await initialize_db(config.db_path)
initialize_pool(config)

app = _build_application(config)
app.add_handler(...all handlers from Tasks 11-12...)
app.post_update = update_last_active_middleware

# Start background tasks
asyncio.create_task(orphan_reaper_task(config))
asyncio.create_task(scheduled_broadcast_reaper())
asyncio.create_task(periodic_cleanup_task(config))  # history + activity purge

# ... run polling or webhook
```

---

## Git Workflow for Remaining Tasks

```bash
git checkout -b feat/11-handlers
# Implement all handler files
git add .; git commit -m "feat: task 11 complete - handlers + user panel"
git checkout master; git merge feat/11-handlers

git checkout -b feat/12-admin
git add .; git commit -m "feat: task 12 complete - admin panel + error alerts"
git checkout master; git merge feat/12-admin

git checkout -b feat/13-docker
git add Dockerfile docker-compose.yml README.md
git commit -m "feat: task 13 complete - docker + webhook + README"
git checkout master; git merge feat/13-docker

# Tasks 14-16 are integration passes (DB + queries already exist)
git checkout -b feat/14-15-16-integration
git commit -m "feat: tasks 14-16 complete - activity log integration + broadcast system"
git checkout master; git merge feat/14-15-16-integration

git tag v1.0.0
git log --oneline --graph --all
```

---

## Testing Checklist (Post-Implementation)

- [ ] Config loads, raises on missing BOT_TOKEN
- [ ] DB migrations run idempotently
- [ ] Security gate rejects zip bomb
- [ ] Image OCR works (Tesseract primary)
- [ ] PDF extraction works (native + scanned)
- [ ] Office files extract correctly
- [ ] Burst limit fires (free=3/min, paid=10/min)
- [ ] atomic_decrement_credits race-safe
- [ ] Cache hit returns instant result
- [ ] shared_state cleaned up (Fix #3)
- [ ] Timeout branch refunds credit (Fix #4)
- [ ] /cancel works
- [ ] Admin dashboard shows stats
- [ ] /gencode returns plaintext codes
- [ ] /broadcast filters promo_opt_out
- [ ] Scheduled broadcast fires (Fix #5)
- [ ] last_active 5min guard (Fix #7)

---

**Status:** Tasks 1-10 fully implemented (2800+ lines).
**Next:** Implement Tasks 11-12 (handlers + admin), then Docker, then integration.
