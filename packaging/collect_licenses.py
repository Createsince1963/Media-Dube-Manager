"""Write the licence files of the build environment into one folder."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.core.licenses import package_texts  # noqa: E402

target = sys.argv[1]
os.makedirs(target, exist_ok=True)
for name, text in package_texts().items():
    with open(os.path.join(target, f"{name}.txt"), "w", encoding="utf-8") as handle:
        handle.write(text)
    print(name)
