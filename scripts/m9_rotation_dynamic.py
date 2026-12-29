"""M09-A03　用獨立解析解與四階參考軌跡核對三軸剛體。"""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_m9 import EXE, Physics


DT = 1/60
IDENTITY = [0, 0, 0, 1]
ZERO = [0, 0, 0]
HALF = [.5, .4, .3]
INERTIA = [.25, .34, .41]  # 3 kg, body dimensions 1 x .8 x .6 m
RECORDS = {}


def scale(x, a):
    return [v*a for v in x]


def add(*vectors):
    return [sum(column) for column in zip(*vectors)]


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def cross(a, b):
    x, y, z = a
    i, j, k = b
    return [y*k-z*j, z*i-x*k, x*j-y*i]


def axis_angle(axis, theta):
    return scale(axis, math.sin(theta/2)/math.hypot(*axis)) + [math.cos(theta/2)]


def multiply(q, r):
    a, b = q[:3], r[:3]
    return add(scale(a, r[3]), scale(b, q[3]), cross(a, b)) + [q[3]*r[3]-dot(a, b)]


def rotate(q, vector):
    return multiply(multiply(q, [*vector, 0]), [-q[0], -q[1], -q[2], q[3]])[:3]


def spin(q, w):
    local = rotate([-q[0], -q[1], -q[2], q[3]], w)
    return rotate(q, [x*i for x, i in zip(local, INERTIA)])


def separation(a, b):
    # Both signs describe the same rotation.
    return 4*math.asin(min(1., min(math.dist(a,b), math.dist(a,scale(b,-1)))/2))


def reference(q, momentum, ticks, fraction=1.):
    # Integrate q'=1/2 [omega_world,0] q using constant world angular momentum.
    # No solver stepper, engine inertia fields or engine output poses are used.
    def rate(u):
        u = scale(u, 1/math.hypot(*u))
        m = rotate([-u[0], -u[1], -u[2], u[3]], momentum)
        w = rotate(u, [v/i for v,i in zip(m,INERTIA)])
        return scale(multiply([*w,0], u), .5)

    h = DT*fraction/16
    for _ in range(ticks*16):
        a = rate(q)
        b = rate(add(q, scale(a,h/2)))
        c = rate(add(q, scale(b,h/2)))
        d = rate(add(q, scale(c,h)))
        q = add(q, scale(add(a,scale(b,2),scale(c,2),d),h/6))
        q = scale(q, 1/math.hypot(*q))
    return q


def box(**extra):
    return {**dict(entity_id="box", mode="dynamic", mass_kg=3, friction=0, restitution=1,
                   shape=dict(kind="box", half_m=HALF), orientation_xyzw=IDENTITY), **extra}


def ball(**extra):
    return {**dict(entity_id="ball", mode="dynamic", mass_kg=1, friction=0, restitution=1,
                   shape=dict(kind="sphere", radius_m=.05)), **extra}


def gates():
    result = [ball(layer=1, mask=2)]
    for name, axis, pivot in (("left",[0,0,1],[-1.5,-.06,0]), ("bottom",[0,-1,0],[-1.5,0,-.06])):
        result.append(box(entity_id=name, mode="kinematic", layer=2, mask=1, position_m=pivot,
                          shape=dict(kind="box", half_m=[1,.01,.01],offset_m=[1,0,0]),
                          orientation_xyzw=axis_angle(axis,-.05), angular_velocity_radps=scale(axis,6)))
    return result


