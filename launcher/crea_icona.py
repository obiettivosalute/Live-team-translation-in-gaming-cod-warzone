"""Rigenera launcher/livetrade-cod.ico dallo stemma disegnato in theme.py (voci BMP a 32 bit: le accetta anche csc)."""
import struct, sys
from PySide6 import QtGui, QtWidgets
app = QtWidgets.QApplication([])
from livetrade_cod import theme
sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
entries = []
for n in sizes:
    img = theme.emblem(n).toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)
    rows = [bytes(img.constScanLine(y))[: n * 4] for y in range(n)]          # BGRA su little-endian
    xor = b"".join(reversed(rows))
    mask_row = b"\x00" * (((n + 31) // 32) * 4)
    header = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, len(xor) + len(mask_row) * n, 0, 0, 0, 0)
    entries.append(header + xor + mask_row * n)
out = struct.pack("<HHH", 0, 1, len(sizes))
offset = 6 + 16 * len(sizes)
for n, data in zip(sizes, entries):
    out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
open(sys.argv[1], "wb").write(out + b"".join(entries))
print("scritto", sys.argv[1], len(out) + sum(map(len, entries)), "byte")
