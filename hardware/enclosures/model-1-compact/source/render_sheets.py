"""Optional offscreen SVG-to-PNG previews, using FreeCAD's bundled PySide2."""
from pathlib import Path
import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide2.QtGui import QGuiApplication, QImage, QPainter, QFontDatabase, QFont
from PySide2.QtSvg import QSvgRenderer

ROOT=Path(__file__).resolve().parent.parent
application=QGuiApplication([])
# The offscreen Windows platform may not discover installed fonts automatically.
# Register the font files explicitly so text does not render as missing glyphs.
for filename in ('segoeui.ttf', 'segoeuib.ttf', 'segoeuisb.ttf'):
    path=Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/filename
    if path.exists():
        QFontDatabase.addApplicationFont(str(path))
application.setFont(QFont('Segoe UI', 12))
for name in ('wiring','dimension_drawing','ir_wiring','front_layout','sd_access_drawing'):
    renderer=QSvgRenderer(str(ROOT/'docs'/f'{name}.svg'))
    if not renderer.isValid():raise RuntimeError(f'{name} SVG is invalid.')
    size=renderer.defaultSize()*2
    canvas=QImage(size,QImage.Format_ARGB32)
    canvas.fill(0xFFFFFFFF)
    painter=QPainter(canvas)
    renderer.render(painter)
    painter.end()
    if not canvas.save(str(ROOT/'docs'/f'{name}.png')):raise RuntimeError('Cannot write rendered drawing.')
print('SVG reference sheets rendered successfully.',flush=True)
