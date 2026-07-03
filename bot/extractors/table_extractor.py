"""
Table formatting: converts raw table data to Markdown strings and JSON arrays.

Runs in both main process and worker processes. NO database imports.
"""

from typing import Any, Dict, List


def format_table(rows: List[List[Any]]) -> Dict[str, Any]:
    """
    Convert a list-of-rows table into Markdown and JSON representations.

    Args:
        rows: List of rows, each row is a list of cell values (strings or any)

    Returns:
        {"markdown": str, "json": list_of_lists}
    """
    if not rows:
        return {"markdown": "", "json": []}

    # Stringify all cells
    str_rows = [[str(cell) if cell is not None else "" for cell in row] for row in rows]

    # Compute column widths
    col_count = max(len(r) for r in str_rows)
    col_widths = [0] * col_count
    for row in str_rows:
        for i, cell in enumerate(row):
            if i < col_count:
                col_widths[i] = max(col_widths[i], len(cell))

    def _pad(cell: str, width: int) -> str:
        return cell.ljust(width)

    lines = []

    # Header row (first row)
    header = str_rows[0]
    header_padded = [_pad(header[i] if i < len(header) else "", col_widths[i]) for i in range(col_count)]
    lines.append("| " + " | ".join(header_padded) + " |")

    # Separator
    sep = ["-" * col_widths[i] for i in range(col_count)]
    lines.append("| " + " | ".join(sep) + " |")

    # Data rows
    for row in str_rows[1:]:
        padded = [_pad(row[i] if i < len(row) else "", col_widths[i]) for i in range(col_count)]
        lines.append("| " + " | ".join(padded) + " |")

    return {
        "markdown": "\n".join(lines),
        "json": str_rows,
    }
