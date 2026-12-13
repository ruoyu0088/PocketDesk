$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Workspace = Split-Path -Parent (Split-Path -Parent $Root)
$ToolsDir = Join-Path $Workspace ".tools"
$JdkBin = Join-Path $ToolsDir "jdk\jdk-17.0.21.1+2\bin"
$SdkDir = Join-Path $ToolsDir "android-sdk"
$BuildTools = Join-Path $SdkDir "build-tools\34.0.0"
$AndroidJar = Join-Path $SdkDir "platforms\android-35\android.jar"

$env:JAVA_HOME = Join-Path $ToolsDir "jdk\jdk-17.0.21.1+2"
$env:PATH = "$JdkBin;$env:PATH"

$BuildDir = Join-Path $Root "build"
$ResCompiled = Join-Path $BuildDir "res_compiled"
$GenDir = Join-Path $BuildDir "gen"
$ClassesDir = Join-Path $BuildDir "classes"
$DexDir = Join-Path $BuildDir "dex"
$Keystore = Join-Path $BuildDir "debug.keystore"

New-Item -ItemType Directory -Force -Path $ResCompiled, $GenDir, $ClassesDir, $DexDir | Out-Null

Write-Host "[1/5] Compiling resources with aapt2..."
& (Join-Path $BuildTools "aapt2.exe") compile --dir (Join-Path $Root "res") -o (Join-Path $ResCompiled "res.zip")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$UnalignedApk = Join-Path $BuildDir "unaligned.apk"
& (Join-Path $BuildTools "aapt2.exe") link `
    -o $UnalignedApk `
    -I $AndroidJar `
    --manifest (Join-Path $Root "AndroidManifest.xml") `
    --java $GenDir `
    --min-sdk-version 26 `
    --target-sdk-version 35 `
    (Join-Path $ResCompiled "res.zip")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[2/5] Compiling Java sources..."
$JavaFiles = @(
    (Join-Path $Root "src\com\pocketdesk\app\I18n.java"),
    (Join-Path $Root "src\com\pocketdesk\app\DeskData.java"),
    (Join-Path $Root "src\com\pocketdesk\app\DeskClient.java"),
    (Join-Path $Root "src\com\pocketdesk\app\ArcadeEngine.java"),
    (Join-Path $Root "src\com\pocketdesk\app\DeskView.java"),
    (Join-Path $Root "src\com\pocketdesk\app\MainActivity.java"),
    (Join-Path $GenDir "com\pocketdesk\app\R.java")
)
& (Join-Path $JdkBin "javac.exe") -encoding UTF-8 -source 8 -target 8 -classpath $AndroidJar -d $ClassesDir @JavaFiles
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[3/5] Converting bytecode to DEX with d8..."
$ClassFiles = Get-ChildItem -Recurse -Filter "*.class" $ClassesDir | ForEach-Object { $_.FullName }
& cmd.exe /c "`"$(Join-Path $BuildTools 'd8.bat')`" --min-api 26 --lib `"$AndroidJar`" --output `"$DexDir`" $($ClassFiles -join ' ')"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[4/5] Packaging and aligning APK..."
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($UnalignedApk, [System.IO.Compression.ZipArchiveMode]::Update)
$existing = $zip.GetEntry("classes.dex")
if ($existing) { $existing.Delete() }
[System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $DexDir "classes.dex"), "classes.dex", [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
$zip.Dispose()

$AlignedApk = Join-Path $BuildDir "aligned.apk"
& (Join-Path $BuildTools "zipalign.exe") -f -p 4 $UnalignedApk $AlignedApk
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[5/5] Signing APK..."
if (-not (Test-Path $Keystore)) {
    & (Join-Path $JdkBin "keytool.exe") -genkeypair -v -keystore $Keystore -storepass android -alias debugkey -keypass android -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=PocketDesk,O=PocketDesk,C=JP"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$OutApk = Join-Path $BuildDir "PocketDesk.apk"
& cmd.exe /c "`"$(Join-Path $BuildTools 'apksigner.bat')`" sign --ks `"$Keystore`" --ks-pass pass:android --key-pass pass:android --out `"$OutApk`" `"$AlignedApk`""
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Build succeeded: $OutApk"
Get-Item $OutApk | Select-Object Name, Length
