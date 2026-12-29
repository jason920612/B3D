"""以同一原生建置讀回 M18-A04 的已提交畫面。"""
from hashlib import sha256
import json
import subprocess


def verify_pixels(pinned, colored, opened):
    # Ignore the BMP alpha byte. A change caused by camera drift, HUD, or an
    # unrelated entity would not share the door material's exact pixel mask.
    def mask(a, b):
        return bytes(a[i:i+3] != b[i:i+3] for i in range(0, len(a), 4))

    material = mask(pinned, colored)
    lifted = mask(colored, opened)
    assert material == lifted == mask(pinned, opened)
    assert sum(material) > 1000
    return dict(material_pixels=sum(material), opened_pixels=sum(lifted))


def verify_frames(out, binary, backend, root, call, instances, fixed, separate,
                  baseline, material, collision, open_tick):
    player = binary.with_name("b3d-island" + binary.suffix)
    evidence = dict(backend=backend, player_sha256=sha256(player.read_bytes()).hexdigest(), frames={})

    def render(label, instance, digest, tick):
        image = out / (label + ".bmp")
        args = [str(player), "--snapshot", "--root", str(root), "--instance", instance,
                "--backend", backend, "--capture", str(image), "--capture-tick", str(tick)]
        proc = subprocess.run(args, encoding="utf8", capture_output=True, timeout=120)
        assert proc.returncode == 0, (args, proc.stdout, proc.stderr)
        frame = json.loads(proc.stdout)
        renderer = frame["renderer"]
        assert renderer["backend"] == backend and not renderer["fallbacks"]
        assert not renderer["device"]["software"]
        assert renderer["frames"] == 1 and not renderer["capture"]["hud"]
        assert frame["manifest_digest"] == digest and frame["instance_id"] == instance
        assert frame["tick"] == renderer["capture"]["tick"] == tick
        data = image.read_bytes()
        assert sha256(data).hexdigest() == renderer["capture"]["sha256"]
        assert data[:2] == b"BM" and len(data) == 54 + 960*540*4
        evidence["frames"][label] = frame
        assert call("play.entities", instance, expected_tick=tick,
                    entity_ids=["tower_door"])["manifest_digest"] == digest
        return data[54:]

    # Stop one step before the bot's actual interaction. Fork this exact state
    # with save/restore, without rewriting a session or synthesising camera poses.
    ready = open_tick - 1
    call("play.step", separate, ticks=2)
    for instance in (fixed, separate):
        result = call("play.run", instance, ticks=ready-2, expected_tick=2, trace=False)
        assert result["tick"] == ready and result["observation"]["target"] == "tower_door"
    save = call("play.save", fixed)
    follow = call("play.restore", save["snapshot_id"], mode="headless")["instance_id"]
    instances.append(follow)
    call("play.update", follow, target_tick=open_tick, manifest_digest=material)
    before = render("before", follow, baseline, ready)
    assert render("pinned-before", fixed, baseline, ready) == before
    for instance in (fixed, follow, separate):
        call("play.step", instance, ticks=1, expected_tick=ready)
    pinned = render("pinned", fixed, baseline, open_tick)
    assert pinned == before
    colored = render("material", follow, material, open_tick)
    assert render("collision", separate, collision, open_tick) == colored
    call("play.update", follow, target_tick=open_tick+1, manifest_digest=collision,
         expected_error="REVISION_CONFLICT")
    call("player.bind", follow, player_id="p1", controller="cli", until_tick=open_tick+5)
    call("input.submit", follow, player_id="p1", input_seq=1, target_tick=open_tick+1,
         actions=[dict(action="interact", value=True)])
    call("play.step", follow, ticks=1, expected_tick=open_tick)
    opened = render("opened", follow, material, open_tick+1)
    shell = call("play.entities", follow, expected_tick=open_tick+1, entity_ids=["tower_door"])
    evidence["opened"] = shell["entities"]["tower_door"]
    assert evidence["opened"]["collision"]["center_m"][2] > 5

    frames = evidence["frames"]
    assert all(row["camera"] == frames["material"]["camera"] for row in frames.values())
    evidence.update(verify_pixels(pinned, colored, opened))
    (out / "readback.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    return evidence
