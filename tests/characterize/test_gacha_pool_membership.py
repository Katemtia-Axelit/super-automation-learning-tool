"""Pool detail membership: real draw eligibility + exact half-open boundaries.

Issue #96 contract exercised here (synthetic SQLite + both real Flask entry
points, legacy ``server/backend_api.py`` and factory ``run_app.py``):

1. **Exact boundaries** ``[0,15)`` fragment, ``[15,45)`` tomato,
   ``[45, ...)`` deep -- 15 minutes is tomato, 45 is deep. A NULL duration
   keeps the historical 0-minute behaviour (fragment).
2. **Real eligibility**: ``GET /api/gacha/pools/detail`` uses the same
   predicate as an actual draw, so a future ``next_available_at``, a
   discarded, a completed or a locked task never appears as eligible, while
   a due ``next_available_at`` and a NULL ``in_discard_pile`` task do.
3. **No detail fallback**: an empty in-range pool stays empty.
4. **Draw fallback is not duplicated**: the actual draw keeps its existing
   fallback, and the fallback card still lands in exactly one detail pool.

Every mutation lives in a fresh synthetic SQLite fixture under a temp
directory; no real ``data/``, ``src/notes/**`` or ``config/config.json`` is
ever touched.
"""
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sandbox_env import available_port, server
from test_http_characterization import make_fixture, request_json

#: Both real entry points must agree.
MODES = ("legacy", "factory")

POOL_IDS = ("fragment", "tomato", "deep")


def _insert_task(db, task):
    """Insert one explicit fixture task.

    ``task`` keys: ``id``, ``name``, ``estimated_time`` plus any optional
    column override (``next_available_at``, ``in_discard_pile``,
    ``completed``, ``is_unlocked`` ...). Defaults match an unlocked,
    available, not-discarded task.
    """
    record = {
        "category": "daily",
        "priority": 5,
        "is_unlocked": 1,
        "completed": 0,
        "in_discard_pile": 0,
        "draw_count_today": 0,
        "refusal_count": 0,
    }
    record.update(task)
    columns = list(record.keys())
    db.execute(
        "INSERT INTO tasks (" + ",".join(columns) + ") VALUES ("
        + ",".join("?" for _ in columns) + ")",
        [record[column] for column in columns],
    )


def _reset_tasks(root, tasks):
    """Replace the seeded tasks with an explicit, deterministic fixture."""
    db_path = root / "data" / "synthetic.sqlite3"
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("DELETE FROM task_dependencies")
        db.execute("DELETE FROM task_tags")
        db.execute("DELETE FROM tasks")
        db.execute("DELETE FROM gacha_records")
        db.execute("DELETE FROM task_rejection_log")
        for task in tasks:
            _insert_task(db, task)
        db.commit()
    return db_path


def _task(task_id, name, minutes, **overrides):
    return dict(id=task_id, name=name, estimated_time=minutes, **overrides)


def _pool_ids(pools):
    return {pool_id: {task["id"] for task in pools[pool_id]["tasks"]}
            for pool_id in POOL_IDS}


