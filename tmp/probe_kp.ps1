$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$target = 'https://www.kinopoisk.ru/series/568082/'
$proxy = 'https://api.codetabs.com/v1/proxy?quest=' + [uri]::EscapeDataString($target)
try {
    $r = Invoke-WebRequest -Uri $proxy -UseBasicParsing -TimeoutSec 60
    "LEN=$($r.Content.Length)"
    $rx = '(season|episode)[^"'']{0,40}'
    [regex]::Matches($r.Content, $rx) | ForEach-Object { $_.Value } | Select-Object -Unique -First 20
} catch {
    "ERR: $($_.Exception.Message)"
}
