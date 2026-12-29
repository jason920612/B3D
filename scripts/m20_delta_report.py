"""核對兩次升級的雙平台傳輸報告，與離線產生的候選檔交叉比對。"""
from hashlib import sha256
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"


def check(value, label):
    if not value:
        raise ValueError(label)


def summary():
    candidate = json.loads((REPORTS / "unsigned/candidate.json").read_bytes())
    checked = set()
    result = dict(scope="source-only local HTTP loopback with temporary TUF signatures", transitions={})
    for label in ("seawall", "foundry"):
        cases = {}
        transition = dict(full_bytes=0, delta_bytes=0, platforms=cases)
        for host in ("win", "linux"):
            raw = (REPORTS / f"{label}-{host}.json").read_bytes()
            r = json.loads(raw)
            check(r["passed"] and r["platform"] == ("windows-x64" if host == "win" else "linux-x64"), label)
            for field in ("source_index", "target_index"):
                check(transition.setdefault(field, r[field]) == r[field], field)
            totals = {}
            for product, versions in r["products"].items():
                full, patch = versions["original"], versions["delta"]
                check(full["byte_equal"] and patch["byte_equal"] and
                      full["target_sha256"] == patch["target_sha256"] and
                      patch["target_bytes"] < full["target_bytes"], product)
                item, = patch["observed_requests"]
                digest, name = Path(item["path"]).name.split(".", 1)
                check(item["size"] == patch["target_bytes"] and item["status"] == 200, name)
                if label == "seawall":
                    info = candidate["targets"][name]
                    check(info["sha256"] == digest == sha256((REPORTS/"unsigned"/name).read_bytes()).hexdigest()
                          and info["length"] == item["size"] and info["target_sha256"] == patch["target_sha256"],
                          "local candidate")
                    checked.add(name)
                totals[product] = dict(full_bytes=full["target_bytes"], delta_bytes=patch["target_bytes"],
                                       target_sha256=patch["target_sha256"], delta_sha256=digest)
                transition["full_bytes"] += full["target_bytes"]
                transition["delta_bytes"] += patch["target_bytes"]
            fail = r["fallback"]
            check(fail["bad_auth"]["target_requests"] == 0 and not fail["both_damaged"]["published"]
                  and all(fail[k]["byte_equal"] for k in ("damaged", "missing", "invalid_recipe")), "fallback")
            cases[r["platform"]] = dict(products=totals, report_sha256=sha256(raw).hexdigest(),
                damaged_delta_plus_full=fail["damaged"]["target_bytes"], host=r["host"], zlib=r["zlib"])
        result["transitions"][label] = transition
    check(len(checked) == 8 and checked == set(candidate["targets"]), "eight unsigned candidates")
    return result


if __name__ == "__main__":
    path = ROOT / "docs/game/M20_DELTA.json"
    result = summary()
    if sys.argv[1:] == ["--write"]:
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n")
    check(json.loads(path.read_bytes()) == result, "summary")
    for label, row in result["transitions"].items():
        print(label, row["full_bytes"], row["delta_bytes"],
              f"{100 * (1-row['delta_bytes']/row['full_bytes']):.2f}%")