class PoolDetailMembershipTests(unittest.TestCase):
    """Same assertions on both entry points, each with its own database."""

    def _detail(self, root, port):
        with server(root, self.mode, port) as base:
            code, pools = request_json(base, "/api/gacha/pools/detail")
        self.assertEqual(code, 200, pools)
        self.assertEqual(sorted(pools.keys()), sorted(POOL_IDS), pools)
        return pools

    def _run(self, prefix, rows):
        with TemporaryDirectory(prefix=prefix) as temp:
            port = available_port()
            root = make_fixture(Path(temp), port)
            _reset_tasks(root, rows)
            return self._detail(root, port)

    def test_exact_half_open_boundaries(self):
        """0/14/NULL -> fragment, 15/44 -> tomato, 45/90 -> deep."""
        for mode in MODES:
            with self.subTest(mode=mode):
                self.mode = mode
                pools = self._run(
                    "lt_pool_bounds_",
                    [
                        _task(1, "zero", 0),
                        _task(2, "fourteen", 14),
                        _task(3, "fifteen", 15),
                        _task(4, "fortyfour", 44),
                        _task(5, "fortyfive", 45),
                        _task(6, "ninety", 90),
                        _task(7, "null-duration", None),
                    ],
                )
                ids = _pool_ids(pools)
                self.assertEqual(ids["fragment"], {1, 2, 7}, pools)
                self.assertEqual(ids["tomato"], {3, 4}, pools)
                self.assertEqual(ids["deep"], {5, 6}, pools)

    def test_ineligible_tasks_are_absent_everywhere(self):
        """Pool detail must apply the same eligibility predicate as a draw."""
        now = datetime.now()
        future = (now + timedelta(days=3)).isoformat()
        past = (now - timedelta(days=3)).isoformat()
        for mode in MODES:
            with self.subTest(mode=mode):
                self.mode = mode
                pools = self._run(
                    "lt_pool_eligible_",
                    [
                        # plainly eligible
                        _task(1, "eligible-25", 25),
                        # future availability -> not eligible yet
                        _task(2, "future-25", 25, next_available_at=future),
                        # due availability -> eligible
                        _task(3, "due-25", 25, next_available_at=past),
                        # discarded / completed / locked -> not eligible
                        _task(4, "discarded-25", 25, in_discard_pile=1),
                        _task(5, "completed-25", 25, completed=1),
                        # A real incomplete prerequisite is what keeps a task
                        # locked: startup recomputes is_unlocked from depends_on.
                        _task(6, "locked-25", 25, is_unlocked=0,
                              prerequisite_ids="[1]"),
                        # NULL discard flag counts as not discarded
                        _task(7, "null-discard-25", 25, in_discard_pile=None),
                    ],
                )
                ids = _pool_ids(pools)
                self.assertEqual(ids["tomato"], {1, 3, 7}, pools)
                self.assertEqual(ids["fragment"], set(), pools)
                self.assertEqual(ids["deep"], set(), pools)

    def test_empty_in_range_pool_stays_empty(self):
        """Pool detail has no fallback: only the 90-minute task is listed."""
        for mode in MODES:
            with self.subTest(mode=mode):
                self.mode = mode
                pools = self._run("lt_pool_empty_", [_task(1, "long-90", 90)])
                ids = _pool_ids(pools)
                self.assertEqual(ids["fragment"], set(), pools)
                self.assertEqual(ids["tomato"], set(), pools)
                self.assertEqual(ids["deep"], {1}, pools)

    def test_draw_fallback_is_not_duplicated_into_detail_pools(self):
        """The draw keeps its fallback; the card still has one detail pool."""
        for mode in MODES:
            with self.subTest(mode=mode):
                with TemporaryDirectory(prefix="lt_pool_fallback_") as temp:
                    port = available_port()
                    root = make_fixture(Path(temp), port)
                    db_path = _reset_tasks(root, [_task(1, "only-long-90", 90)])
                    with server(root, mode, port) as base:
                        code, draw = request_json(
                            base, "/api/gacha/draw",
                            {"pool": "fragment", "energy": "medium"},
                        )
                        self.assertEqual(code, 200, draw)
                        self.assertEqual(draw["task"]["id"], 1, draw)
                        detail_code, pools = request_json(
                            base, "/api/gacha/pools/detail"
                        )
                    self.assertEqual(detail_code, 200, pools)
                    ids = _pool_ids(pools)
                    containing = [
                        pool_id for pool_id in POOL_IDS if 1 in ids[pool_id]
                    ]
                    self.assertEqual(containing, ["deep"], pools)
                    with closing(sqlite3.connect(db_path)) as db:
                        drawn = db.execute(
                            "SELECT draw_count_today FROM tasks WHERE id=1"
                        ).fetchone()[0]
                    self.assertEqual(drawn, 1)


if __name__ == "__main__":
    unittest.main()
