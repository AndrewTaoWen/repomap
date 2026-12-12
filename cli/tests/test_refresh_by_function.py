"""refresh re-traces only the tests that ran a changed function, like impact picks them, and what it keeps for the
other tests is still right: after the refresh the recording matches a fresh full record of the same code."""
import json, shutil, sys

from conftest import with_lines, git, repomap


def recording(repo):
    return with_lines(json.loads((repo / ".repomap" / "memory.json").read_text()))


def test_a_refresh_matches_a_full_record_after_an_edit_that_moves_lines(shop, tmp_path):
    """apply_coupon grows by two lines, so bulk_discount below it moves down. The tests that ran bulk_discount but
    not apply_coupon are kept, and their lines in discounts.py must move with it."""
    path = shop / "src/shopkit/discounts.py"
    source = path.read_text()
    edited = source.replace("    return subtotal * (1 - COUPONS[code])",
                            "    rate = COUPONS[code]\n    # same result, two lines longer\n"
                            "    return subtotal * (1 - rate)")
    assert edited != source
    path.write_text(edited)
    picked = json.loads(repomap(shop, "impact", "--json"))["tests"]
    refreshed = json.loads(repomap(shop, "refresh", "--json"))
    assert refreshed["retraced"] == len(picked)
    everyone_in_file = {t for t, v in recording(shop)["tests_map"].items()
                        if any(l.startswith("shopkit/discounts.py:") for l in v["lines"])}
    assert len(picked) < len(everyone_in_file), "the edit should leave some tests of discounts.py alone"

    fresh = tmp_path / "fresh"
    shutil.copytree(shop, fresh, symlinks=True, ignore=shutil.ignore_patterns(".repomap"))
    git(fresh, "add", "-A")
    git(fresh, "commit", "-qm", "edited")
    repomap(fresh, "record", "--package", "src/shopkit", "--python", sys.executable)
    after_refresh, after_record = recording(shop), recording(fresh)
    assert {t: sorted(v["lines"]) for t, v in after_refresh["tests_map"].items()} == \
           {t: sorted(v["lines"]) for t, v in after_record["tests_map"].items()}
    assert sorted(map(tuple, after_refresh["edges"])) == sorted(map(tuple, after_record["edges"]))
    assert {k: v["first"] for k, v in after_refresh["functions"].items()} == \
           {k: v["first"] for k, v in after_record["functions"].items()}


def test_file_level_re_traces_every_test_that_ran_the_file(shop):
    path = shop / "src/shopkit/discounts.py"
    path.write_text(path.read_text().replace("item_count >= 10", "item_count > 10"))
    everyone_in_file = {t for t, v in recording(shop)["tests_map"].items()
                        if any(l.startswith("shopkit/discounts.py:") for l in v["lines"])}
    refreshed = json.loads(repomap(shop, "refresh", "--file-level", "--json"))
    assert refreshed["retraced"] == len(everyone_in_file) == 8


def test_a_change_outside_any_function_re_traces_every_test_that_ran_the_file(shop):
    path = shop / "src/shopkit/discounts.py"
    path.write_text(path.read_text().replace("COUPONS = {", "COUPONS = {  # changed at module level\n", 1)
                    if "COUPONS = {" in path.read_text() else "EXTRA = 1\n" + path.read_text())
    everyone_in_file = {t for t, v in recording(shop)["tests_map"].items()
                        if any(l.startswith("shopkit/discounts.py:") for l in v["lines"])}
    refreshed = json.loads(repomap(shop, "refresh", "--json"))
    assert refreshed["retraced"] == len(everyone_in_file)
