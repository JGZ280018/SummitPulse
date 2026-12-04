"""Configure Android snow-mountain launcher icons and network cleartext support."""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ICON_SRC = ROOT / "static" / "icons" / "icon-512.png"
RES_DIR = ROOT / "android" / "app" / "src" / "main" / "res"
MANIFEST_FILE = ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"

MIPMAP_SIZES = {
    "mipmap-mdpi": (48, 108),
    "mipmap-hdpi": (72, 162),
    "mipmap-xhdpi": (96, 216),
    "mipmap-xxhdpi": (144, 324),
    "mipmap-xxxhdpi": (192, 432),
}


def main():
    im = Image.open(ICON_SRC).convert("RGBA")
    wrote_count = 0
    for folder, (launcher_px, fg_px) in MIPMAP_SIZES.items():
        target_dir = RES_DIR / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        im.resize((launcher_px, launcher_px), Image.LANCZOS).save(target_dir / "ic_launcher.png")
        im.resize((launcher_px, launcher_px), Image.LANCZOS).save(target_dir / "ic_launcher_round.png")
        im.resize((fg_px, fg_px), Image.LANCZOS).save(target_dir / "ic_launcher_foreground.png")
        wrote_count += 1

    anydpi = RES_DIR / "mipmap-anydpi-v26"
    if wrote_count == len(MIPMAP_SIZES) and anydpi.exists():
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

    print("Patched Android snow-mountain icons and AndroidManifest successfully.")


if __name__ == "__main__":
    main()
