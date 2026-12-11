# test_setup.ps1 - teste do instalador dist\SystemBoost-Setup.exe
#
# Instala em silencio numa pasta temporaria, confere os arquivos e a chave de
# desinstalacao, roda o exe instalado ("version") conferindo a versao embutida
# e desinstala, conferindo que nada ficou para tras.
# Precisa de Administrador (o setup e o exe exigem elevacao). No CI o runner
# ja e admin. Localmente: PowerShell "Executar como administrador".
# Uso: powershell -File release\test_setup.ps1 [-Versao 1.2.3]
# Mensagens sem acento: o PowerShell 5.1 le .ps1 sem BOM como ANSI.
param([string]$Versao = '')

$ErrorActionPreference = 'Stop'

$raiz    = Resolve-Path (Join-Path $PSScriptRoot '..')
$setup   = Join-Path $raiz 'dist\SystemBoost-Setup.exe'
$appId   = '{E7E3BE91-8A42-4E2F-9D62-79EA83D1A021}'
$chaves  = @(
    "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\${appId}_is1",
    "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\${appId}_is1")
$destino = Join-Path ([IO.Path]::GetTempPath()) ("systemboost_teste_setup_" + [guid]::NewGuid().ToString('N'))
$verificacoes = 0

function Falha([string]$msg) {
    Write-Host "SETUP FALHOU: $msg"
    exit 1
}

function Confere([bool]$cond, [string]$msg) {
    if (-not $cond) { Falha $msg }
    $script:verificacoes++
}

function ChaveInstalada {
    foreach ($c in $chaves) { if (Test-Path $c) { return $c } }
    return $null
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
         ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Confere $admin "rode como Administrador (o setup e o exe exigem elevacao)"
if (-not $Versao) { $Versao = (Get-Content (Join-Path $raiz 'VERSION') -Raw).Trim() }

# Mesmo AppId: com o System Boost ja instalado (por maquina, ou a copia por usuario das
# versoes ate 0.1.0, que o setup remove), o teste apagaria a instalacao de verdade
$porUsuario = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\${appId}_is1"
Confere (($null -eq (ChaveInstalada)) -and -not (Test-Path $porUsuario)) "System Boost ja instalado nesta maquina; rode o teste no CI ou numa VM limpa"

# 1. O instalador foi gerado
Confere (Test-Path $setup) "instalador nao encontrado em $setup (rode python installer.py)"

# 2. Instalacao silenciosa numa pasta temporaria
$p = Start-Process -FilePath $setup -Wait -PassThru -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=`"$destino`"")
Confere ($p.ExitCode -eq 0) "instalacao saiu com codigo $($p.ExitCode)"

# 3. Arquivos instalados
foreach ($arq in 'System Boost.exe', 'unins000.exe') {
    Confere (Test-Path (Join-Path $destino $arq)) "arquivo ausente apos instalar: $arq"
}

# 4. O exe instalado roda e traz a versao certa (VERSION embutido pelo build.py)
$exe = Join-Path $destino 'System Boost.exe'
$ErrorActionPreference = 'Continue'   # stderr de exe nativo vira erro no PS 5.1
try {
    $saida = & $exe version 2>&1 | ForEach-Object { "$_" }
    $rc = $LASTEXITCODE
} finally {
    $ErrorActionPreference = 'Stop'
}
if ($rc -ne 0) { $saida | Select-Object -Last 15 | Write-Host }
Confere ($rc -eq 0) "exe instalado falhou ao rodar 'version' (codigo $rc)"
$lida = ($saida | Where-Object { $_ -match '^\d+\.\d+\.\d+$' } | Select-Object -Last 1)
Confere ($lida -eq $Versao) "versao do exe '$lida' diferente da esperada '$Versao'"

# 5. Registro de desinstalacao (aparece em "Aplicativos instalados")
$chave = ChaveInstalada
Confere ($null -ne $chave) "chave de desinstalacao ausente ($appId)"
$props = Get-ItemProperty $chave
Confere ($props.DisplayName -like 'System Boost*') "DisplayName inesperado: '$($props.DisplayName)'"
Confere ($props.DisplayVersion -eq $Versao) "DisplayVersion '$($props.DisplayVersion)' diferente de '$Versao'"

# 6. Desinstalacao silenciosa remove pasta e chave
$p = Start-Process -FilePath (Join-Path $destino 'unins000.exe') -Wait -PassThru `
    -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
Confere ($p.ExitCode -eq 0) "desinstalacao saiu com codigo $($p.ExitCode)"
# O desinstalador se copia para %TEMP% e termina de apagar logo depois
for ($i = 0; $i -lt 40 -and (Test-Path $destino); $i++) { Start-Sleep -Milliseconds 250 }
Confere (-not (Test-Path $destino)) "pasta de instalacao ainda existe: $destino"
Confere ($null -eq (ChaveInstalada)) "chave de desinstalacao ainda existe ($appId)"

Write-Host "SETUP OK ($verificacoes verificacoes)"
