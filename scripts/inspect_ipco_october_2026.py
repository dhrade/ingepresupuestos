from __future__ import annotations

import io
import urllib.request
import zipfile

URL = (
    "https://www.ecuadorencifras.gob.ec/wp-content/uploads/2013/10/"
    "%C3%8Dndices-de-Precios-de-la-Construcci%C3%B3n-Nivel-Nacional_Octubre-2026.zip"
)

request = urllib.request.Request(URL, headers={"User-Agent": "IngePresupuestos-Ecuador-data-check/1.0"})
with urllib.request.urlopen(request, timeout=60) as response:
    payload = response.read()

print(f"Descarga oficial recibida: {len(payload)} bytes")
with zipfile.ZipFile(io.BytesIO(payload)) as archive:
    names = [n for n in archive.namelist() if not n.endswith("/")]
    print("ARCHIVOS:", names)
    for name in names:
        lower = name.lower()
        raw = archive.read(name)
        if lower.endswith(".xls"):
            import xlrd
            book = xlrd.open_workbook(file_contents=raw)
            print(f"\nLIBRO {name}; HOJAS={book.sheet_names()}")
            for sheet in book.sheets():
                print(f"HOJA {sheet.name}; FILAS={sheet.nrows}; COLUMNAS={sheet.ncols}")
                for row in range(min(sheet.nrows, 18)):
                    print([sheet.cell_value(row, col) for col in range(min(sheet.ncols, 16))])
        elif lower.endswith(".xlsx"):
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            print(f"\nLIBRO {name}; HOJAS={book.sheetnames}")
            for sheet in book.worksheets:
                print(f"HOJA {sheet.title}; FILAS={sheet.max_row}; COLUMNAS={sheet.max_column}")
                for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 18), max_col=min(sheet.max_column, 16), values_only=True):
                    print(list(row))
