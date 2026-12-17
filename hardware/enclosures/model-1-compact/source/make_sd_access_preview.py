"""CAD render plus dimensioned SD-access drawing; no illustrative AI geometry."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw
from render_preview import render, font, BG, INK, MUTED

ROOT=Path(__file__).resolve().parent.parent
P=json.loads((ROOT/'source/dimensions.json').read_text())
face=P['pcb_origin_x']-P['sd_board_clearance']-P['wall']
back=face+P['wall']

def drawing():
    scale=16
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="850" viewBox="0 0 1500 850">',
        '<rect width="1500" height="850" fill="#f3f1e8"/>',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#253632;font-size:19px}.h{font-size:30px;font-weight:bold}.s{font-size:16px}</style>',
        '<text x="55" y="55" class="h">MODEL 1 / REVISION F / MICROSD ACCESS</text>',
        '<text x="55" y="92">Dimensions in mm. PCB, screws, lid and connector positions retained from revision C.</text>']
    # SD-side elevation. Horizontal coordinate is Y, vertical coordinate is Z.
    ox,oy=50,585
    sy=7.5
    def side_rect(y,z,w,h,fill,stroke='#253632',dash=''):
        parts.append(f'<rect x="{ox+y*sy}" y="{oy-(z+h)*sy}" width="{w*sy}" height="{h*sy}" fill="{fill}" stroke="{stroke}" stroke-width="2" {dash}/>')
    parts.append('<text x="55" y="180" class="h">LEFT SIDE / LID FITTED</text>')
    side_rect(0,0,P['depth'],P['height'],'#4d6160')
    side_rect(0,P['height']-P['lid'],P['depth'],P['lid'],'#e4e2d3')
    cy=P['sd_center_y'];bottom=P['sd_window_bottom']
    side_rect(cy-P['sd_mouth_width']/2,bottom,P['sd_mouth_width'],P['sd_mouth_height'],'#f3f1e8')
    side_rect(cy-P['sd_window_width']/2,bottom,P['sd_window_width'],P['sd_window_height'],'none','#688776','stroke-dasharray="7 4"')
    side_rect(cy-9,6.7,18,7,'none','#c95946','stroke-dasharray="5 5"')
    parts.extend(['<text x="55" y="635">Outside mouth: 20 x 21</text>',
        '<text x="55" y="667">Inner opening: 14.4 x 18</text>',
        '<text x="55" y="699" class="s">Dashed red: previous 7 mm-tall opening.</text>',
        '<text x="55" y="730" class="s">Opening bottom: 3.4 mm above the enclosure underside.</text>'])
    # Plan section through the card; PCB edge is shown as a reference above it.
    tx,ty=885,450
    def polygon(coords,fill):
        points=' '.join(f'{tx+x*scale:.2f},{ty+y*scale:.2f}' for x,y in coords)
        parts.append(f'<polygon points="{points}" fill="{fill}" stroke="#253632" stroke-width="1.5"/>')
    parts.append('<text x="705" y="180" class="h">SECTION AT CARD HEIGHT</text>')
    polygon([(0,-15),(P['wall'],-15),(P['wall'],15),(0,15)],'#4d6160')
    mouth=P['sd_mouth_width']/2;hole=P['sd_window_width']/2;t=P['wall']
    polygon([(0,-mouth-t),(face,-hole-t),(back,-hole-t),(back,hole+t),(face,hole+t),(0,mouth+t)],'#4d6160')
    polygon([(-1,-mouth),(0,-mouth),(face,-hole),(back+.3,-hole),(back+.3,hole),(face,hole),(0,mouth),(-1,mouth)],'#f3f1e8')
    parts.append(f'<line x1="{tx+P["pcb_origin_x"]*scale}" y1="{ty-15*scale}" x2="{tx+P["pcb_origin_x"]*scale}" y2="{ty+15*scale}" stroke="#32885c" stroke-width="3" stroke-dasharray="8 5"/>')
    polygon([(P['pcb_origin_x']-2.5,-5.5),(P['pcb_origin_x']+12.5,-5.5),(P['pcb_origin_x']+12.5,5.5),(P['pcb_origin_x']-2.5,5.5)],'#d8b85d')
    parts.append(f'<text x="{tx+(P["pcb_origin_x"]+1)*scale}" y="{ty+7}" class="s">microSD</text>')
    parts.extend([
        '<text x="705" y="750">Frame recessed 8.1 mm / frame-to-PCB clearance 1.0 mm</text>',
        '<text x="705" y="782" class="s">Green dashed line: PCB edge. Gold: simplified inserted card.</text>',
        '<text x="55" y="824" class="s">Card and hardware are reference envelopes. Physical card grip/fit still needs a print check.</text>'])
    parts.append('</svg>')
    target=ROOT/'docs/sd_access_drawing.svg'
    target.write_text('\n'.join(parts),encoding='utf-8');ET.parse(target)

def preview():
    image=Image.new('RGB',(1900,1120),BG);draw=ImageDraw.Draw(image)
    draw.text((60,38),'CHANNELBOX / MODEL 1 / REVISION F',font=font(43,True),fill=INK)
    draw.text((62,100),'Recessed microSD access / board and connector alignment retained',font=font(24),fill=MUTED)
    names=lambda n:n=='Base' or n in ('Zero2_PCB_reference','MicroSD_card_reference')
    image.paste(render(890,620,names,180,12),(30,220))
    image.paste(render(890,620,names,146,44),(980,220))
    draw.text((60,170),'SD SIDE / LID REMOVED FOR VIEW',font=font(24,True),fill=INK)
    draw.text((1010,170),'OPEN BASE / RECESSED FINGER WELL',font=font(24,True),fill=INK)
    draw.text((65,890),'18 mm tall inner opening / formerly 7 mm',font=font(32,True),fill=INK)
    draw.text((65,945),'8.1 mm recess brings the opening closer to the card.',font=font(27),fill=MUTED)
    draw.text((65,990),'Reprint the base only. Your revision C lid fits.',font=font(27),fill=MUTED)
    draw.text((65,1060),'Actual CAD geometry. Card is a simplified reference; physical fit check still required.',font=font(21),fill=MUTED)
    image.save(ROOT/'docs/sd_access_preview.png')

if __name__=='__main__':
    drawing();preview();print('SD access drawing and CAD preview generated.')
