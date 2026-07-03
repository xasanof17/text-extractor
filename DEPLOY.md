# 🚀 Quick Deploy to GitHub + Render

This guide will help you deploy your Telegram Text Extractor Bot in under 10 minutes.

---

## Prerequisites

1. **GitHub Account** — Sign in at https://github.com
2. **GitHub Personal Access Token** — Create at https://github.com/settings/tokens/new?scopes=repo&description=text-extractor
3. **Render Account** — Sign up at https://render.com (free tier available)
4. **Telegram Bot Token** — Get from [@BotFather](https://t.me/botfather)
5. **Your Telegram User ID** — Get from [@userinfobot](https://t.me/userinfobot)

---

## Step 1: Push to GitHub

Run this in PowerShell:

```powershell
cd C:\Users\user\Desktop\text-extractor
powershell -ExecutionPolicy Bypass -File setup_github.ps1
```

**The script will:**
1. Ask for your GitHub Personal Access Token
2. Create the `text-extractor` repository
3. Push all code + commits + tags to GitHub

---

## Step 2: Deploy to Render

### Option A: Automated (using Render CLI)

```powershell
cd C:\Users\user\Desktop\text-extractor
powershell -ExecutionPolicy Bypass -File deploy_render.ps1
```

**The script will:**
1. Authenticate with Render (opens browser if needed)
2. Ask for your `BOT_TOKEN` and `ADMIN_IDS`
3. Create and deploy the web service
4. Give you the webhook URL

### Option B: Manual (via Render Dashboard)

1. Go to https://dashboard.render.com/select-repo
2. Click **"New Web Service"**
3. Connect your GitHub and select `text-extractor` repo
4. Configure:
   - **Name:** `text-extractor-bot`
   - **Environment:** Docker
   - **Region:** Oregon (or closest to you)
   - **Plan:** Free
   - **Branch:** master
   - **Dockerfile Path:** `./Dockerfile`

5. **Add Environment Variables:**

```
BOT_TOKEN=<your_bot_token_from_botfather>
ADMIN_IDS=<your_telegram_user_id>
WEBHOOK_MODE=true
WEBHOOK_URL=https://YOUR-APP-NAME.onrender.com
MAX_WORKERS=2
WEBHOOK_PORT=8080
```

6. Click **"Create Web Service"**
7. Wait 5-10 minutes for the build (EasyOCR models are pre-downloaded)
8. Once deployed, go to **Environment** tab and update `WEBHOOK_URL` with your actual URL
9. **Manually Deploy** again to apply the webhook URL

---

## Step 3: Test Your Bot

1. Open Telegram
2. Send `/start` to your bot
3. Send an image or PDF file
4. Watch it extract text with the **streaming/typing effect** ✨

---

## 🎉 Features Deployed

- ✅ **All file types:** PDF, Office, images, ZIP
- ✅ **Dual OCR:** Tesseract + EasyOCR fallback
- ✅ **Streaming output:** Live-typing like ChatGPT/Claude
- ✅ **4-tier premium:** Free/paid/lifetime/credits
- ✅ **Admin panel:** Full dashboard + broadcast
- ✅ **Security hardening:** ZIP bomb/slip protection
- ✅ **Scheduled broadcasts:** Notify users automatically
- ✅ **Activity logging:** Full audit trail

---

## Troubleshooting

### Build fails on Render
**Symptom:** Dockerfile build times out  
**Solution:** Render free tier has 10 min build timeout. The EasyOCR model download is pre-baked in Dockerfile which should fit. If it fails, use the Starter plan ($7/mo) which has no timeout.

### Bot doesn't respond
**Symptom:** Telegram messages are ignored  
**Check:**
1. `WEBHOOK_URL` is set correctly in Render dashboard
2. Service is "Live" (green) in Render dashboard
3. Logs show "Bot started in webhook mode"
4. Visit `https://YOUR-APP.onrender.com/health` — should return "OK"

### Database errors
**Symptom:** "database is locked" errors  
**Should not occur** — WAL mode is enabled. Check logs for initialization errors.

---

## Upgrading

To deploy updates:

```bash
# Make changes to code
git add .
git commit -m "your changes"
git push origin master
```

Render will **auto-deploy** on every push to master.

---

## Cost Estimate

**Free Tier:**
- Render Free: $0/mo (spins down after 15min inactivity)
- GitHub: $0/mo (public repo)
- **Total: $0/mo** ✅

**Starter Tier (for always-on + faster builds):**
- Render Starter: $7/mo
- GitHub: $0/mo
- **Total: $7/mo**

**For > 20MB files:**
- Deploy [local Bot API server](https://core.telegram.org/bots/api#using-a-local-bot-api-server)
- Set `LOCAL_API_SERVER_URL` in environment
- Increase `MAX_PREMIUM_MB` to 2000 (2GB max)

---

## Next Steps

- [ ] Set up premium codes: `/gencode 5`
- [ ] Send first broadcast: `/broadcast all Welcome!`
- [ ] Schedule announcement: `/schedule_broadcast 2026-07-04T10:00:00 all Happy Friday!`
- [ ] Monitor activity: `/activity`
- [ ] Check dashboard: `/admin`

---

**Questions?** Check `README.md` or open an issue on GitHub.
