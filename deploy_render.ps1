# Render Deployment Script
# Run with: powershell -ExecutionPolicy Bypass -File deploy_render.ps1

Write-Host "=== Deploying to Render ===" -ForegroundColor Cyan

# Check if render CLI is authenticated
Write-Host "`nChecking Render CLI authentication..." -ForegroundColor Cyan
$renderList = render services list 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "! Render CLI not authenticated. Running 'render login'..." -ForegroundColor Yellow
    render login
    if ($LASTEXITCODE -ne 0) {
        Write-Host "✗ Render login failed" -ForegroundColor Red
        exit 1
    }
}

Write-Host "✓ Render CLI authenticated" -ForegroundColor Green

# Get repository URL
Set-Location C:\Users\user\Desktop\text-extractor
$repoUrl = git remote get-url origin
$repoUrl = $repoUrl -replace "https://[^@]+@", "https://"  # Strip any tokens
Write-Host "`nRepository: $repoUrl" -ForegroundColor Cyan

# Prompt for bot token and admin IDs
Write-Host "`n=== Required Configuration ===" -ForegroundColor Yellow
$botToken = Read-Host "Enter your Telegram BOT_TOKEN (from @BotFather)"
$adminIds = Read-Host "Enter ADMIN_IDS (comma-separated Telegram user IDs)"

Write-Host "`n=== Creating Render Web Service ===" -ForegroundColor Cyan

# Create render.yaml for declarative deploy
$renderYaml = @"
services:
  - type: web
    name: text-extractor-bot
    env: docker
    region: oregon
    plan: starter  # Free tier
    repo: $repoUrl
    branch: master
    dockerfilePath: ./Dockerfile
    dockerContext: .
    healthCheckPath: /health
    envVars:
      - key: BOT_TOKEN
        value: $botToken
      - key: ADMIN_IDS
        value: $adminIds
      - key: WEBHOOK_MODE
        value: "true"
      - key: WEBHOOK_URL
        generateValue: true
        sync: false
      - key: MAX_FREE_MB
        value: "10"
      - key: MAX_PREMIUM_MB
        value: "20"
      - key: DAILY_FREE_LIMIT
        value: "10"
      - key: BURST_FREE_PER_MIN
        value: "3"
      - key: BURST_PAID_PER_MIN
        value: "10"
      - key: BURST_LIFETIME_PER_MIN
        value: "20"
      - key: OCR_CONFIDENCE_THRESHOLD
        value: "65.0"
      - key: MAX_WORKERS
        value: "2"
      - key: JOB_TIMEOUT_SECONDS
        value: "120"
      - key: WEBHOOK_PORT
        value: "8080"
      - key: HISTORY_EXPIRY_DAYS
        value: "30"
      - key: ACTIVITY_LOG_EXPIRY_DAYS
        value: "90"
    disk:
      name: data
      mountPath: /app/data
      sizeGB: 1
"@

Set-Content -Path "render.yaml" -Value $renderYaml

Write-Host "✓ Created render.yaml configuration" -ForegroundColor Green

# Deploy using render CLI
Write-Host "`nDeploying to Render (this may take 5-10 minutes)..." -ForegroundColor Cyan
Write-Host "Building Docker image with pre-baked EasyOCR models..." -ForegroundColor Yellow

$deployOutput = render services create --yaml render.yaml 2>&1
Write-Host $deployOutput

if ($LASTEXITCODE -eq 0) {
    Write-Host "`n✓ Deployment initiated!" -ForegroundColor Green
    Write-Host "`nNext steps:" -ForegroundColor Cyan
    Write-Host "1. Wait for the build to complete (5-10 min)" -ForegroundColor White
    Write-Host "2. Go to Render dashboard: https://dashboard.render.com" -ForegroundColor White
    Write-Host "3. Find 'text-extractor-bot' service" -ForegroundColor White
    Write-Host "4. Get the deployment URL (e.g., https://text-extractor-bot.onrender.com)" -ForegroundColor White
    Write-Host "5. Update WEBHOOK_URL in Render dashboard environment variables" -ForegroundColor White
    Write-Host "6. Restart the service after updating WEBHOOK_URL" -ForegroundColor White
    Write-Host "7. Send /start to your bot to test!" -ForegroundColor White
    
    Write-Host "`n=== Deployment complete! ===" -ForegroundColor Cyan
} else {
    Write-Host "`n✗ Deployment failed. Try manual deployment:" -ForegroundColor Red
    Write-Host "1. Go to https://dashboard.render.com/select-repo" -ForegroundColor Yellow
    Write-Host "2. Connect your GitHub repository: $repoUrl" -ForegroundColor Yellow
    Write-Host "3. Choose 'Web Service'" -ForegroundColor Yellow
    Write-Host "4. Select Docker environment" -ForegroundColor Yellow
    Write-Host "5. Add environment variables from render.yaml" -ForegroundColor Yellow
}
