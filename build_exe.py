"""Builds dist/FishingBot/ and release/FishingBot.zip.   Run: python build_exe.py"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
                "--windowed", "--name", "FishingBot",
                "--exclude-module", "cv2",  # only used for replaying clips during development
                "bot.py"], check=True)

out = os.path.join("dist", "FishingBot")
shutil.copy("config.json", out)
shutil.copy("FRIEND_README.txt", os.path.join(out, "README.txt"))
os.makedirs("release", exist_ok=True)
zip_path = shutil.make_archive(os.path.join("release", "FishingBot"), "zip", "dist", "FishingBot")
print("built", zip_path, "%.1f MB" % (os.path.getsize(zip_path) / 1e6))
