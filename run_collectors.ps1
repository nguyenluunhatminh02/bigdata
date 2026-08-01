# Big Data Sentiment Analysis - Start All Data Collectors
# Cào dữ liệu từ 18+ nguồn: RSS feeds, HackerNews, NewsAPI, YouTube
#
# Usage:
#   .\run_collectors.ps1                    # chạy RSS + HackerNews
#   .\run_collectors.ps1 -AllSources        # chạy tất cả nguồn
#   .\run_collectors.ps1 -Keyword "iPhone"  # filter keyword

param(
    [switch]$AllSources,
    [string]$Keyword = ""
)

$ROOT = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ROOT

function Start-Collector($name, $cmd) {
    Write-Host "  Starting $name..." -ForegroundColor Yellow
    Start-Process powershell -ArgumentList "-NoExit -Command $cmd" -WindowStyle Minimized
    Start-Sleep -Seconds 1
}

Write-Host ""
Write-Host "╔══════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "║  DATA COLLECTORS                            ║" -ForegroundColor Cyan
Write-Host "╚══════════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

# 1. RSS FEEDS (12 nguồn tin tức - free, unlimited)
Write-Host "=== 1. RSS Feed Collector (12 news sources) ===" -ForegroundColor Green
$rssCmd = '$env:KAFKA_SERVERS="localhost:9092"; python src/producers/rss_producer.py'
Start-Collector "RSS Feeds" $rssCmd

# 2. HACKERNEWS (free, real-time)
Write-Host "=== 2. HackerNews Collector ===" -ForegroundColor Green
$hnCmd = '$env:KAFKA_SERVERS="localhost:9092"; $env:SEARCH_KEYWORD="' + $Keyword + '"; $env:POLL_INTERVAL="120"; $env:MAX_STORIES="15"; python src/producers/hackernews_producer.py'
Start-Collector "HackerNews" $hnCmd

# 3. SIMULATED PRODUCER (volume lớn, ~2 msg/s)
Write-Host "=== 3. Simulated Producer (Sentiment140) ===" -ForegroundColor Green
$simCmd = '$env:KAFKA_SERVERS="localhost:9092"; $env:USE_AVRO="0"; python src/producers/simulated_producer.py'
Start-Collector "Simulated" $simCmd

# OPTIONAL SOURCES
if ($AllSources) {
    # 4. NEWSAPI (cần API key)
    if ($env:NEWSAPI_KEY) {
        Write-Host "=== 4. NewsAPI Collector ===" -ForegroundColor Green
        $naCmd = '$env:NEWSAPI_KEY="' + $env:NEWSAPI_KEY + '";$env:KAFKA_SERVERS="localhost:9092";$env:SEARCH_KEYWORD="' + $Keyword + '"; python src/producers/newsapi_producer.py'
        Start-Collector "NewsAPI" $naCmd
    }

    # 5. YOUTUBE (cần API key)
    if ($env:YOUTUBE_API_KEY) {
        Write-Host "=== 5. YouTube Collector ===" -ForegroundColor Green
        $ytCmd = '$env:YOUTUBE_API_KEY="' + $env:YOUTUBE_API_KEY + '";$env:KAFKA_SERVERS="localhost:9092";$env:SEARCH_KEYWORD="' + $Keyword + '"; python src/producers/youtube_producer.py'
        Start-Collector "YouTube" $ytCmd
    }

    # 6. REDDIT (cần API credentials)
    if ($env:REDDIT_CLIENT_ID) {
        Write-Host "=== 6. Reddit Collector ===" -ForegroundColor Green
        $rdCmd = '$env:REDDIT_CLIENT_ID="' + $env:REDDIT_CLIENT_ID + '";$env:REDDIT_CLIENT_SECRET="' + $env:REDDIT_CLIENT_SECRET + '";$env:KAFKA_SERVERS="localhost:9092";$env:SUBREDDIT_NAME="all";$env:SEARCH_KEYWORD="' + $Keyword + '"; python src/producers/reddit_producer.py'
        Start-Collector "Reddit" $rdCmd
    }
}

Write-Host ""
Write-Host "✅ Collectors đang chạy ngầm!" -ForegroundColor Green
Write-Host "  Dashboard: http://localhost:8008" -ForegroundColor Cyan
Write-Host "  Xem logs trong từng cửa sổ PowerShell." -ForegroundColor Yellow
