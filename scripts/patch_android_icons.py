"""Configure Android snow-mountain launcher icons, cleartext/network permissions, and release APK signing."""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ICON_SRC = ROOT / "static" / "icons" / "icon-512.png"
RES_DIR = ROOT / "android" / "app" / "src" / "main" / "res"
MANIFEST_FILE = ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
BUILD_GRADLE = ROOT / "android" / "app" / "build.gradle"

MIPMAP_SIZES = {
    "mipmap-mdpi": (48, 108),
    "mipmap-hdpi": (72, 162),
    "mipmap-xhdpi": (96, 216),
    "mipmap-xxhdpi": (144, 324),
    "mipmap-xxxhdpi": (192, 432),
}


def main():
    im = Image.open(ICON_SRC).convert("RGBA")
    for folder, (launcher_px, fg_px) in MIPMAP_SIZES.items():
        target_dir = RES_DIR / folder
        if not target_dir.exists():
            continue
        im.resize((launcher_px, launcher_px), Image.LANCZOS).save(target_dir / "ic_launcher.png")
        im.resize((launcher_px, launcher_px), Image.LANCZOS).save(target_dir / "ic_launcher_round.png")
        im.resize((fg_px, fg_px), Image.LANCZOS).save(target_dir / "ic_launcher_foreground.png")

    # Remove default adaptive vector foreground XML if present so our custom PNG foreground is used
    anydpi = RES_DIR / "mipmap-anydpi-v26"
    if anydpi.exists():
        for xml_f in anydpi.glob("*.xml"):
            xml_f.unlink()

    if MANIFEST_FILE.exists():
        manifest = MANIFEST_FILE.read_text(encoding="utf-8")
        if "usesCleartextTraffic" not in manifest:
            manifest = manifest.replace(
                "<application",
                '<application android:usesCleartextTraffic="true"',
                1,
            )
            MANIFEST_FILE.write_text(manifest, encoding="utf-8")

    if BUILD_GRADLE.exists():
        bg = BUILD_GRADLE.read_text(encoding="utf-8")
        signing_block = """
    signingConfigs {
        release {
            storeFile file("summitpulse-release.keystore")
            storePassword "summitpulse123"
            keyAlias "summitpulse"
            keyPassword "summitpulse123"
        }
    }
"""
        if "summitpulse-release.keystore" not in bg:
            bg = bg.replace("buildTypes {", signing_block + "\n    buildTypes {", 1)
            bg = bg.replace(
                "release {",
                "release {\n            signingConfig signingConfigs.release",
                1,
            )
            BUILD_GRADLE.write_text(bg, encoding="utf-8")

    print("Patched Android icons, manifest, and signingConfig successfully.")


if __name__ == "__main__":
    main()
