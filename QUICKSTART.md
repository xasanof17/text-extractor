# Quick Setup Guide

## Step 1: Create GitHub Repository Manually

1. Go to https://github.com/new
2. Repository name: `text-extractor`
3. Description: `Telegram bot that extracts text, links, tables from any file`
4. Public repository
5. **DO NOT** initialize with README
6. Click "Create repository"

## Step 2: Push Your Code

```powershell
cd C:\Users\user\Desktop\text-extractor
git remote add origin https://github.com/xasanof17/text-extractor.git
git push -u origin master --tags
```

Git will prompt for your credentials if needed.

## Step 3: Deploy to Render

### Quick Deploy (Recommended)

1. Click the "Deploy to Render" button in README.md
2. Or go to: https://render.com/deploy?repo=https://github.com/xasanof17/text-extractor
3. Sign in to Render
4. Fill in environment variables:
   - `BOT_TOKEN`: Your bot token from @BotFather
   - `ADMIN_IDS`: Your Telegram user ID
   - `WEBHOOK_URL`: Leave blank for now (we'll add it after first deploy)
5. Click "Apply"
6. Wait 5-10 minutes for build
7. Copy your app URL (e.g., `https://text-extractor-bot.onrender.com`)
8. Go to "Environment" tab
9. Add/Update `WEBHOOK_URL` with your full URL
10. Click "Manual Deploy" → "Deploy latest commit"

### Manual Deploy

Alternatively, follow the full guide in `DEPLOY.md`.

## Step 4: Test

Send `/start` to your bot in Telegram!

---

**All commits are ready to push. 10 commits total with semantic messages.**

Repository will include:
- ✅ Production-ready code (~6,000 lines)
- ✅ All 16 tasks complete
- ✅ Streaming message feature (like ChatGPT)
- ✅ Docker configuration
- ✅ Render configuration
- ✅ Comprehensive documentation
- ✅ All 7 critical fixes implemented
