"""Presentation images from actual CAD meshes, not an imagined product render."""
from pathlib import Path
from PIL import Image, ImageDraw
import cad_render as cad
ROOT=Path(__file__).resolve().parent.parent

def main():
    image=Image.new('RGB',(2100,1550),cad.BG);d=ImageDraw.Draw(image)
    d.text((75,45),'CHANNELBOX / MODEL 2 / REV B',font=cad.font(56,True),fill=cad.INK)
    d.text((78,120),'1990s cable-box enclosure for Raspberry Pi Zero 2 W',font=cad.font(27),fill=cad.MUTED)
    outer=lambda n:'reference' not in n or n in ('IR_body_reference','IR_lens_reference')
    hero=cad.render(1510,800,outer,-64,23)
    image.paste(hero,(10,200))
    front=cad.render(530,280,outer,-90,0)
    image.paste(front,(1520,215))
    rear=cad.render(530,330,lambda n:'reference' not in n,100,25)
    image.paste(rear,(1520,650))
    d.text((1540,525),'RECTANGULAR CONTROLS',font=cad.font(22,True),fill=cad.INK)
    d.text((1540,563),'Power left / CH+ above CH-',font=cad.font(22),fill=cad.MUTED)
    d.text((1540,1000),'NATIVE REAR PORTS',font=cad.font(22,True),fill=cad.INK)
    d.text((1540,1038),'Mini-HDMI + 2 x micro-USB',font=cad.font(22),fill=cad.MUTED)
    d.text((75,1035),'190 x 120 x 42 mm',font=cad.font(45,True),fill=cad.INK)
    d.text((78,1101),'Base and lid fit separate Ender 3 plates.',font=cad.font(27),fill=cad.MUTED)
    d.text((78,1190),'REMOVABLE DISPLAY BLANK',font=cad.font(27,True),fill=cad.INK)
    d.text((78,1235),'Dark red insert now; a working module can be added later.',font=cad.font(27),fill=cad.MUTED)
    d.text((78,1310),'REUSE YOUR SWITCHES',font=cad.font(27,True),fill=cad.INK)
    d.text((78,1355),'Printed captive keys + adjustable carriers. Print the button test first.',font=cad.font(27),fill=cad.MUTED)
    d.text((78,1465),'Actual CAD geometry. Colour is suggested. Physical print and fit have not been tested.',font=cad.font(22),fill=cad.MUTED)
    image.save(ROOT/'docs/retro_preview.png')
    inside=cad.render(1800,1150,lambda n:n!='lid',-63,60)
    sheet=Image.new('RGB',(1950,1430),cad.BG);sheet.paste(inside,(75,150));d=ImageDraw.Draw(sheet)
    d.text((70,35),'INSIDE THE RETRO CASE',font=cad.font(48,True),fill=cad.INK)
    d.text((70,105),'Lid removed / Pi at rear left / removable controls at the front',font=cad.font(25),fill=cad.MUTED)
    d.text((70,1325),'Hardware envelopes are simplified. Display blank and keeper remove from inside.',font=cad.font(25),fill=cad.MUTED)
    sheet.save(ROOT/'docs/inside_preview.png')
    print('Exact CAD previews rendered.',flush=True)

if __name__=='__main__':main()
