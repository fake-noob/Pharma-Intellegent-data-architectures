"""Dump the structure of a workbook: sheets, titles, headers, sizes."""
import sys
from openpyxl import load_workbook

path = sys.argv[1]
wb = load_workbook(path, data_only=True)
print(f"{path}\nsheets: {len(wb.sheetnames)}\n")
for name in wb.sheetnames:
    ws = wb[name]
    print("=" * 74)
    print(f"[{name}]  rows={ws.max_row}  cols={ws.max_column}")
    for r in range(1, min(ws.max_row, 4) + 1):
        vals = []
        for c in range(1, min(ws.max_column, 10) + 1):
            v = ws.cell(r, c).value
            if v is not None:
                vals.append(str(v)[:38])
        if vals:
            print(f"  r{r}: {' | '.join(vals)}")