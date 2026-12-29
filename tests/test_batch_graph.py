"""驗證批次送交排程器前對上游來源及步驟契約的檢查。"""

from copy import deepcopy
import unittest

from b3d import B3DError
from b3d.batch_graph import normalize


def build(name, **changes):
    return {"id": name, "operation": "world.build", "targets": [name],
            "parameters": {"plan_id": "plan_" + name}, **changes}


def capture(**changes):
    return {"id": "photo", "operation": "view.capture", "targets": ["city_main"],
            "parameters": {}, "after": ["city"], **changes}


class BatchGraphTests(unittest.TestCase):
    def invalid(self, steps):
        with self.assertRaises(B3DError) as ctx:
            normalize(steps)
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")
        return ctx.exception.details

    def test_forward_references_and_capture_plan(self):
        steps = [capture(after=["coast", "city"]), build("city"), build("coast"),
                 capture(id="other", parameters={"angle": "top"}, after=["city", "photo"])]
        original = deepcopy(steps)
        result = normalize(steps)
        self.assertEqual(steps, original)
        self.assertEqual([s["id"] for s in result], ["city", "coast", "photo", "other"])
        self.assertEqual(result[0]["after"], [])
        self.assertEqual(result[2]["after"], ["coast", "city"])
        self.assertEqual(result[2]["parameters"], {"angle": "perspective"})
        self.assertEqual(result[3]["parameters"], {"angle": "top"})
        for step in result[2:]:
            self.assertEqual((step["plan_id"], step["world_id"]), ("plan_city", "city"))

    def test_rejects_ambiguous_writes_and_missing_sources(self):
        for additional in ([build("city")], [build("another", targets=["city"])],
                           [capture(after=[])], [capture(targets=["city"])],
                           [build("coast"), capture(after=["coast"])],
                           [build("coast", after=["city"]), capture(after=["coast"])],
                           [capture(after=["missing"])], [capture(after=["city", "city"])]):
            with self.subTest(steps=additional):
                self.invalid([build("city"), *additional])

    def test_cycle_diagnostics(self):
        details = self.invalid([build("city", after=["photo"]), capture()])
        self.assertEqual(set(details["cycle"]), {"city", "photo"})
        self.assertEqual(details["cycle"][0], details["cycle"][-1])

    def test_step_contracts(self):
        for value in ([], None, {}, [False], [{"id": 1}], [build(" ")],
                      [build("a", operation="script.run")], [build("a", targets=["a", "b"])],
                      [build("a", targets=[""])], [build("a", parameters={})],
                      [build("a", parameters={"plan_id": 1})], [build("a", branch="other")],
                      [build("a", parameters={"plan_id": "p", "extra": 1})],
                      [build("a", after=[{}])], [build("a", after="b")],
                      [build("city"), capture(parameters={"angle": []})],
                      [build("city"), capture(parameters={"path": "file"})]):
            with self.subTest(value=value):
                self.invalid(value)

    def test_long_dependency_chain(self):
        steps = [build(str(i), after=[str(i-1)]) for i in range(2000, 0, -1)]
        ordered = normalize([*steps, build("0")])
        self.assertEqual([step["id"] for step in ordered], list(map(str, range(2001))))
