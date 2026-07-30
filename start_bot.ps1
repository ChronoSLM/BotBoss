if (-not $env:DEVBOSS_TELEGRAM_BOT_TOKEN) {
    Write-Host "Set DEVBOSS_TELEGRAM_BOT_TOKEN before starting Devboss Telegram."
    exit 1
}
devboss telegram
