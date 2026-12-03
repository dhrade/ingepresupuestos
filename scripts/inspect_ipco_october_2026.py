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
        if name.lower().endswith(".xls"):
            import xlrd
            book = xlrd.open_workbook(file_contents=archive.read(name))
            sheet = book.sheet_by_name("1. Indices materiales")
            print(f"HOJA={sheet.name}; FILAS={sheet.nrows}; COLUMNAS={sheet.ncols}")
            print("codigo interno (fila) | denominación | referencia | oct-2025 | sep-2026 | oct-2026")
            for row in range(sheet.nrows):
                label = str(sheet.cell_value(row, 1)).strip()
                if not label:
                    continue
                vals = [sheet.cell_value(row, col) for col in (2, 3, 4, 5)]
                if any(isinstance(v, (int, float)) for v in vals):
                    print(f"{row}\t{label}\t" + "\t".join(str(v) for v in vals))
