"""獨立的單一建置程序。"""
from pathlib import Path
import sys

from . import tasks


if __name__ == "__main__":
    tasks.run(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0)
