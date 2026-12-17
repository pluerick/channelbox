"""Scalable reference sheets driven by the same dimensions as the CAD model."""
from pathlib import Path
import json
import math
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parent.parent
P=json.loads((ROOT/'source/dimensions.json').read_text(encoding='utf-8'))
W,D,H=P['width'],P['depth'],P['height'];S=4
ns='http://www.w3.org/2000/svg';ET.register_namespace('',ns)

def wiring():
    tree=ET.parse(ROOT/'source/wiring_template.svg')
    for node in tree.getroot().iter('{'+ns+'}text'):
        if node.attrib.get('y')=='58':node.text='CHANNELBOX ZERO 2 W - BUTTON WIRING'
        if node.attrib.get('y')=='723':node.text='Solder directly to the GPIO pads if desired. Buttons connect only GPIO-to-GND; never to 5 V.'
        if node.attrib.get('y')=='793':node.text='Verify physical pad numbers on your board. Disconnect power before soldering; secure wires against strain.'
    tree.write(ROOT/'docs/wiring.svg',encoding='utf-8',xml_declaration=True)

def power_svg(cx,cy,scale,color='#263632'):
    angles=[math.radians(125+290*i/80) for i in range(81)]
    points=[(cx+3*scale*math.cos(a),cy-3*scale*math.sin(a)) for a in angles]
    points += [(cx+2.1*scale*math.cos(a),cy-2.1*scale*math.sin(a)) for a in reversed(angles)]
    return ('<polygon points="'+' '.join(f'{x:.3f},{y:.3f}' for x,y in points)+f'" fill="{color}"/>'
            +f'<rect x="{cx-.425*scale:.3f}" y="{cy-3.65*scale:.3f}" width="{.85*scale:.3f}" height="{3.65*scale:.3f}" fill="{color}"/>')

def dimensions():
    out=['<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="880" viewBox="0 0 1200 880">',
         '<rect width="1200" height="880" fill="#f8f6ef"/>',
         '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#263632;font-size:16px}.h{font-size:26px;font-weight:700}.s{font-size:18px;font-weight:600}.part{fill:#e2e7d7;stroke:#263632;stroke-width:1.8}.hidden{fill:none;stroke:#91a187;stroke-dasharray:5 4}</style>']
    def text(x,y,t,cls='',anchor='start'):out.append(f'<text x="{x}" y="{y}" class="{cls}" text-anchor="{anchor}">{t}</text>')
    def rect(x,y,w,h,cls='part',r=0):out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" class="{cls}"/>')
    def circle(x,y,r,cls='hidden'):out.append(f'<circle cx="{x}" cy="{y}" r="{r}" class="{cls}"/>')
    text(55,55,'CHANNELBOX / ZERO 2 W / MODEL 1 / REVISION F / TSOP4838','h')
    text(55,88,'Millimetres. Printed shell 88 x 68 x 38; buttons, screw heads and rubber feet protrude beyond this envelope.')
    tx,ty=80,165
    text(tx,130,'TOP / FRONT AT BOTTOM','s');rect(tx,ty,W*S,D*S,r=P['corner_radius']*S)
    rect(tx+P['pcb_origin_x']*S,ty+(D-P['pcb_port_edge_y'])*S,65*S,30*S,'hidden',3*S)
    for x in (3.5,61.5):
        for y in (3.5,26.5):circle(tx+(P['pcb_origin_x']+x)*S,ty+(D-P['pcb_port_edge_y']+y)*S,1.375*S)
    for x,y in ((5.5,5.5),(W-5.5,5.5),(5.5,D-5.5),(W-5.5,D-5.5)):circle(tx+x*S,ty+(D-y)*S,3.25*S)
    for y in (42,46,50,54,58):rect(tx+(W/2-16)*S,ty+(D-y-.9)*S,32*S,1.8*S,r=.9*S)
    text(tx+W*S/2,ty+(D-15)*S,'CHANNELBOX','s','middle')
    text(tx,475,'PCB outline: 65 x 30. Hole centres: 58 x 23.')
    text(tx,504,'Mounting holes are 3.5 from each PCB edge.')
    text(650,130,'REAR / VIEWED FROM OUTSIDE','s');rx,ry=650,165
    rect(rx,ry,W*S,H*S,r=4)
    for bx,width in ((P['hdmi_board_x'],P['hdmi_cutout_width']),((P['usb_data_board_x']+P['usb_power_board_x'])/2,P['usb_cutout_width'])):
        cx=W-P['pcb_origin_x']-bx;b=P['port_cutout_bottom'];h=P['port_cutout_height'];v=min(3.5,width/4,h/2-1)
        points=[(cx-width/2,H-b),(cx+width/2,H-b),(cx+width/2,H-b-h+v),(cx+width/2-v,H-b-h),(cx-width/2+v,H-b-h),(cx-width/2,H-b-h+v)]
        out.append('<polygon points="'+' '.join(f'{rx+x*S},{ry+y*S}' for x,y in points)+'" fill="#f8f6ef" stroke="#263632"/>')
    text(rx+(W-P['pcb_origin_x']-P['hdmi_board_x'])*S,ry+H*S+28,'MINI HDMI',anchor='middle')
    text(rx+(W-P['pcb_origin_x']-P['usb_power_board_x'])*S,ry-12,'PWR',anchor='middle')
    text(rx+(W-P['pcb_origin_x']-P['usb_data_board_x'])*S,ry+H*S+28,'USB',anchor='middle')
    text(650,382,'Use the micro-USB socket marked PWR for power.')
    text(650,409,'The TV cable is MINI-HDMI to full-size HDMI.')
    text(650,451,f'PCB lower face: {P["floor"]+P["pcb_standoff_height"]:.2f} above enclosure underside.')
    text(650,480,'Floor, walls and lid: 2.4. Lid lip clearance: 0.35/side.')
    text(650,509,'Switch nut panel: 1.8; nut relief diameter: 14.')
    fx,fy=80,580
    text(fx,557,'FRONT / THREE PANEL-MOUNT SWITCHES','s');rect(fx,fy,W*S,H*S,r=4)
    for control in P['controls']:
        circle(fx+control['x']*S,fy+(H-control['z'])*S,P['switch_hole']/2*S)
        if control['action']=='power':out.append(power_svg(fx+control['x']*S,fy+(H-control['symbol_center_z'])*S,S))
        else:text(fx+control['label_x']*S,fy+(H-control['label_z'])*S,control['label'],anchor='middle')
    rect(fx+(P['ir_center_x']-P['ir_window_width']/2)*S,fy+(H-P['ir_center_z']-P['ir_window_height']/2)*S,P['ir_window_width']*S,P['ir_window_height']*S)
    text(fx,765,'Power X20/Z18; CH+ X68/Z26; CH- X68/Z10.')
    text(fx,793,'Buttons: 7.2 diameter. Sensor window: X44/Z18, unlabelled.')
    text(650,578,'FASTENERS','s')
    text(650,611,'4 x M2.5 x 6 board screws; 2.2 printed pilots.')
    text(650,644,'4 x M3 x 6 countersunk lid screws; 2.6 pilots.')
    text(650,677,'Optional heat-set base: 4.2 insert pilots, 5 deep.')
    text(650,710,'Nominal optional inserts: M3, 4.6 outside x 4 long.')
    text(55,840,'Print fit coupons first. Meshes/CAD checked; physical fit, cable clearance, Wi-Fi and thermal testing remain.')
    out.append('</svg>')
    (ROOT/'docs/dimension_drawing.svg').write_text('\n'.join(out),encoding='utf-8')

