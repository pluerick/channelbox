"""Draw the bare TSOP4838 facing the viewer and an enlarged underside pad map."""
from pathlib import Path
import os,html
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'images/ir-eye-facing-you.svg'
def main():
    p=['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1120" viewBox="0 0 1500 1120">',
       '<rect width="1500" height="1120" fill="#f6f4ed"/>',
       '<!-- Text sizes are explicit so the PNG and browser SVG agree. -->']
    def text(x,y,t,cls='b',anchor='middle',fill=None):
        size={'title':40,'h':27,'b':24,'s':20}[cls]
        weight='700' if cls in ('title','h') else '400'
        p.append(f'<text x="{x}" y="{y}" font-family="Segoe UI,Arial,sans-serif" font-size="{size}" font-weight="{weight}" fill="{fill or "#182b2d"}" text-anchor="{anchor}">'+html.escape(t)+'</text>')
    text(750,60,'IR RECEIVER: EYE FACES YOU','title')
    text(750,105,'Bare TSOP4838 • rounded eye toward you • legs pointing DOWN','h')
    p.append('<rect x="620" y="155" width="260" height="165" rx="24" fill="#292c32"/>')
    p.append('<ellipse cx="750" cy="230" rx="68" ry="60" fill="#10151d" stroke="#657185" stroke-width="5"/>')
    p.append('<ellipse cx="730" cy="212" rx="17" ry="12" fill="#657185"/>')
    text(1010,217,'FRONT VIEW','h');text(1010,253,'Not from behind','s')
    colors=['#a26200','#2563b8','#be3636']
    cards=[('LEFT LEG','OUT / GPIO23','Pi physical pin 16','LOWER row • 8th from LEFT'),
           ('MIDDLE LEG','GROUND / GND','Pi physical pin 6','LOWER row • 3rd from LEFT'),
           ('RIGHT LEG','POWER / 3.3 V','Pi physical pin 1','UPPER row • 1st from LEFT')]
    for i,(side,signal,pin,hole) in enumerate(cards):
        x=650+i*100;cx=270+i*480;c=colors[i]
        p.append(f'<path d="M{x} 320 V365 Q{x} 395 {cx} 420 V445" fill="none" stroke="{c}" stroke-width="11"/>')
        text(x,349,str(i+1),'s',fill='#ffffff')
        p.append(f'<rect x="{cx-210}" y="445" width="420" height="185" rx="15" fill="white" stroke="{c}" stroke-width="4"/>')
        text(cx,482,side,'h',fill=c);text(cx,522,signal,'h',fill=c)
        text(cx,565,pin,'h');text(cx,605,hole,'s')
    text(750,687,'PI PAD MAP — MATCH YOUR ORIGINAL ENCLOSURE PHOTO','h')
    text(750,721,'PCB underside faces you • HDMI/USB edge above • gold pad cluster at LEFT','s')
    p.append('<rect x="65" y="748" width="1370" height="242" rx="16" fill="#e4eee4" stroke="#40664e" stroke-width="3"/>')
    text(750,780,'HDMI / USB EDGE ↑     •     GPIO holes enlarged below (not to scale)','s')
    text(92,836,'UPPER','s',anchor='start');text(92,913,'LOWER','s',anchor='start')
    highlighted={1:colors[2],6:colors[1],16:colors[0]}
    for col in range(20):
        x=240+col*58
        text(x,805,str(col+1),'s',fill='#53615e')
        for row,y in enumerate((840,911)):
            pin=col*2+1+row;c=highlighted.get(pin)
            p.append(f'<circle cx="{x}" cy="{y}" r="{21 if c else 12}" fill="{c or "#ffffff"}" stroke="{c or "#7f9587"}" stroke-width="3"/>')
            text(x,y+6,str(pin),'s',fill='#ffffff' if c else '#354c3e')
    text(750,967,'Small grey numbers above = column counted from LEFT; numbers inside holes = PHYSICAL pins.','s')
    text(750,1032,'GPIO23 is PHYSICAL PIN 16 — it is not physical pin 23.','h')
    text(750,1076,'Unplug power before soldering. Use 3.3 V, not the 5 V pins. Other receiver models may differ.','s')
    p.append('</svg>');OUT.write_text('\n'.join(p),encoding='utf-8')
    os.environ['QT_QPA_PLATFORM']='offscreen'
    from PySide2.QtGui import QGuiApplication,QImage,QPainter,QFontDatabase
    from PySide2.QtSvg import QSvgRenderer
    app=QGuiApplication([])
    for filename in ('segoeui.ttf','segoeuib.ttf'):QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+filename)
    renderer=QSvgRenderer(str(OUT));assert renderer.isValid()
    image=QImage(1500,1120,QImage.Format_ARGB32);image.fill(0xffffffff)
    painter=QPainter(image);renderer.render(painter);painter.end()
    assert image.save(str(OUT.with_suffix('.png')))
    print('Created front-view IR diagram and labelled 40-pad map.')
if __name__=='__main__':main()
