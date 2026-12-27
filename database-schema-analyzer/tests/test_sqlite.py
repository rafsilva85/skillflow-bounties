"""Check plans against immediate foreign keys in disposable SQLite databases."""

import sqlite3
import unittest

from analyzer import analyze


def snapshot(db):
    """Read the fixtures' explicit foreign keys and primary keys in declared order."""
    tables = []
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        columns = db.execute(
            "SELECT name, pk FROM pragma_table_info(?) ORDER BY cid", (name,)
        ).fetchall()
        primary = sorted((pk, column) for column, pk in columns if pk)
        keys = {}
        for key_id, parent, child, target in db.execute(
            'SELECT id, "table", "from", "to" FROM pragma_foreign_key_list(?) '
            'ORDER BY id, seq',
            (name,),
        ):
            key = keys.setdefault(
                key_id, {"columns": [], "parent": parent, "references": []}
            )
            key["columns"].append(child)
            key["references"].append(target)
        tables.append({
            "name": name,
            "columns": [column for column, _ in columns],
            "primary_key": [column for _, column in primary],
            "unique_keys": [],
            "indexes": [],
            "foreign_keys": list(keys.values()),
        })
    return {"tables": tables}


class SQLiteIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.assertEqual(self.db.execute("PRAGMA foreign_keys").fetchone(), (1,))

    def test_generated_batches_satisfy_immediate_constraints(self):
        self.db.executescript("""
            CREATE TABLE items(id INTEGER PRIMARY KEY, order_id REFERENCES orders(id));
            CREATE TABLE orders(id INTEGER PRIMARY KEY,
                store_id REFERENCES stores(id), buyer_id REFERENCES buyers(id));
            CREATE TABLE stores(id INTEGER PRIMARY KEY);
            CREATE TABLE buyers(id INTEGER PRIMARY KEY);
        """)
        inserts = {
            "items": "INSERT INTO items VALUES (4, 3)",
            "orders": "INSERT INTO orders VALUES (3, 1, 2)",
            "stores": "INSERT INTO stores VALUES (1)",
            "buyers": "INSERT INTO buyers VALUES (2)",
        }
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.db.execute(inserts["orders"])
        batches = analyze(snapshot(self.db))["load_batches"]
        self.assertEqual(batches, [["buyers", "stores"], ["orders"], ["items"]])
        for batch in batches:
            for table in batch:
                self.db.execute(inserts[table])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_cycle_members_are_distinct_from_blocked_dependents(self):
        self.db.executescript("""
            CREATE TABLE a(id INTEGER PRIMARY KEY, b_id REFERENCES b(id));
            CREATE TABLE b(id INTEGER PRIMARY KEY, a_id REFERENCES a(id));
            CREATE TABLE tree(id INTEGER PRIMARY KEY, parent_id REFERENCES tree(id));
            CREATE TABLE leaf(id INTEGER PRIMARY KEY, a_id REFERENCES a(id));
            CREATE TABLE independent(id INTEGER PRIMARY KEY);
        """)
        report = analyze(snapshot(self.db))
        self.assertEqual(report["load_batches"], [["independent"]])
        self.assertCountEqual(report["cycles"], [["a", "b"], ["tree"]])
        self.assertEqual(report["blocked"], ["leaf"])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.db.execute("INSERT INTO a VALUES (1, 2)")

    def test_missing_parent_blocks_descendants(self):
        self.db.executescript("""
            CREATE TABLE orders(id INTEGER PRIMARY KEY, shop_id REFERENCES shops(id));
            CREATE TABLE items(id INTEGER PRIMARY KEY, order_id REFERENCES orders(id));
        """)
        report = analyze(snapshot(self.db))
        self.assertEqual(report["load_batches"], [])
        self.assertEqual(report["cycles"], [])
        self.assertCountEqual(report["blocked"], ["orders", "items"])
        external = [f for f in report["findings"] if f["code"] == "external_parent"]
        pairs = [(f["table"], f["parent"]) for f in external]
        self.assertEqual(pairs, [("orders", "shops")])
        with self.assertRaisesRegex(sqlite3.OperationalError, "no such table.*shops"):
            self.db.execute("INSERT INTO orders VALUES (1, 2)")

    def test_composite_key_uses_one_ordered_pair(self):
        self.db.executescript("""
            CREATE TABLE products(sku TEXT, store INTEGER, PRIMARY KEY (store, sku));
            CREATE TABLE sales(id INTEGER PRIMARY KEY, code TEXT, shop INTEGER,
                FOREIGN KEY (shop, code) REFERENCES products(store, sku));
        """)
        schema = snapshot(self.db)
        sales = next(t for t in schema["tables"] if t["name"] == "sales")
        self.assertEqual(sales["foreign_keys"], [{
            "columns": ["shop", "code"],
            "parent": "products",
            "references": ["store", "sku"],
        }])
        report = analyze(schema)
        self.assertEqual(report["load_batches"], [["products"], ["sales"]])
        findings = report["findings"]
        self.assertEqual([f["code"] for f in findings], ["review_child_index"])
        self.assertEqual(findings[0]["columns"], ["shop", "code"])
        self.db.execute("INSERT INTO products VALUES ('A', 1), ('B', 2)")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.db.execute("INSERT INTO sales VALUES (1, 'A', 2)")
        self.db.execute("INSERT INTO sales VALUES (1, 'A', 1)")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