class RigidRotation(unittest.TestCase):
    def balanced(self, frame, eps=1e-7):
        energy = frame["energy"]
        self.assertLessEqual(abs(energy["residual_j"]), eps)
        for name in ("linear_residual", "angular_residual"):
            self.assertLessEqual(math.hypot(*energy[name]), eps)

    def test_principal_axis_and_query(self):
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO,bodies=[box(angular_velocity_radps=[math.pi,0,0])])
            half = sim.step(ticks=30)
            body, = half["bodies"]
            q = body["orientation_xyzw"]
            self.assertLess(separation(q, axis_angle([1,0,0],math.pi/2)), 1e-8)
            probe = dict(query_id="vertical", kind="ray", mode="closest", origin_m=[0,0,1],
                         direction=[0,0,-1], t_min_m=0, t_max_m=2)
            times = []
            for tick, expected in ((0,.7),(30,.6)):
                answer, = sim.query(tick=tick,queries=[probe])["results"]
                hit, = answer["hits"]
                self.assertAlmostEqual(hit["t_m"],expected,delta=1e-8)
                self.assertLess(math.dist(hit["normal"],[0,0,1]),1e-8)
                times.append(hit["t_m"])
            self.assertEqual(sim.inspect()["digest"],half["digest"])
            RECORDS["principal"] = dict(orientation=q, ray_distances_m=times)

    def test_free_rotation_and_replay(self):
        q = axis_angle([1,-2,3],.61)
        w = [.6,1.1,-.9]
        initial = spin(q,w)
        energy = dot(initial,w)/2
        ref = reference(q,initial,120)
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO,bodies=[box(orientation_xyzw=q,angular_velocity_radps=w)])
            sim.step(ticks=60)
            sim.configure(restore_from="island",tick=60,targets=["copy"])
            a, b = sim.step(ticks=60,trace=True,targets=["island","copy"])
            self.assertEqual(a["trace"],b["trace"])
            self.assertEqual(a["digest"],b["digest"])
            body, = a["bodies"]
            final, omega = body["orientation_xyzw"], body["angular_velocity_radps"]
            angular = spin(final,omega)
            error = separation(final,ref)
            self.assertAlmostEqual(math.hypot(*final),1.,delta=1e-11)
            self.assertLess(math.dist(angular,initial),1e-8)
            self.assertLess(abs(dot(angular,omega)/2-energy),1e-8)
            self.assertLess(error,.001)
            self.balanced(a)
            RECORDS["free"] = dict(initial_angular_nms=initial,final_angular_nms=angular,
                kinetic_delta_j=dot(angular,omega)/2-energy,orientation_error_rad=error,
                reference_xyzw=ref,final_xyzw=final,replayed_ticks=len(a["trace"]),digest=a["digest"])

    def test_eccentric_elastic_strike(self):
        # Rotating the body about X leaves the face normal unchanged. Resolve
        # the angular contribution in its inclined principal-axis frame.
        q = axis_angle([1,0,0],math.pi/4)
        impulse = 4/(1+1/3+.005/INERTIA[1]+.045/INERTIA[2])
        struck = box(orientation_xyzw=q)
        incoming = ball(position_m=[-.55,.2,.1], velocity_mps=[2,0,0])
        expected = [0,.1*impulse,-.2*impulse]
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO,bodies=[struck,incoming])
            frame = sim.step()
            bodies = {b["entity_id"]: b for b in frame["bodies"]}
            obj = bodies["box"]
            angular = spin(obj["orientation_xyzw"],obj["angular_velocity_radps"])
            self.assertLess(math.dist(obj["velocity_mps"],[impulse/3,0,0]),1e-7)
            self.assertLess(math.dist(bodies["ball"]["velocity_mps"],[2-impulse,0,0]),1e-7)
            self.assertLess(math.dist(angular,expected),1e-7)
            self.assertLess(separation(obj["orientation_xyzw"],reference(q,expected,1)),1e-4)
            self.balanced(frame)
            RECORDS["impact"] = dict(expected_impulse_ns=impulse,actual_impulse_ns=obj["velocity_mps"][0]*3,
                                      spin_nms=angular, residual_j=frame["energy"]["residual_j"])

    def test_two_doors(self):
        for backend in ("sweep","reference","block"):
            for reverse in (False,True):
                with self.subTest(backend=backend,reverse=reverse), Physics() as sim:
                    scene = gates()
                    sim.configure(gravity_mps2=ZERO,backend=backend,bodies=scene[::-1] if reverse else scene)
                    result = sim.step()
                    hits = [e for e in result["events"] if "normal_impulse_ns" in e]
                    self.assertEqual(len(hits),2)
                    self.assertEqual({tuple(sorted(e["pair"])) for e in hits},{("ball","bottom"),("ball","left")})
                    for hit in hits:
                        self.assertAlmostEqual(hit["time_s"],DT/2,delta=1e-8)
                        self.assertAlmostEqual(hit["normal_impulse_ns"],18.,delta=1e-5)
                    target, = [b for b in result["bodies"] if b["entity_id"]=="ball"]
                    self.assertLess(math.dist(target["velocity_mps"],[0,18,18]),1e-5)
                    self.assertLess(math.dist(target["position_m"],[0,.15,.15]),1e-6)
                    self.assertAlmostEqual(result["energy"]["platform_work_j"],324,delta=.001)
                    self.balanced(result,.001)
                    RECORDS[f"doors_{backend}_{int(reverse)}"] = dict(
                        times_s=[e["time_s"] for e in hits], velocity_mps=target["velocity_mps"],
                        platform_work_j=result["energy"]["platform_work_j"])

    def test_equal_tilt_face_impact(self):
        q = axis_angle([1,0,0],math.pi/4)
        a = box(entity_id="a", orientation_xyzw=q, position_m=[-1.02,0,0], velocity_mps=[2,0,0])
        b = box(entity_id="b", orientation_xyzw=q)
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO,bodies=[a,b])
            frame = sim.step()
            hit, = [e for e in frame["events"] if "normal_impulse_ns" in e]
            self.assertAlmostEqual(hit["time_s"],.01,delta=1e-8)
            self.assertAlmostEqual(hit["normal_impulse_ns"],6.,delta=1e-6)
            self.assertLess(math.dist(hit["point_m"],[-.5,0,0]),1e-7)
            angular = []
            for body in frame["bodies"]:
                target = 0 if body["entity_id"]=="a" else 2
                self.assertLess(math.dist(body["velocity_mps"],[target,0,0]),1e-7)
                angular.append(math.hypot(*body["angular_velocity_radps"]))
                self.assertLess(angular[-1],1e-7)
                self.assertLess(separation(q,body["orientation_xyzw"]),1e-8)
            self.balanced(frame)
            RECORDS["face"] = dict(impact_time_s=hit["time_s"],point_m=hit["point_m"],
                                   angular_rates_radps=angular,impulse_ns=hit["normal_impulse_ns"])

    def test_precessing_collision(self):
        # The closest feature remains the +X face up to first contact.
        omega = [.4,.8,1.1]
        center = [.55195,-.23,.11]
        momentum = spin(IDENTITY,omega)
        lo, hi = 0., 1.
        for _ in range(40):
            mid = (lo+hi)/2
            q = reference(IDENTITY,momentum,1,mid)
            local = rotate([-q[0],-q[1],-q[2],q[3]],center)
            self.assertLess(abs(local[1]),HALF[1])
            self.assertLess(abs(local[2]),HALF[2])
            if local[0] > HALF[0]+.05:
                lo = mid
            else:
                hi = mid
        self.assertTrue(0 < lo < hi < 1)
        normal = rotate(q,[1,0,0])
        point = add(center,scale(normal,-.05))
        m = rotate([-q[0],-q[1],-q[2],q[3]],momentum)
        w = [v/i for v,i in zip(m,INERTIA)]
        speed = local[2]*w[1]-local[1]*w[2]
        self.assertGreater(speed,.2)
        j = 2*speed/(1+1/3+local[2]**2/INERTIA[1]+local[1]**2/INERTIA[2])
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO,bodies=[box(angular_velocity_radps=omega),ball(position_m=center)])
            frame = sim.step()
            hit, = [e for e in frame["events"] if "normal_impulse_ns" in e]
            self.assertAlmostEqual(hit["time_s"],mid*DT,delta=1e-7)
            self.assertLess(math.dist(hit["point_m"],point),1e-7)
            self.assertAlmostEqual(hit["normal_impulse_ns"],j,delta=1e-6)
            bodies = {b["entity_id"]:b for b in frame["bodies"]}
            bb, sphere = bodies["box"], bodies["ball"]
            v = sphere["velocity_mps"]
            self.assertLess(math.dist(v,scale(normal,j)),1e-6)
            self.assertLess(math.dist(scale(bb["velocity_mps"],3),scale(v,-1)),1e-7)
            # After the hit both centres move along parallel lines. The sphere
            # has no spin; only its lever arm contributes orbital momentum.
            spin_after = spin(bb["orientation_xyzw"],bb["angular_velocity_radps"])
            end = add(spin_after,cross(sphere["position_m"],v),cross(bb["position_m"],scale(bb["velocity_mps"],3)))
            self.assertLess(math.dist(end,momentum),1e-7)
            self.balanced(frame)
            RECORDS["precessing_hit"] = dict(impact_time_s=hit["time_s"],reference_time_s=mid*DT,
                impulse_ns=hit["normal_impulse_ns"],reference_impulse_ns=j,
                angular_residual_nms=math.dist(end,momentum),energy_residual_j=frame["energy"]["residual_j"])

    def test_oblique_full_turn(self):
        # Rotate the entire canonical thin-door fixture 45 degrees around X.
        c = math.sqrt(.5)
        gate = box(entity_id="gate", mode="kinematic", response="sensor",
                   shape=dict(kind="box", half_m=[1,.01,.01],offset_m=[1,0,0]),
                   orientation_xyzw=axis_angle([1,0,0],math.pi/4),
                   angular_velocity_radps=scale([0,-c,c],math.tau/DT))
        hit = ball(mode="static",position_m=[0,1.5*c,1.5*c])
        miss = ball(entity_id="miss",mode="static",position_m=[1.6,1.6*c,1.6*c])
        with Physics() as sim:
            initial = sim.configure(gravity_mps2=ZERO,bodies=[gate,hit,miss])
            request = dict(query_id="oblique", kind="sweep", mode="all", shape=gate["shape"],
                           orientation_xyzw=gate["orientation_xyzw"], rotation_axis_world=[0,-c,c],
                           angle_rad=math.tau, duration_s=DT, origin_m=ZERO,delta_m=ZERO)
            answer, = sim.query(exclude=["gate"],queries=[request])["results"]
            self.assertEqual(answer["motion"]["orientation_xyzw"],gate["orientation_xyzw"])
            self.assertNotIn("yaw_rad",answer["motion"])
            witness, = answer["hits"]
            self.assertEqual(witness["entity_id"],"ball")
            self.assertEqual(sim.inspect()["digest"],initial["digest"])
            frame = sim.step()
            events = frame["events"]
            self.assertEqual([e["kind"] for e in events],["trigger.enter","trigger.exit"])
            for event in events:
                self.assertEqual(set(event["pair"]),{"gate","ball"})
            angles = [event["time_s"]*math.tau/DT for event in events]
            target = math.acos(.06/1.5)
            self.assertAlmostEqual(angles[0],target,delta=1e-6)
            self.assertAlmostEqual(angles[1],math.pi-target,delta=1e-6)
            self.assertAlmostEqual(witness["fraction"]*math.tau,angles[0],delta=1e-7)
            self.assertLess(math.dist(witness["point_m"],events[0]["point_m"]),1e-7)
            lo, hi = witness["time_interval_s"]
            self.assertTrue(lo <= target*DT/math.tau <= hi)
            RECORDS["oblique"] = dict(enter_exit_rad=angles,expected_first_rad=target,
                                       query_fraction=witness["fraction"],query_interval_s=[lo,hi],
                                       query_point_m=witness["point_m"],event_point_m=events[0]["point_m"])

    def test_exhausted_budget(self):
        with Physics() as sim:
            state = sim.configure(gravity_mps2=ZERO,bodies=gates(),budget=1)
            sim.configure(gravity_mps2=ZERO,bodies=[box()],targets=["other"])
            with self.assertRaisesRegex(RuntimeError,"PHYSICS_UNRESOLVED"):
                sim.step()
            after = sim.inspect()
            self.assertEqual(after["digest"],state["digest"])
            self.assertEqual(after["revision"],state["revision"])
            self.assertEqual(after["tick"],0)
            self.assertEqual(after["events"],[])
            self.assertEqual(sim.step(targets=["other"])["tick"],1)
            RECORDS["rollback"] = dict(before=state["digest"],after=after["digest"],events=after["events"],
                                       other_tick=1,failed_tick=after["tick"])

    def test_bad_orientation(self):
        with Physics() as sim:
            for pose in ([0]*4,[0,0,0,2],[0,0,1]):
                with self.assertRaisesRegex(RuntimeError,"INVALID_ARGUMENT"):
                    sim.configure(bodies=[box(orientation_xyzw=pose)])
            with self.assertRaisesRegex(RuntimeError,"INVALID_ARGUMENT"):
                sim.configure(bodies=[box(yaw_rad=.1)])
            legacy = box(angular_velocity_radps=[1,0,0])
            del legacy["orientation_xyzw"]
            with self.assertRaisesRegex(RuntimeError,"CAPABILITY_UNAVAILABLE"):
                sim.configure(bodies=[legacy])
            RECORDS["invalid"] = dict(invalid_argument=4,capability_unavailable=1)

    def test_rotation_budget(self):
        with Physics() as sim:
            initial = sim.configure(bodies=[box(angular_velocity_radps=[4000,5000,0])],gravity_mps2=ZERO)
            with self.assertRaisesRegex(RuntimeError,"ROTATION_BUDGET"):
                sim.step()
            after = sim.inspect()
            self.assertEqual(initial["revision"],after["revision"])
            self.assertEqual(initial["digest"],after["digest"])
            self.assertEqual(after["events"],[])
            self.assertEqual(after["tick"],0)
            RECORDS["rotation_budget"] = dict(before=initial["digest"],after=after["digest"],
                                               events=after["events"],tick=after["tick"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    if not EXE.is_file() or args.output.exists():
        parser.error("Use B3D_M9_EXE and choose a new output directory")
    args.output.mkdir(parents=True)
    os.environ["M9_EVIDENCE_DIR"] = str(args.output)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(RigidRotation))
    if not result.wasSuccessful() or result.skipped:
        raise SystemExit(1)
    summary = dict(host_sha256=sha256(EXE.read_bytes()).hexdigest(),
                   native_sha256=sha256((args.output/"native.jsonl").read_bytes()).hexdigest(),
                   cases=RECORDS)
    (args.output/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf8",newline="\n")
