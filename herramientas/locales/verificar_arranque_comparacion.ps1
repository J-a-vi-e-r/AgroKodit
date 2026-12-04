# Solo metadatos locales y cuatro campos del arranque; nunca HTTP ni MongoDB.
$ErrorActionPreference = 'Stop'
try {
    if (-not $env:LOCALAPPDATA) { throw 'Sin carpeta local' }
    $carpetaComparacion = Join-Path $env:LOCALAPPDATA 'AgroKODIT\comparacion_conexiones'
    $escuchasComparacion = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction Stop |
        Where-Object { $_.LocalAddress -eq '127.0.0.1' })
    if ($escuchasComparacion.Count -ne 1) { throw 'Escucha no unica' }
    $pidComparacion = [int]$escuchasComparacion[0].OwningProcess
    $procesoComparacion = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $pidComparacion)
    if (-not $procesoComparacion -or $procesoComparacion.ProcessId -ne $pidComparacion) { throw 'Proceso no verificable' }
    $creacionComparacion = $procesoComparacion.CreationDate.ToUniversalTime()
    $archivosComparacion = @(Get-ChildItem -LiteralPath $carpetaComparacion -File -Filter ('arranque-' + $pidComparacion + '-*.json') |
        Sort-Object LastWriteTimeUtc -Descending)
    foreach ($archivoComparacion in $archivosComparacion) {
        try {
            $registroComparacion = Get-Content -LiteralPath $archivoComparacion.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
            $clavesComparacion = @($registroComparacion.PSObject.Properties.Name)
            if ($clavesComparacion.Count -ne 4 -or
                @('pid','fecha_arranque','conn_max_age','diagnostico_ampliado' | Where-Object { $clavesComparacion -cnotcontains $_ }).Count) { continue }
            if ($registroComparacion.pid -isnot [int] -and $registroComparacion.pid -isnot [long]) { continue }
            if ($registroComparacion.pid -ne $pidComparacion -or $registroComparacion.fecha_arranque -isnot [string]) { continue }
            $fechaComparacion = [DateTimeOffset]::MinValue
            if (-not [DateTimeOffset]::TryParse($registroComparacion.fecha_arranque, [ref]$fechaComparacion)) { continue }
            if ($fechaComparacion.UtcDateTime -lt $creacionComparacion -or $fechaComparacion.UtcDateTime -gt [DateTime]::UtcNow) { continue }
            if (($registroComparacion.conn_max_age -isnot [int] -and $registroComparacion.conn_max_age -isnot [long]) -or
                $registroComparacion.conn_max_age -notin @(0,60) -or $registroComparacion.diagnostico_ampliado -isnot [bool]) { continue }
        } catch { continue } # No imprimir contenido de un archivo corrupto.
        if ($registroComparacion.diagnostico_ampliado) {
            Write-Output 'NO LISTO: diagnostico ampliado activo.'
            exit 1
        }
        Write-Output 'CORRECTO: registro del proceso servidor vigente.'
        $registroComparacion | Select-Object pid,fecha_arranque,conn_max_age,diagnostico_ampliado | ConvertTo-Json -Compress
        exit 0
    }
    throw 'Sin registro vigente'
} catch {
    Write-Output 'NO SE PUDO VERIFICAR: no hay registro valido del proceso que escucha en 127.0.0.1:8000.'
    exit 1
}
