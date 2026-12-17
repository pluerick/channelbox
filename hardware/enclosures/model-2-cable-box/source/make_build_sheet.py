"""Dimension and printing sheet, using exact orthographic CAD views."""
from pathlib import Path
import json
from PIL import Image,ImageDraw
import cad_render as cad
ROOT=Path(__file__).resolve().parent.parent

def main():
    im=Image.new('RGB',(2100,1950),cad.BG);d=ImageDraw.Draw(im)
    def text(x,y,s,size=25,bold=False):d.text((x,y),s,font=cad.font(size,bold),fill=cad.INK)
    text(70,40,'MODEL 2 / REV B / BUILD SHEET',48,True)
    text(70,110,'All dimensions in millimetres. Front = controls. Rear = sockets.',25)
    front=cad.render(1370,350,lambda n:'reference' not in n,-90,0)
    im.paste(front,(50,190));text(1510,230,'SHELL',27,True)
    text(1510,280,'190 W x 120 D x 42 H',26)
    text(1510,325,'Keys add 1 mm forward.',22)
    text(1510,365,'Feet add 3 mm below.',22)
    # Front orthographic raster spans exactly 190 mm in X after 15 px margins.
    d.line([(65,575),(1405,575)],fill=cad.INK,width=2)
    for x in (65,1405):d.line([(x,560),(x,590)],fill=cad.INK,width=2)
    text(665,592,'190',28,True)
    text(80,660,'DISPLAY INSERT',27,True)
    text(80,705,'58 x 18 opening / 57.5 x 17.5 plug',24)
    text(80,745,'Rear flange + screwed retaining strap',24)
    text(80,785,'No electronic display included',24)
    text(830,660,'REUSE EXISTING SWITCHES',27,True)
    text(830,705,'3 x PBS-110-X6C / 7.2 mounting holes',24)
    text(830,745,'13 x 8 keys / 0.30 clearance per side',24)
    text(830,785,'Carriers slide +/- 2.5 for cap projection',24)
    text(80,895,'PI MOUNT / REAR LEFT',27,True)
    # Bottom line coordinates are deliberately explicit instead of ambiguous views.
    text(80,940,'58 x 23 mounting pattern / 9.16 high posts',24)
    text(80,980,'Component and connector side faces UP.',24,True)
    text(80,1020,'Rear sockets: mini-HDMI, USB data, USB power.',24)
    text(80,1060,'Left SD mouth 20 x 21; inner opening 14.4 x 18.',24)
    text(80,1100,'Recessed frame stops 1 mm before the PCB edge.',24)
    text(1130,895,'IR RECEIVER',27,True)
    text(1130,940,'Eye toward you; legs down.',24)
    text(1130,980,'Small open aperture; no IR label.',24)
    text(1130,1020,'Shelf + side guides + sliding keeper.',24)
    text(1130,1060,'Lid stops keeper from lifting out.',24)
    text(80,1215,'PRINT IN THIS ORDER',30,True)
    rows=[('01 / BUTTON TEST','Jig + one carrier + one key. Verify press/release first.'),
          ('02 / BASE','190 x 120 on its own plate. Floor down.'),
          ('03 / LID','190 x 120 on its own plate. Outer top down.'),
          ('04 / SMALL PARTS','Fascia, blank, strap, keys, carriers, keeper and feet.')]
    for i,(title,desc) in enumerate(rows):
        yy=1275+i*95
        text(80,yy,title,25,True);text(500,yy,desc,25)
    text(80,1690,'0.4 nozzle / 0.20 layers / 3 walls / 4 top and bottom layers / your Ender 3 profile',25)
    text(80,1738,'3MF contains geometry only. Check bridging/supports and bed clips in your slicer.',24)
    text(80,1786,'14 x M2.5-6 total + 4 x M3-6 lid screws; reuse switch nuts and existing electronics.',24)
    text(80,1850,'CAD clearances passed. Physical fit, key feel and thermal testing remain.',23)
    im.save(ROOT/'docs/build_sheet.png')
    print('Build sheet written.',flush=True)

if __name__=='__main__':main()
