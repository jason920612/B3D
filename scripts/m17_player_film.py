"""將 --dock-record 的原生畫面按遊戲步數封成無聲 MP4，並輸出同名 JSON 核對清單。"""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory


HZ = 60
WIDTH, HEIGHT = 960, 540
BMP_BYTES = 54 + WIDTH * HEIGHT * 4


def framebuffer(path):
    # PlayerFrame 寫出的 BMP 由上往下排列。移除標頭後直接送出原始 BGRA 位元組。
    if path.is_symlink() or not path.is_file() or path.stat().st_size != BMP_BYTES:
        raise ValueError(f"無效的原生畫面 {path}")
    data = path.read_bytes()
    if (len(data) != BMP_BYTES or data[:2] != b"BM" or
            struct.unpack_from("<IIIiiHHII", data, 6) !=
            (0, 54, 40, WIDTH, -HEIGHT, 1, 32, 0, BMP_BYTES - 54) or
            struct.unpack_from("<I", data, 2)[0] != BMP_BYTES):
        raise ValueError(f"畫面格式與玩家輸出不符 {path}")
    return data


def record(folder, output, end_tick=None):
    if output.suffix.lower() != ".mp4":
        raise ValueError("輸出副檔名應為 .mp4")
    manifest = output.with_suffix(".json")
    for path in (output, manifest):
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
    frames = {}
    for path in folder.glob("*.bmp"):
        if not re.fullmatch(r"[0-9]+", path.stem) or int(path.stem) in frames:
            raise ValueError(f"無效或重複的步數 {path}")
        frames[int(path.stem)] = path
    ticks = sorted(frames)
    if len(ticks) < 2:
        raise ValueError("需要至少兩張玩家畫面")
    if end_tick is None:
        end_tick = ticks[-1]
    count = end_tick - ticks[0] + 1
    if end_tick < ticks[-1] or count > 36001:
        raise ValueError("結束步不可早於末張畫面，錄影長度限 36,000 步加起始畫面")
    if end_tick - ticks[-1] > 6:
        raise ValueError(f"末張實拍僅至第 {ticks[-1]} 步，距指定結束步超過 6 步，錄影不完整")

    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as stage:
        # 用相對 ASCII 名稱配合舊版 FFmpeg，保留呼叫者的中文路徑。
        movie = Path(stage) / "film.mp4"
        cmd = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
               "-s", f"{WIDTH}x{HEIGHT}", "-r", str(HZ), "-i", "pipe:0", "-an",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "2",
               "-preset", "veryfast", "-crf", "16", "-movflags", "+faststart", movie.name]
        rows = []
        with subprocess.Popen(cmd, cwd=stage, stdin=subprocess.PIPE) as encoder:
            with encoder.stdin as stream:
                for tick, next_tick in zip(ticks, ticks[1:] + [end_tick + 1]):
                    data = framebuffer(frames[tick])
                    rows.append({"tick": tick, "file": frames[tick].name,
                                 "sha256": sha256(data).hexdigest(), "hold_ticks": next_tick - tick})
                    for _ in range(next_tick - tick):
                        stream.write(memoryview(data)[54:])
            if encoder.wait():
                raise subprocess.CalledProcessError(encoder.returncode, cmd)
        probe = subprocess.check_output(["ffprobe", "-v", "error", "-count_frames",
                                         "-show_streams", "-of", "json", movie.name], cwd=stage)
        video, = json.loads(probe)["streams"]
        duration = int(video["duration_ts"]) * Fraction(video["time_base"])
        if (video["codec_type"] != "video" or video["codec_name"] != "h264" or
                (video["width"], video["height"]) != (WIDTH, HEIGHT) or
                int(video["nb_read_frames"]) != count or Fraction(video["avg_frame_rate"]) != HZ
                or duration != Fraction(count, HZ)):
            raise ValueError("影片解碼後的畫面數、時長或格式不符")
        report = {"movie": output.name, "sha256": sha256(movie.read_bytes()).hexdigest(),
                  "width": WIDTH, "height": HEIGHT, "audio": False, "tick_hz": HZ,
                  "first_tick": ticks[0], "last_tick": end_tick, "decoded_frames": count,
                  "duration_seconds": float(duration), "source_frames": len(rows),
                  "frames_sha256": sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
                  "frames": rows}
        with output.open("xb") as dst, movie.open("rb") as src:
            shutil.copyfileobj(src, dst)
        with manifest.open("x", encoding="utf-8", newline="\n") as dst:
            json.dump(report, dst, indent=2, ensure_ascii=False)
            dst.write("\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputdir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--end-tick", type=int, help="末張畫面持續至此步（含），最多延長 6 步，預設為最後一筆實拍步數")
    args = parser.parse_args()
    report = record(args.inputdir, args.output, args.end_tick)
    print(json.dumps({k: v for k, v in report.items() if k != "frames"}))
