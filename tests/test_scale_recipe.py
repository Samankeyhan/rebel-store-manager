"""python -m tools.scale_recipe (accounting-rules section 28): a preview prints every line and writes nothing; --apply refuses while the
app runs, backs up first, changes only the recipes in one audited transaction and rolls back when a proof fails; a second run is refused;
the last message asks for a stock count. Fictional data in temporary files only."""

import hashlib
import json
from pathlib import Path

import pytest

import tools.scale_recipe.__main__ as cli
from db.connection import get_connection
from db.errors import ConflictError, NotFoundError, ValidationError
from db.recipe_scaling import parse_factor, plan_scale, rows_but_the_amounts, scale_recipe
from db.recipes import recipe_costs
from tests.units_shop import BAG, INK, WRAP, database, play


@pytest.fixture
def shop(tmp_path):
    folder = tmp_path / "shop"
    folder.mkdir()
    return play(database(folder / "shop.db"), small=True)


def run(path, *args, server=lambda path: None, **more):
    lines: list[str] = []
    code = cli.main(["--db", str(path), "--material", str(INK), "--factor", "0.5", *args], out=lambda line="": lines.append(str(line)),
                    server_check=server, **more)
    return code, "\n".join(lines)


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def amounts(path, material=INK) -> list[float]:
    conn = get_connection(str(path))
    try:
        return [r[0] for r in conn.execute("SELECT quantity_needed FROM product_recipe WHERE material_id = ? ORDER BY id", (material,))]
    finally:
        conn.close()


def test_a_preview_shows_every_line_and_writes_nothing(shop):
    before = sha(shop)
    code, text = run(shop, "--preview")
    assert code == 0 and sha(shop) == before
    assert "PREVIEW ONLY" in text and "Recipe lines   : 2" in text and "The database file is unchanged." in text
    assert "0.5 -> 0.25" in text and "7 -> 3.5" in text and "«Fictional CD»" in text and "«Fictional Poster»" in text
    assert "NOW COUNT" not in text and not (Path(shop).parent / "backups").exists()


def test_apply_changes_the_recipes_and_nothing_else_and_asks_for_a_count(shop):
    conn = get_connection(shop)
    rest, costs, other = rows_but_the_amounts(conn, INK), recipe_costs(conn), amounts(shop, WRAP)
    conn.close()
    code, text = run(shop, "--apply")
    assert code == 0, text
    assert amounts(shop) == [0.25, 3.5] and amounts(shop, WRAP) == other
    conn = get_connection(shop)
    try:
        assert rows_but_the_amounts(conn, INK) == rest
        assert all(after["recipe_cost"] < costs[product]["recipe_cost"] for product, after in recipe_costs(conn).items())
        log = conn.execute("SELECT action, actor, before_json, after_json FROM audit_log WHERE operation = 'scale_recipe' ORDER BY id").fetchall()
    finally:
        conn.close()
    assert [(r["action"], json.loads(r["before_json"]), json.loads(r["after_json"])) for r in log] == [
        ("UPDATE", {"quantity_needed": 0.5}, {"quantity_needed": 0.25}), ("UPDATE", {"quantity_needed": 7}, {"quantity_needed": 3.5})]
    assert all("scale_recipe" in r["actor"] for r in log)
    (made,) = (Path(shop).parent / "backups").rglob("pre-scale-recipe-*.db")
    assert amounts(made) == [0.5, 7]
    last = text.splitlines()[-3:]
    assert last[0].startswith("NOW COUNT «Material 23» AND RECORD A STOCK COUNT") and "probably MORE" in text.splitlines()[-1]


def test_the_same_factor_twice_is_refused_unless_asked_for(shop):
    assert run(shop, "--apply")[0] == 0
    code, text = run(shop, "--apply")
    assert code == 1 and "already multiplied by 0.5" in text and amounts(shop) == [0.25, 3.5]
    assert run(shop, "--preview", "--again")[0] == 0
    assert run(shop, "--apply", "--again")[0] == 0 and amounts(shop) == [0.125, 1.75]
    conn = get_connection(shop)
    try:
        assert plan_scale(conn, INK, 2)["lines"][0]["after"] == 0.25  # another factor (here: the way back) is fine
        assert plan_scale(conn, WRAP, 0.5)["lines"]  # and so is another material
    finally:
        conn.close()


@pytest.mark.parametrize("factor", ["0", "-0.5", "0.09", "10.1", "1000", "0.001", "1", "1.0", "half", "nan", "inf", ""])
def test_a_factor_outside_the_sane_range_is_refused(shop, factor):
    before = sha(shop)
    lines = []
    assert cli.main(["--db", shop, "--material", "23", f"--factor={factor}", "--apply"], out=lines.append, server_check=lambda p: None) == 1
    assert any(line.startswith("REFUSED") for line in lines) and sha(shop) == before
    with pytest.raises(ValidationError):
        parse_factor(factor)


def test_the_edges_of_the_range_are_allowed():
    assert [str(parse_factor(f)) for f in ("0.1", "10", "0.5", 0.62)] == ["0.1", "10", "0.5", "0.62"]


def test_refusals_of_the_plan(shop):
    conn = get_connection(shop)
    try:
        with pytest.raises(NotFoundError):
            plan_scale(conn, 999, 0.5)
        with pytest.raises(ConflictError, match="No recipe uses"):  # only a kit uses the bags; kits are not recipes
            plan_scale(conn, BAG, 0.5)
        plan = scale_recipe(conn, WRAP, "0.62")
        assert [(line["before"], line["after"]) for line in plan["lines"]] == [(3.3, 2.046), (12.7, 7.874)]  # no binary noise
    finally:
        conn.close()


def test_it_refuses_while_the_app_runs_or_without_a_mode(shop):
    before = sha(shop)
    code, text = run(shop, "--apply", server=lambda path: "the app is running (pid 1, port 8000)")
    assert code == 1 and "the app is running" in text and sha(shop) == before
    with pytest.raises(SystemExit):
        run(shop)
    with pytest.raises(SystemExit):
        run(shop, "--preview", "--apply")
    assert run(Path(shop).parent / "nothing.db", "--preview")[0] == 2


def test_a_failed_check_rolls_everything_back(shop):
    calls = []

    def fails_the_second_time(conn):
        calls.append(1)
        return (["x broke"], {}) if len(calls) == 2 else ([], {"a": "OK"})

    code, text = run(shop, "--apply", check=fails_the_second_time)
    assert code == 1 and "ROLLED BACK" in text and "NOW COUNT" not in text and amounts(shop) == [0.5, 7]


def test_a_database_before_migration_023_cannot_be_scaled(tmp_path):
    code, text = run(database(tmp_path / "old.db", through="022"), "--preview")
    assert code == 2 and "schema 022" in text
