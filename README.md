# 🤖 Telegram Text Extractor Bot

A production-quality Telegram bot that extracts structured data from any file: **text, links, tables, and embedded images**.

Supports PDF, images (JPG/PNG/WEBP/TIFF), Office files (DOCX/XLSX/PPTX), ZIP archives, TXT, CSV, and HTML.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/xasanof17/text-extractor)

---

## ✨ Features

- **Universal File Support:** PDF (native + scanned), images, Word, Excel, PowerPoint, ZIP, plain text, HTML
- **OCR Engine:** Tesseract (primary) + EasyOCR (fallback) with automatic confidence-gated switching
- **Streaming Output:** Live-typing effect like ChatGPT/Claude for engaging UX ✨
- **Structured Output:** Sectioned Telegram messages + downloadable .txt/.json exports
- **Multi-Language:** Auto-detects language, supports Arabic + English + 15+ others
- **Premium Tiers:** Free, paid, lifetime, credits — full monetization-ready system
- **Admin Panel:** Dashboard, user management, broadcast, activity log, maintenance mode
- **Security:** Magic-byte file validation, ZIP bomb/slip/depth protection
- **Concurrency:** ProcessPoolExecutor with per-job progress tracking and cancel support
- **Caching:** SHA-256 file hash cache — instant results for duplicate files

---

## 🚀 Quick Start (Docker)

