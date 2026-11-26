param(
    [ValidateSet("debug", "release")]
    [string]$Variant = "debug"
)

$ErrorActionPreference = "Stop"
$AndroidRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\android")).Path
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SdkRoot = Join-Path $AndroidRoot ".toolchain\sdk"
$Gradle = Join-Path $AndroidRoot ".toolchain\gradle\gradle-8.13\bin\gradle.bat"
$GradleHome = Join-Path $AndroidRoot ".gradle-cache"

if (-not (Test-Path -LiteralPath $Gradle)) {
    throw "Project-local Gradle 8.13 was not found: $Gradle"
}
if (-not (Test-Path -LiteralPath (Join-Path $SdkRoot "platforms\android-36\android.jar"))) {
    throw "Project-local Android SDK Platform 36 was not found: $SdkRoot"
}

$env:ANDROID_HOME = $SdkRoot
$env:ANDROID_SDK_ROOT = $SdkRoot
$env:ANDROID_USER_HOME = Join-Path $AndroidRoot ".toolchain\android-user"
$env:GRADLE_USER_HOME = $GradleHome
$env:TEMP = Join-Path $AndroidRoot ".toolchain\temp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:ANDROID_USER_HOME, $env:TEMP | Out-Null

$task = ":app:assemble$($Variant.Substring(0, 1).ToUpperInvariant() + $Variant.Substring(1))"
Push-Location $ProjectRoot
try {
    & $Gradle --no-daemon -p android $task
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$apk = Join-Path $AndroidRoot "app\build\outputs\apk\$Variant\app-$Variant.apk"
$artifactDirectory = Join-Path $AndroidRoot "artifacts"
New-Item -ItemType Directory -Force -Path $artifactDirectory | Out-Null
$artifact = Join-Path $artifactDirectory "CreativeForge-Studio-$Variant.apk"
Copy-Item -LiteralPath $apk -Destination $artifact -Force
Write-Output "APK output: android\artifacts\CreativeForge-Studio-$Variant.apk"
