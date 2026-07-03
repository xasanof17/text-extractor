# GitHub Repo Creation and Push Script
# Run with: powershell -ExecutionPolicy Bypass -File setup_github.ps1

Write-Host "=== Setting up GitHub repository ===" -ForegroundColor Cyan

# Prompt for GitHub Personal Access Token (PAT)
Write-Host "`nYou need a GitHub Personal Access Token with 'repo' scope."
Write-Host "Create one at: https://github.com/settings/tokens/new?scopes=repo&description=text-extractor" -ForegroundColor Yellow
$token = Read-Host "`nEnter your GitHub PAT (will be hidden)" -AsSecureString
$BSTR = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($token)
$plainToken = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($BSTR)

# Verify token works
Write-Host "`nVerifying token..." -ForegroundColor Cyan
try {
    $user = Invoke-RestMethod -Uri "https://api.github.com/user" -Headers @{
        Authorization = "token $plainToken"
        Accept = "application/vnd.github.v3+json"
    }
    Write-Host "✓ Authenticated as: $($user.login)" -ForegroundColor Green
    $username = $user.login
} catch {
    Write-Host "✗ Authentication failed. Please check your token." -ForegroundColor Red
    exit 1
}

# Create repository
Write-Host "`nCreating repository 'text-extractor'..." -ForegroundColor Cyan
$repoData = @{
    name = "text-extractor"
    description = "Production-quality Telegram bot that extracts text, links, tables, and images from any file (PDF, Office, images, ZIP)"
    private = $false
    auto_init = $false
} | ConvertTo-Json

try {
    $repo = Invoke-RestMethod -Method Post -Uri "https://api.github.com/user/repos" -Headers @{
        Authorization = "token $plainToken"
        Accept = "application/vnd.github.v3+json"
    } -Body $repoData -ContentType "application/json"
    Write-Host "✓ Repository created: $($repo.html_url)" -ForegroundColor Green
} catch {
    if ($_.Exception.Response.StatusCode -eq 422) {
        Write-Host "! Repository already exists, continuing..." -ForegroundColor Yellow
    } else {
        Write-Host "✗ Failed to create repository: $_" -ForegroundColor Red
        exit 1
    }
}

# Set remote and push
Write-Host "`nConfiguring git remote..." -ForegroundColor Cyan
Set-Location C:\Users\user\Desktop\text-extractor

# Remove existing remote if any
git remote remove origin 2>$null

# Add remote with token in URL (will be replaced by credential manager)
$remoteUrl = "https://${username}:${plainToken}@github.com/${username}/text-extractor.git"
git remote add origin $remoteUrl

# Push all branches and tags
Write-Host "`nPushing code to GitHub..." -ForegroundColor Cyan
git push -u origin master --tags

if ($LASTEXITCODE -eq 0) {
    Write-Host "`n✓ Successfully pushed to GitHub!" -ForegroundColor Green
    Write-Host "✓ Repository: https://github.com/${username}/text-extractor" -ForegroundColor Green
    
    # Clean token from remote URL and use credential manager
    git remote set-url origin "https://github.com/${username}/text-extractor.git"
    
    Write-Host "`n=== GitHub setup complete! ===" -ForegroundColor Cyan
    Write-Host "Next: Deploy to Render with the deploy_render.ps1 script" -ForegroundColor Yellow
} else {
    Write-Host "`n✗ Push failed" -ForegroundColor Red
    exit 1
}
