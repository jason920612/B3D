"""CPU-only diagnostic movie of a saved M09 route. Needs Pillow and ffmpeg."""
import argparse
import json
import math
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

W, H = 1120, 630
PAPER, MUTED, MINT, GOLD, INK = "#edf5fa", "#9cacc7", "#77ead8", "#ffbb66", "#0b1122"


def font(sz):
    for face in ("DejaVuSans.ttf", "arial.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(face, sz)
        except OSError:
            pass
    raise RuntimeError("Install DejaVu Sans, Arial or Liberation Sans")


TITLE, SUB, LABEL = font(28), font(20), font(16)


def render(data, hz, out):
    frames = data["frames"]
    assert len(frames) == 634 and hz in (30, 60)
    every = 60 // hz
    positions = [f["bodies"][j]["position_m"] for f in frames for j in [0, -1]]
    lo = min(x for x, _, _ in positions) - 2
    hi = max(x for x, _, _ in positions) + 2

    cmd = ["ffmpeg", "-n", "-v", "error", "-threads", "1",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(hz),
           "-i", "-", "-an", "-c:v", "libx264", "-threads", "1", "-crf", "18",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for i in range(every-1, len(frames), every):
            f = frames[i]
            tick = i+1
            control = f["bodies"][0]["control"]
            stage = ("BRAKE" if tick >= 395 else "DRIVE" if tick >= 215 else
                     "PUSH" if control["pushed_body_id"] else "AIR" if not control["grounded"]
                     else "FERRY" if control["support_id"] == "ferry" else "WALK")
            target = 0 if tick < 215 else -1
            body = f["bodies"][target]
            speed = math.sqrt(sum(v*v for v in body["velocity_mps"]))
            camera = body["position_m"][0]
            im = Image.new("RGB", (W, H), INK)
            draw = ImageDraw.Draw(im)

            def text(x, y, label, color=PAPER, face=LABEL):
                draw.text((x,y), label, font=face, fill=color)

            def line(x, y, end, bottom, color, width=1):
                draw.line((x, y, end, bottom), fill=color, width=width)

            def project(x, z):
                return (W * .40 + 76*(x-camera), 400-76*z)

            for x in range(math.floor(camera)-5, math.ceil(camera)+10):
                sx, _ = project(x, 0)
                line(sx, 115, sx, 451, "#192943")
                if x % 2 == 0:
                    text(sx-7, 115, f"{x}", MUTED)
            for z in range(4):
                _, sy = project(0, z)
                line(0, sy, W, sy, "#293e59")
            for j in [*range(1, len(f["bodies"])-1), -1, 0]:
                obj = f["bodies"][j]
                x, y, z = obj["position_m"]
                sx, sy = project(x, z)
                if j == 0:
                    draw.rounded_rectangle((sx-23, sy-68, sx+23, sy+68), radius=22, fill=MINT)
                    draw.rounded_rectangle((sx-2, sy-44, sx+21, sy-29), 7, INK)
                    text(sx-29, sy-91, "PILOT", MINT)
                elif j == -1:
                    draw.rounded_rectangle((sx-133,sy-17,sx+133,sy+17), 10, GOLD)
                    draw.polygon([(sx-42,sy-21),(sx-24,sy-45),(sx+18,sy-45),(sx+41,sy-21)], GOLD)
                    for wx in [sx-94,sx+94]:
                        draw.ellipse((wx-21,sy+1,wx+21,sy+43), INK, GOLD, 3)
                else:
                    ex, _, ez = obj["shape"]["half_m"]
                    color = {5: "#247d79", 7: GOLD, 8: "#ee616b"}.get(j, "#436586")
                    draw.rectangle((sx-ex*76,sy-ez*76,sx+ex*76,sy+ez*76), fill=color)
                    line(sx-ex*76,sy-ez*76,sx+ex*76,sy-ez*76,PAPER,2)
                    if j == 7:
                        text(sx-25, sy-10, "CARGO", INK)
            draw.rectangle((0,0,W,109), fill=INK)
            draw.rectangle((0,494,W,H), fill=INK)
            text(36,23,"M09    /    CONTACT LAB", PAPER,TITLE)
            text(36,67,"X-Z  PROJECTION     |     SCHEMATIC SHAPES     |     METRES", MUTED)
            text(660,27,stage,GOLD,TITLE)
            text(850,27,f"{speed:5.2f} m/s",MINT,TITLE)
            text(660,67,f"STEP  {tick:03d} / 634        {tick/60:05.2f} s        {hz} FPS", MUTED)
            text(36,503,"PILOT",MINT)
            text(36,534,"CAR",GOLD)
            for j, y, color in [(0,514,MINT),(-1,545,GOLD)]:
                def track(k):
                    return 125 + 950*(frames[k]["bodies"][j]["position_m"][0]-lo)/(hi-lo)
                x = track(i)
                line(125,y,1075,y,"#263b54",3)
                line(track(0),y,x,y,color,4)
                draw.ellipse((x-6,y-6,x+6,y+6),color)
            text(36,582,f"{f['stats'].get('solver_id', 'projected.sor.1')}    /    {f['stats']['candidate_pairs']} candidate pairs", MUTED)
            text(715,582,"STATE    "+f["digest"][:22],PAPER)
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fps", type=int, choices=[30,60], default=30)
    args = parser.parse_args()
    render(json.loads(args.history.read_bytes()), args.fps, args.output)
