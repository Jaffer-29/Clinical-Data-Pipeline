"""Record of what the pipeline did to each row.

It stores a file name, a position and a rule name. It never stores a value from the data,
so the record itself cannot leak a patient.
"""
from pathlib import Path

import duckdb


class Audit:
    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.con = con
        con.execute("CREATE TEMP TABLE removed (file TEXT, position TEXT, rule TEXT)")
        con.execute("CREATE TEMP TABLE changes (file TEXT, rule TEXT, action TEXT, rows BIGINT)")

    def remove(self, file: str, select_position_and_rule: str) -> int:
        """Log one line per removed row. Returns how many rows were logged."""
        return self.con.execute(
            f"INSERT INTO removed SELECT '{file}', position, rule FROM ({select_position_and_rule})"
        ).fetchone()[0]

    def note(self, file: str, rule: str, action: str, rows: int) -> None:
        """Count rows that were kept but 'changed' or 'flagged'."""
        self.con.execute("INSERT INTO changes VALUES (?, ?, ?, ?)", [file, rule, action, rows])

    def check_balance(self, before: str, after: str, removed: int) -> None:
        """Stop the run if any row disappeared (or was multiplied) without being logged."""
        rows_in, rows_out = (self.con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                             for t in (before, after))
        if rows_in != rows_out + removed:
            raise RuntimeError(f"{before} to {after}: {rows_in} in, {rows_out} out, {removed} logged")

    def removed_rows(self) -> list[tuple[str, str, str]]:
        return self.con.execute("SELECT * FROM removed ORDER BY ALL").fetchall()

    def counts(self) -> list[tuple[str, str, str, int]]:
        """(file, rule, action, rows) for every rule that affected at least one row."""
        return self.con.execute(
            """SELECT file, rule, 'removed', count(*) FROM removed GROUP BY ALL
               UNION ALL SELECT * FROM changes WHERE rows > 0 ORDER BY ALL"""
        ).fetchall()

    def write_csv(self, path: Path) -> None:
        self.con.execute(
            "COPY (SELECT * FROM removed ORDER BY ALL) TO $path (HEADER)", {"path": str(path)})