### Prerequisites
- Docker + Docker Compose
- A Telegram bot token from [@BotFather](https://t.me/botfather)

### 1. Clone and configure
```bash
git clone <your-repo-url> text-extractor
cd text-extractor
cp .env.example .env
```

Edit `.env` and set:
- `BOT_TOKEN=your_bot_token_here`
- `ADMIN_IDS=your_telegram_user_id` (get from [@userinfobot](https://t.me/userinfobot))

### 2. Run
```bash
docker-compose up --build
```

The bot is now running in **long-polling mode** (local development).

Send `/start` to your bot to begin!

---

## 📦 Local Setup (Without Docker)

### Requirements
- Python 3.11+
- Tesseract OCR: [Windows installer](https://github.com/UB-Mannheim/tesseract/wiki) | Linux: `apt install tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng`
- libmagic: Windows: included in `python-magic-bin` | Linux: `apt install libmagic1`

### Installation
```bash
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # Linux/Mac

pip install -r requirements.txt

cp .env.example .env
# Edit .env: set BOT_TOKEN and ADMIN_IDS

python -m bot.main
```

---

## ☁️ Deployment (Production)

### Railway / Render
1. **Connect your Git repository** to Railway or Render
2. **Set environment variables** in the dashboard:
   ```
   BOT_TOKEN=your_token
   ADMIN_IDS=your_id
   WEBHOOK_MODE=true
   WEBHOOK_URL=https://your-app.up.railway.app
   ```
3. **Deploy** — Dockerfile is auto-detected
4. Bot runs in webhook mode automatically

### VPS (Ubuntu/Debian)
```bash
# Install Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh

# Clone repo
git clone <your-repo> text-extractor
cd text-extractor

# Configure .env with WEBHOOK_MODE=true and your public URL
nano .env

# Run
docker-compose up -d

# Logs
docker-compose logs -f
```

---

## 📁 File Support Matrix

| Format | Native Text | OCR | Links | Tables | Images |
|--------|-------------|-----|-------|--------|--------|
| **PDF** | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Images** (JPG/PNG/WEBP/TIFF) | — | ✅ | ✅ | — | — |
| **Word** (DOCX) | ✅ | — | ✅ | ✅ | ✅ |
| **Excel** (XLSX) | ✅ | — | ✅ | ✅ | — |
| **PowerPoint** (PPTX) | ✅ | — | ✅ | — | ✅ |
| **ZIP** | Dispatches to correct handler per file | | | | |
| **Text** (TXT/CSV/HTML) | ✅ | — | ✅ | — | — |

---

## 🎮 User Commands

- `/start` — Welcome message
- `/help` — Full command list
- `/me` — Your account status (tier, daily count, credits)
- `/history` — Last 10 extractions with inline "View" buttons
- `/deletehistory` — Delete all your history
- `/language <code>` — Set preferred language (e.g. `ar`, `en`, `auto`)
- `/cancel` — Cancel an active extraction job
- `/redeem <code>` — Activate a premium access code
- `/unsubscribe_promos` — Opt out of promotional messages

---

## 👑 Admin Commands

**Dashboard & Stats:**
- `/admin` — Dashboard (users, extractions, errors, active jobs)
- `/userstats <user_id>` — View user details + last 5 files
- `/activity [type] [user_id] [days]` — Paginated activity log viewer

**Premium Management:**
- `/addpremium <user_id> [days]` — Grant N-day premium (default: 30)
- `/revokepremium <user_id>` — Revoke premium
- `/grantlifetime <user_id>` — Grant lifetime premium (no expiry)
- `/revokelifetime <user_id>` — Revoke lifetime (revert to free)
- `/addcredits <user_id> <n>` — Add credits (decrements per file processed)
- `/setpremiumtype <user_id> <type>` — Set tier (free/trial/paid/lifetime/credits)
- `/gencode [n]` — Generate N premium access codes (default: 1)

**Broadcast:**
- `/broadcast <segment> <message>` — Send to filtered users
  - Segments: `all`, `free_only`, `premium_only`, `inactive_7d`, `inactive_30d`
  - Excludes users who ran `/unsubscribe_promos`
  - Rate-limited: 20 msgs/sec max

**System:**
- `/maintenance on|off` — Enable/disable file processing (commands still work)
- `/setlimit <user_id> <n>` — Override daily limit for specific user
- `/subscribe <action_type>` — Opt-in to live DM alerts for an event type
- `/unsubscribe <action_type>` — Opt-out

---

## 🏗️ Architecture

### Concurrency Model
- **Main Process:** PTB event loop + aiosqlite (all DB operations)
- **Worker Processes:** CPU-bound extraction (PDF/OCR/Office parsing)
- **Cross-Process:** `multiprocessing.Manager().dict()` for progress updates and cancel signals
- **Models:** EasyOCR loaded **once per worker at pool init** — no per-job reload

### Premium Tier Precedence
1. **Lifetime** → No limits, no expiry
2. **Paid** → Check expiry, auto-revert to free if expired
3. **Credits** → Atomic decrement per file (race-safe), refund on job failure
4. **Free** → Daily limit (default: 10/day) + burst limit (3/min)

**Burst limits apply to ALL tiers** (prevents queue flooding):
- Free: 3 files/min
- Paid/Credits: 10 files/min
- Lifetime: 20 files/min

### Security
- **File validation:** Magic-byte MIME detection (not extension trust)
- **ZIP protection:**
  - Bomb detection: max 500MB uncompressed
  - Path traversal: `is_relative_to()` check on every extracted path
  - File count cap: 100 files per ZIP
  - Recursion depth cap: 3 levels

---

## 🔧 Configuration

All settings via environment variables (see `.env.example`):

**Required:**
- `BOT_TOKEN` — From @BotFather
- `ADMIN_IDS` — Comma-separated Telegram user IDs

**Limits:**
- `MAX_FREE_MB=10` — Max file size for free users
- `MAX_PREMIUM_MB=20` — Max for premium (capped by Telegram Bot API unless using local API server)
- `DAILY_FREE_LIMIT=10` — Max files/day for free users
- `BURST_FREE_PER_MIN=3`, `BURST_PAID_PER_MIN=10`, `BURST_LIFETIME_PER_MIN=20`

**OCR:**
- `OCR_CONFIDENCE_THRESHOLD=65.0` — Below this, triggers EasyOCR fallback

**Concurrency:**
- `MAX_WORKERS=2` — ProcessPoolExecutor worker count
- `JOB_TIMEOUT_SECONDS=120` — Per-job timeout

**Webhook:**
- `WEBHOOK_MODE=false` — Set `true` for production (Railway/Render)
- `WEBHOOK_URL=` — Your public HTTPS URL (e.g. `https://mybot.up.railway.app`)
- `WEBHOOK_PORT=8080`

**Storage:**
- `HISTORY_EXPIRY_DAYS=30` — Auto-purge old extractions
- `ACTIVITY_LOG_EXPIRY_DAYS=90` — Admin actions exempt

---

## 📊 Database Schema

SQLite with **WAL mode** (prevents "database is locked" errors).

**Tables:**
- `users` — telegram_id, premium_type, credits_remaining, daily_count, last_active
- `history` — Cached extraction results (file_hash for instant re-sends)
- `premium_codes` — Hashed access codes (SHA-256, plaintext never stored)
- `activity_log` — Every significant event (file_processed, premium_granted, errors)
- `admin_subscriptions` — Opt-in DM feed per event type
- `scheduled_notifications` — For future broadcast scheduling
- `burst_tracking` — Sliding window rate limits

---

## 🧪 Testing

```bash
pytest tests/
```

**Manual testing checklist:**
- [ ] Send image → OCR extracts text
- [ ] Send native PDF → text/links/tables extracted
- [ ] Send scanned PDF → OCR applied per page
- [ ] Send DOCX/XLSX/PPTX → structured extraction
- [ ] Send ZIP with mixed files → all processed
- [ ] Hit daily limit → clear error message
- [ ] Burst limit → "wait N seconds" message
- [ ] `/cancel` mid-job → job stops
- [ ] Cache: same file twice → instant second response
- [ ] Admin: `/gencode` → codes work with `/redeem`

---

## 🐛 Troubleshooting

**Bot doesn't respond:**
- Check `docker-compose logs -f`
- Verify `BOT_TOKEN` is correct
- For webhook: check `WEBHOOK_URL` is accessible and HTTPS

**"Database is locked" errors:**
- Should not occur (WAL mode enabled). Check `bot/db/database.py` init logs.

**OCR inaccurate:**
- Try adjusting `OCR_CONFIDENCE_THRESHOLD` (higher = more EasyOCR fallbacks)
- Check Tesseract language packs: `tesseract --list-langs`

**Timeout on large files:**
- Increase `JOB_TIMEOUT_SECONDS`
- Or increase `MAX_WORKERS` (more parallel capacity)

**Out of memory:**
- Reduce `MAX_WORKERS`
- Check Docker memory limits

---

## 📈 Production Considerations

### File Size Ceiling
Telegram Bot API caps downloads at **20MB** by default.

To unlock files up to **2GB**, deploy a [local Bot API server](https://core.telegram.org/bots/api#using-a-local-bot-api-server) and set:
```
LOCAL_API_SERVER_URL=http://localhost:8081
MAX_PREMIUM_MB=2000
```

### Scaling
- Horizontal: Run multiple bot instances behind a load balancer (ensure they share the same SQLite DB or migrate to PostgreSQL)
- Vertical: Increase `MAX_WORKERS` (2-4 per CPU core recommended)

### Monitoring
- Admin error alerts: Auto-DM on unhandled exceptions (debounced: 1 per type per 5 min)
- Activity log: `/activity` to audit all events
- `/admin` dashboard shows live stats

---

## 📜 License

MIT License — see [LICENSE](LICENSE)

---

## 🙏 Acknowledgments

Built with:
- [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) v21
- [PyMuPDF](https://github.com/pymupdf/PyMuPDF) + [pdfplumber](https://github.com/jsvine/pdfplumber)
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) + [EasyOCR](https://github.com/JaidedAI/EasyOCR)
- [python-docx](https://python-docx.readthedocs.io/) + [openpyxl](https://openpyxl.readthedocs.io/) + [python-pptx](https://python-pptx.readthedocs.io/)

---

**Questions? Issues?** Open an issue on GitHub or contact the bot admin.
