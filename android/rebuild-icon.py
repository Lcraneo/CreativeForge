"""Rebuild Android resources using a local SDK, preserving installed DEX code.

Used for an icon-only update when the original Gradle toolchain is unavailable.
Does not install/uninstall an app. Keep the original APK and signing material
under .toolchain; these are intentionally excluded from Git.
"""
import argparse
import datetime
import hashlib
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".toolchain"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=LOCAL / "installed-base.apk")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/CreativeForge-Studio-new-icon.apk")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    work = LOCAL / "icon-build"; work.mkdir(exist_ok=True)
    aapt = LOCAL / "build-tools/aapt2.exe"
    align = LOCAL / "build-tools/zipalign.exe"
    signer = LOCAL / "build-tools/lib/apksigner.jar"
    java = next((LOCAL / "java").glob("*/bin/java.exe"))
    platform = LOCAL / "platform/android-36/android.jar"

    def run(*command):
        # Native SDK tools accept project-relative paths even on Windows hosts
        # whose user directory contains non-ASCII characters.
        import os
        arguments = [str(command[0])] + [os.path.relpath(c, ROOT) if isinstance(c, Path) else str(c)
                                       for c in command[1:]]
        result = subprocess.run(arguments, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = result.stdout.decode("utf-8", errors="replace")
        if result.returncode:
            raise RuntimeError(output)
        return output

    # Preserve all existing resource IDs referenced by the original DEX.
    dump = run(aapt, "dump", "resources", args.base)
    stable = work / "stable-ids.txt"
    stable.write_text("".join(f"com.creativeforge.studio:{name} = {identity}\n"
                             for identity, name in re.findall(r"resource (0x[0-9a-f]+) ([\w/]+)", dump)), encoding="utf-8")
    namespace = "http://schemas.android.com/apk/res/android"
    ET.register_namespace("android", namespace)
    manifest = ET.parse(ROOT / "app/src/main/AndroidManifest.xml")
    manifest.getroot().set("package", "com.creativeforge.studio")
    manifest.getroot().find("application").set(f"{{{namespace}}}debuggable", "true")
    manifest_path = work / "AndroidManifest.xml"
    manifest.write(manifest_path, encoding="utf-8", xml_declaration=True)
    compiled = work / "resources.zip"
    run(aapt, "compile", "--dir", ROOT / "app/src/main/res", "-o", compiled)
    unsigned = work / "unsigned.apk"
    run(aapt, "link", "-o", unsigned, "-I", platform, "--manifest", manifest_path,
        "--stable-ids", stable, "--min-sdk-version", "26", "--target-sdk-version", "36",
        "--version-code", "1", "--version-name", "0.1.0", compiled)
    with ZipFile(args.base) as source, ZipFile(unsigned, "a", compression=ZIP_DEFLATED) as target:
        dex_names = [n for n in source.namelist() if re.fullmatch(r"classes\d*\.dex", n)]
        if not dex_names:
            raise RuntimeError("Base APK has no DEX code")
        for name in dex_names:
            target.writestr(name, source.read(name))
        for name in source.namelist():
            if name.startswith(("assets/", "lib/")) and not name.endswith("/"):
                target.writestr(name, source.read(name))
    aligned = work / "aligned.apk"
    run(align, "-f", "4", unsigned, aligned)

    # Original signing keys are preferred. A new debug key produces a separate
    # signed artifact for review; Android requires matching certs for an update.
    private = LOCAL / "icon-debug.pk8"; certificate = LOCAL / "icon-debug.x509.pem"
    if not private.exists():
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CreativeForge Local Debug")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650)).sign(key, hashes.SHA256()))
        private.write_bytes(key.private_bytes(serialization.Encoding.DER,
                                             serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    run(java, "-jar", signer, "sign", "--key", private, "--cert", certificate,
        "--out", args.output, aligned)
    print(run(java, "-jar", signer, "verify", "--verbose", "--print-certs", args.output))
    with ZipFile(args.base) as source, ZipFile(args.output) as built:
        for name in dex_names:
            assert source.read(name) == built.read(name), "DEX must be preserved exactly"
        icon_entry = next(n for n in built.namelist() if n.endswith("/creative_forge_icon.jpg"))
        assert built.read(icon_entry) == (
            ROOT / "app/src/main/res/drawable-nodpi/creative_forge_icon.jpg").read_bytes()
    print(args.output)
    print("SHA256:", hashlib.sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