def front_layout():
    scale=12;ox,oy=72,130
    out=['<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="650" viewBox="0 0 1200 650">',
         '<rect width="1200" height="650" fill="#f3f1e8"/>',
         '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#253632}</style>',
         '<text x="72" y="62" font-size="32" font-weight="700">CHANNELBOX / FRONT CONTROLS</text>',
         '<text x="72" y="98" font-size="19">Model 1 revision F - 88 mm wide x 38 mm high. Engraved marks shown light for readability.</text>',
         f'<rect x="{ox}" y="{oy}" width="{W*scale}" height="{H*scale}" rx="30" fill="#4d6160"/>']
    for control in P['controls']:
        cx,cy=ox+control['x']*scale,oy+(H-control['z'])*scale
        colors={'power':'#c95946','up':'#9cad67','down':'#303d3b'}
        out.extend([f'<circle cx="{cx}" cy="{cy}" r="{3.65*scale}" fill="#344847"/>',
                    f'<circle cx="{cx}" cy="{cy}" r="{3*scale}" fill="{colors[control["action"]]}"/>'])
        if control['action']=='power':out.append(power_svg(cx,oy+(H-control['symbol_center_z'])*scale,scale,'#f3f1e8'))
        else:
            lx,ly=ox+control['label_x']*scale,oy+(H-control['label_z'])*scale
            out.append(f'<text x="{lx}" y="{ly}" text-anchor="middle" font-size="{2.8*scale}" font-weight="700" style="fill:#f3f1e8">{control["label"]}</text>')
    cx,cy=ox+P['ir_center_x']*scale,oy+(H-P['ir_center_z'])*scale
    out.append(f'<rect x="{cx-P["ir_window_width"]*scale/2}" y="{cy-P["ir_window_height"]*scale/2}" width="{P["ir_window_width"]*scale}" height="{P["ir_window_height"]*scale}" fill="#192523"/>')
    out.append('<text x="72" y="624" font-size="18">Sensor opening has no label. Button colours illustrate the removable switch caps.</text></svg>')
    (ROOT/'docs/front_layout.svg').write_text('\n'.join(out),encoding='utf-8')

if __name__=='__main__':
    wiring();dimensions();front_layout()
    for p in (ROOT/'docs').glob('*.svg'):ET.parse(p)
    print('Reference SVGs generated and parsed.',flush=True)
