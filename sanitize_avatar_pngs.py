"""Pembersih permanen latar hitam kotak pada berkas PNG di assets/avatar/.

Pemakaian:
  python sanitize_avatar_pngs.py             # bersihkan PNG berlatar hitam + simpan backup asli
  python sanitize_avatar_pngs.py --dry-run   # cek berkas mana saja yang berlatar hitam tanpa menulis
  python sanitize_avatar_pngs.py --restore   # pulihkan berkas asli dari assets/avatar_backups/
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QImage

from ui.sprite_sanitizer import sanitize_dark_background_qimage

ROOT = Path(__file__).resolve().parent
AVATAR_DIR = ROOT / "assets" / "avatar"
BACKUP_DIR = ROOT / "assets" / "avatar_backups"


def restore_backups() -> int:
    if not BACKUP_DIR.is_dir():
        print("[INFO] Folder backup belum ada:", BACKUP_DIR)
        return 0
    restored = 0
    for src in sorted(BACKUP_DIR.glob("*.png")):
        dest = AVATAR_DIR / src.name
        shutil.copy2(src, dest)
        print(f"[RESTORED] {src.name} -> {dest.relative_to(ROOT)}")
        restored += 1
    print(f"\nSelesai: {restored} berkas dipulihkan.")
    return 0


def clean_directory(dry_run: bool = False) -> int:
    if not AVATAR_DIR.is_dir():
        print("[ERROR] Folder tidak ditemukan:", AVATAR_DIR, file=sys.stderr)
        return 1

    app = QGuiApplication.instance() or QGuiApplication([])
    png_files = sorted(AVATAR_DIR.glob("*.png"))
    if not png_files:
        print("[INFO] Tidak ada berkas .png di", AVATAR_DIR)
        return 0

    cleaned_count = 0
    skipped_count = 0

    for png_path in png_files:
        img = QImage(str(png_path))
        if img.isNull():
            print(f"[WARN] {png_path.name}: gagal dibaca sebagai gambar, dilewati.")
            skipped_count += 1
            continue

        cleaned_img, removed_px = sanitize_dark_background_qimage(img)
        if removed_px <= 0:
            print(f"[SKIP]    {png_path.name:<24} (sudah transparan / bersih)")
            skipped_count += 1
            continue

        if dry_run:
            print(f"[DETECT]  {png_path.name:<24} ({removed_px:,} piksel latar hitam siap dihapus)")
            cleaned_count += 1
            continue

        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup_target = BACKUP_DIR / png_path.name
        if not backup_target.exists():
            shutil.copy2(png_path, backup_target)

        if not cleaned_img.save(str(png_path), "PNG"):
            print(f"[ERROR]   {png_path.name}: gagal menyimpan hasil PNG!", file=sys.stderr)
            return 1

        print(
            f"[CLEANED] {png_path.name:<24} ({removed_px:,} piksel latar hitam -> transparan | "
            f"backup: {backup_target.relative_to(ROOT)})"
        )
        cleaned_count += 1

    _ = app
    mode_label = "terdeteksi (dry-run)" if dry_run else "dibersihkan permanen"
    print(f"\nRingkasan: {cleaned_count} berkas {mode_label}, {skipped_count} berkas sudah bersih.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Bersihkan latar hitam solid pada PNG di assets/avatar/.")
    parser.add_argument("--dry-run", action="store_true", help="Cek tanpa memodifikasi berkas")
    parser.add_argument("--restore", action="store_true", help="Pulihkan berkas asli dari backup")
    args = parser.parse_args()

    if args.restore:
        return restore_backups()
    return clean_directory(dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
