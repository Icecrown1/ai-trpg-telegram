# Создаёт ключ загрузки для Google Play и кладёт его в секреты GitHub.
# Запускает владелец игры. Пароль вводится здесь и нигде не печатается.
param([string]$Out = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'the-last-king-upload.p12'),
      [string]$Repo = 'Icecrown1/ai-trpg-telegram',
      [switch]$NoUpload)
$ErrorActionPreference = 'Stop'

$openssl = @("$env:ProgramFiles\Git\usr\bin\openssl.exe", "$env:ProgramFiles\Git\mingw64\bin\openssl.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $openssl) { throw 'Не найден openssl из Git for Windows' }
if (Test-Path $Out) { throw "Ключ уже есть: $Out. Второй не создаю, чтобы не потерять первый." }

if (-not $env:TLK_KEY_PASS) {
    $a = Read-Host 'Придумай пароль ключа (латиница и цифры, от 12 знаков)' -AsSecureString
    $b = Read-Host 'Повтори пароль' -AsSecureString
    $plain = { param($s) (New-Object Net.NetworkCredential('', $s)).Password }
    if ((& $plain $a) -cne (& $plain $b)) { throw 'Пароли не совпали. Запусти ещё раз.' }
    $env:TLK_KEY_PASS = & $plain $a
}
$tmp = Join-Path $env:TEMP ('tlk-' + [guid]::NewGuid())
try {
    if ($env:TLK_KEY_PASS -notmatch '^[\x21-\x7e]{12,}$') { throw 'Нужно от 12 знаков: латиница, цифры, без пробелов.' }
    New-Item -ItemType Directory $tmp | Out-Null
    $conf = "$tmp\c.cnf"
    "[req]`ndistinguished_name=dn`nprompt=no`n[dn]`nCN=The Last King" | Out-File $conf -Encoding ascii
    # openssl пишет ход работы в stderr; ошибки ловим по коду выхода
    $ErrorActionPreference = 'Continue'
    & $openssl req -x509 -newkey rsa:4096 -sha256 -days 10950 -config $conf -keyout "$tmp\k.pem" -out "$tmp\c.pem" -passout env:TLK_KEY_PASS 2>$null
    if ($LASTEXITCODE) { throw 'openssl не создал ключ' }
    & $openssl pkcs12 -export -name upload -inkey "$tmp\k.pem" -in "$tmp\c.pem" -out $Out -passin env:TLK_KEY_PASS -passout env:TLK_KEY_PASS 2>$null
    if ($LASTEXITCODE) { throw 'openssl не собрал файл ключа' }
    Write-Host "Ключ создан: $Out"
    if (-not $NoUpload) {
        [Convert]::ToBase64String([IO.File]::ReadAllBytes($Out)) | gh secret set TLK_KEYSTORE_BASE64 --repo $Repo
        if ($LASTEXITCODE) { throw 'GitHub не принял ключ' }
        $env:TLK_KEY_PASS | gh secret set TLK_KEYSTORE_PASSWORD --repo $Repo
        if ($LASTEXITCODE) { throw 'GitHub не принял пароль' }
        Write-Host 'Ключ и пароль лежат в секретах GitHub.'
    }
    Write-Host 'Сохрани файл ключа и пароль в надёжном месте. В чат их не присылай.'
} finally {
    Remove-Item $env:TEMP\$(Split-Path $tmp -Leaf) -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item Env:\TLK_KEY_PASS -ErrorAction SilentlyContinue
}
