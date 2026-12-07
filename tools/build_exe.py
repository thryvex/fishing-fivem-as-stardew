"""Builds dist/FishingBot/ and release/FishingBot.zip.   Run: python tools/build_exe.py"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
                "--windowed", "--name", "FishingBot",
                "--exclude-module", "cv2",  # only used for replaying clips during development
                "--specpath", "build", "--paths", "src",
                os.path.join("src", "bot.py")], check=True)

out = os.path.join("dist", "FishingBot")
shutil.copy(os.path.join("src", "config.json"), out)
shutil.copy(os.path.join("tools", "FRIEND_README.txt"), os.path.join(out, "README.txt"))
os.makedirs("release", exist_ok=True)
zip_path = shutil.make_archive(os.path.join("release", "FishingBot"), "zip", "dist", "FishingBot")
print("built", zip_path, "%.1f MB" % (os.path.getsize(zip_path) / 1e6))
