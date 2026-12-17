"""Build a printable ChannelBox enclosure for Raspberry Pi Zero 2 W.

Requires FreeCAD's bundled Python. Dimensions in mm, reference hardware excluded
from printable parts. Original Pi 4 enclosure is deliberately left unchanged.
"""
from pathlib import Path
import json
import math
import os
import FreeCAD as App
import Part
import Mesh

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'exports'; DOCS=ROOT/'docs'
OUT.mkdir(exist_ok=True); DOCS.mkdir(exist_ok=True)
P=json.loads((ROOT/'source/dimensions.json').read_text(encoding='utf-8'))
W,D,H=(P[k] for k in ('width','depth','height'))
T,FLOOR,LT=(P[k] for k in ('wall','floor','lid'))
BH=H-LT; V=App.Vector
SCREWS=[(5.5,5.5),(W-5.5,5.5),(5.5,D-5.5),(W-5.5,D-5.5)]
PI_HOLES=[(P['pcb_origin_x']+x,P['pcb_port_edge_y']-y) for x in (3.5,61.5) for y in (3.5,26.5)]
PCB_BOTTOM=FLOOR+P['pcb_standoff_height']; PCB_TOP=PCB_BOTTOM+P['pcb_thickness']
CONTROLS=P['controls']
SD_BACK=P['pcb_origin_x']-P['sd_board_clearance']
SD_FACE=SD_BACK-T

def box(x,y,z,dx,dy,dz):return Part.makeBox(dx,dy,dz,V(x,y,z))
def cylinder(x,y,z,r,h,direction=V(0,0,1)):return Part.makeCylinder(r,h,V(x,y,z),direction)
def union(shapes):
    result=shapes[0]
    for shape in shapes[1:]:result=result.fuse(shape)
    return result.removeSplitter()
def rounded_box(x,y,z,width,depth,height,radius):
    parts=[cylinder(cx,cy,z,radius,height) for cx in (x+radius,x+width-radius) for cy in (y+radius,y+depth-radius)]
    if width>2*radius:parts.append(box(x+radius,y,z,width-2*radius,depth,height))
    if depth>2*radius:parts.append(box(x,y+radius,z,width,depth-2*radius,height))
    return union(parts)
def capsule(x,y,z,length,width,height):return rounded_box(x-length/2,y-width/2,z,length,width,height,width/2)
def port(cx,bottom,width,height,side='rear',at=0,thickness=8):
    bevel=min(3.5,width/4,height/2-1)
    points=[(-width/2,bottom),(width/2,bottom),(width/2,bottom+height-bevel),
            (width/2-bevel,bottom+height),(-width/2+bevel,bottom+height),(-width/2,bottom+height-bevel)]
    if side=='rear':vertices=[V(cx+x,at,z) for x,z in points];vector=V(0,thickness,0)
    else:vertices=[V(at,cx+x,z) for x,z in points];vector=V(thickness,0,0)
    return Part.Face(Part.makePolygon(vertices+[vertices[0]])).extrude(vector)
def letters(text,height,depth):
    candidates=[Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/segoeuib.ttf',Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')]
    font=next((p for p in candidates if p.exists()),None)
    if font is None:return None
    chars=Part.makeWireString(text,str(font.parent)+os.sep,font.name,height)
    shapes=[Part.makeFace(wires,'Part::FaceMakerBullseye').extrude(V(0,0,depth)) for wires in chars if wires]
    return Part.makeCompound(shapes) if shapes else None
def label(text,cx,baseline,height=2.8,depth=.45,face='front'):
    shape=letters(text,height,depth)
    if shape is None:return None
    shape.rotate(V(0,0,0),V(1,0,0),90)
    if face=='rear':shape.rotate(V(0,0,0),V(0,0,1),180)
    b=shape.BoundBox
    y=(depth-.05-b.YMax) if face=='front' else (D-depth+.05-b.YMin)
    shape.translate(V(cx-(b.XMin+b.XMax)/2,y,baseline-b.ZMin))
    return shape
def top_label(text,cx,cy,z,height=4,depth=.6):
    shape=letters(text,height,depth)
    if shape is not None:
        b=shape.BoundBox;shape.translate(V(cx-(b.XMin+b.XMax)/2,cy-(b.YMin+b.YMax)/2,z))
    return shape

def power_symbol(cx,cz,depth=.5):
    # Engraved power/standby symbol, built from geometry rather than a font.
    # A 70-degree opening in the ring admits the separate vertical stroke.
    angles=[math.radians(125+290*i/80) for i in range(81)]
    points=[V(cx+3.0*math.cos(a),-.05,cz+3.0*math.sin(a)) for a in angles]
    points += [V(cx+2.1*math.cos(a),-.05,cz+2.1*math.sin(a)) for a in reversed(angles)]
    arc=Part.Face(Part.makePolygon(points+[points[0]])).extrude(V(0,depth+.05,0))
    stroke=box(cx-.425,-.05,cz,.85,depth+.05,3.65)
    return Part.makeCompound([arc,stroke])

def ir_cradle(cx,cz):
    # Floor-supported side guides avoid floating shelves during an upright base
    # print. Leads exit beneath the receiver through a short rear opening.
    inner_half=P['ir_body_width']/2+P['ir_side_clearance']
    wall=P['ir_cradle_wall']; outer_half=inner_half+wall
    back=T+P['ir_front_setback']+P['ir_body_depth']+P['ir_rear_clearance']
    bottom=FLOOR-.1; top=cz+P['ir_body_height']/2+1.2; height=top-bottom
    shape=union([box(cx-outer_half,T-.1,bottom,wall,back+1.0-T+.1,height),
                 box(cx+inner_half,T-.1,bottom,wall,back+1.0-T+.1,height),
                 box(cx-outer_half,back,bottom,2*outer_half,1.0,height)])
    wire_bottom=FLOOR+.3; wire_top=cz-P['ir_body_height']/2-1.0
    return shape.cut(box(cx-2.5,back-.2,wire_bottom,5,1.4,wire_top-wire_bottom)).removeSplitter()

def ir_window(cx,cz):
    return box(cx-P['ir_window_width']/2,-.3,cz-P['ir_window_height']/2,
               P['ir_window_width'],T+.65,P['ir_window_height'])

def sd_section(x,width,bottom,height):
    cy=P['sd_center_y']
    corners=[V(x,cy-width/2,bottom),V(x,cy+width/2,bottom),
             V(x,cy+width/2,bottom+height),V(x,cy-width/2,bottom+height)]
    return Part.makePolygon(corners+[corners[0]])

def sd_access():
    # A recessed wall brings the frame to the card; no PCB or port movement.
    # The flared mouth narrows before the rear lid-screw boss.
    bottom=P['sd_window_bottom']; width=P['sd_window_width']; height=P['sd_window_height']
    mouth_width=P['sd_mouth_width']; mouth_height=P['sd_mouth_height']
    shell=Part.makeLoft([
        sd_section(0,mouth_width+2*T,FLOOR-.1,bottom+mouth_height+T-(FLOOR-.1)),
        sd_section(SD_FACE,width+2*T,FLOOR-.1,bottom+height+T-(FLOOR-.1)),
        sd_section(SD_BACK,width+2*T,FLOOR-.1,bottom+height+T-(FLOOR-.1)),
    ],True,True)
    opening=Part.makeLoft([
        sd_section(-.4,mouth_width,bottom,mouth_height),
        sd_section(0,mouth_width,bottom,mouth_height),
        sd_section(SD_FACE,width,bottom,height),
        sd_section(SD_BACK+.3,width,bottom,height),
    ],True,True)
    return shell,opening

def make_base(heatset=False):
    outer=rounded_box(0,0,0,W,D,BH,P['corner_radius'])
    inner=rounded_box(T,T,FLOOR,W-2*T,D-2*T,BH+1,max(.8,P['corner_radius']-T))
    shape=outer.cut(inner)
    bosses=[cylinder(x,y,FLOOR-.1,4,BH-FLOOR+.1) for x,y in SCREWS]
    standoffs=[cylinder(x,y,FLOOR-.1,3.2,P['pcb_standoff_height']+.1) for x,y in PI_HOLES]
    anchors=[box(x-4,28,FLOOR-.1,8,4,4.1) for x in (12,W-12)]
    sd_shell,sd_opening=sd_access()
    shape=union([shape,*bosses,*standoffs,*anchors,ir_cradle(P['ir_center_x'],P['ir_center_z']),sd_shell])
    cuts=[ir_window(P['ir_center_x'],P['ir_center_z']),sd_opening]
    pilot=P['optional_insert_pilot'] if heatset else P['lid_screw_pilot']
    pilot_depth=P['optional_insert_pilot_depth'] if heatset else P['lid_screw_pilot_depth']
    for x,y in SCREWS:cuts.append(cylinder(x,y,BH-pilot_depth,pilot/2,pilot_depth+1))
    for x,y in PI_HOLES:cuts.append(cylinder(x,y,FLOOR+.7,P['pcb_mount_pilot']/2,P['pcb_standoff_height']+1))
    for control in CONTROLS:
        x,z=control['x'],control['z']
        cuts.append(cylinder(x,-.3,z,P['switch_hole']/2,T+1,V(0,1,0)))
        cuts.append(cylinder(x,P['switch_panel_thickness'],z,P['switch_nut_clearance_diameter']/2,T+1,V(0,1,0)))
        cuts.append(Part.makeCone(P['switch_hole']/2+.25,P['switch_hole']/2,.3,V(x,-.05,z),V(0,1,0)))
    cuts.append(port(P['pcb_origin_x']+P['hdmi_board_x'],P['port_cutout_bottom'],P['hdmi_cutout_width'],P['port_cutout_height'],at=D-5,thickness=7))
    usb_center=P['pcb_origin_x']+(P['usb_data_board_x']+P['usb_power_board_x'])/2
    cuts.append(port(usb_center,P['port_cutout_bottom'],P['usb_cutout_width'],P['port_cutout_height'],at=D-5,thickness=7))
    # microSD access is the flared, tall finger well cut above.
    for y in (14,19,24):
        cuts.append(box(-.2,y,9,T+.4,2,12))
        cuts.append(box(W-T-.2,y,9,T+.4,2,12))
    for x in (28,44,60):
        for y in (44,52,60):cuts.append(capsule(x,y,-.2,12,2,FLOOR+.4))
    for x in (12,W-12):cuts.append(box(x-2,27.7,FLOOR+1.2,4,4.6,1.8))
    for x,y in [(10,10),(W-10,10),(10,D-10),(W-10,D-10)]:cuts.append(cylinder(x,y,-.1,4.2,.65))
    for control in CONTROLS:
        if control['action']=='power':cuts.append(power_symbol(control['x'],control['symbol_center_z']))
        else:
            text_shape=label(control['label'],control['label_x'],control['label_z'],2.8,.45)
            if text_shape is not None:cuts.append(text_shape)
    for text,bx in [('HDMI',P['hdmi_board_x']),('USB',P['usb_data_board_x']),('PWR',P['usb_power_board_x'])]:
        text_shape=label(text,P['pcb_origin_x']+bx,3.1,1.8,.4,'rear')
        if text_shape is not None:cuts.append(text_shape)
    for cut in cuts:shape=shape.cut(cut)
    return shape.removeSplitter()

def make_lid():
    shape=rounded_box(0,0,BH,W,D,LT,P['corner_radius'])
    inset=T+P['lid_fit_clearance']
    rim=rounded_box(inset,inset,BH-2,W-2*inset,D-2*inset,2.1,P['corner_radius']-inset)
    rim=rim.cut(rounded_box(inset+1.2,inset+1.2,BH-2.1,W-2*(inset+1.2),D-2*(inset+1.2),2.4,max(.5,P['corner_radius']-inset-1.2)))
    for x,y in SCREWS:rim=rim.cut(cylinder(x,y,BH-2.2,4.4,2.5))
    shape=shape.fuse(rim);cuts=[]
    for x,y in SCREWS:
        cuts.append(cylinder(x,y,BH-.2,P['lid_screw_clearance']/2,LT+.5))
        cuts.append(Part.makeCone(P['lid_screw_clearance']/2,3.25,1.55,V(x,y,H-1.5)))
    for y in (42,46,50,54,58):cuts.append(capsule(W/2,y,BH-.2,32,1.8,LT+.4))
    for text,cx,cy,z,size in [('CHANNELBOX',W/2,15,H-.5,4.5),('ZERO 2 W / STREAM PLAYER',W/2,23,H-.4,1.6)]:
        text_shape=top_label(text,cx,cy,z,size,.7)
        if text_shape is not None:cuts.append(text_shape)
    for cut in cuts:shape=shape.cut(cut)
    return shape.removeSplitter()

def switch_coupon():
    # Upright panel reproduces the horizontal button-hole orientation of the base.
    shape=union([rounded_box(0,0,0,76,16,2.4,1),box(0,0,0,76,P['switch_panel_thickness'],24)])
    for x,diameter in zip((14,38,62),(7,7.2,7.4)):
        shape=shape.cut(cylinder(x,-.2,14,diameter/2,3,V(0,1,0)))
        text_shape=label(f'{diameter:.1f}',x,20,2.2,.4)
        if text_shape is not None:shape=shape.cut(text_shape)
    return shape.removeSplitter()

def ir_coupon():
    cx,cz=12.5,14.0
    shape=union([rounded_box(0,0,0,25,16,2.4,1),box(0,0,0,25,T,25),ir_cradle(cx,cz)])
    return shape.cut(ir_window(cx,cz)).removeSplitter()

def screw_coupon(heatset=False):
    width=66 if not heatset else 58
    shape=rounded_box(0,0,0,width,24,8,2)
    xs=(11,33,55) if not heatset else (11,29,47)
    diameters=(2.5,2.6,2.7) if not heatset else (4,4.2,4.4)
    for x,diameter in zip(xs,diameters):
        shape=shape.cut(cylinder(x,9,1.5,diameter/2,7))
        text_shape=top_label(f'{diameter:.1f}',x,18,7.5,2.6,.8)
        if text_shape is not None:shape=shape.cut(text_shape)
    return shape.removeSplitter()

def references():
    x,py=P['pcb_origin_x'],P['pcb_port_edge_y']
    pcb=rounded_box(x,py-30,PCB_BOTTOM,65,30,1.6,3)
    for hx,hy in PI_HOLES:pcb=pcb.cut(cylinder(hx,hy,PCB_BOTTOM-.1,1.375,2))
    parts=[('Zero2_PCB_reference',pcb,'#28704b')]
    # Simplified inserted card below the PCB, plus the straight removal path.
    parts.append(('MicroSD_card_reference',box(x-2.5,P['sd_center_y']-5.5,PCB_BOTTOM-1.2,15,11,1),'#d8b85d'))
    for name,bx,width,depth,height in [('MiniHDMI',12.4,11.2,7,3.2),('USB_data',41.4,7.8,5.8,2.8),('USB_power',54,7.8,5.8,2.8)]:
        parts.append((name+'_reference',box(x+bx-width/2,py-depth+.7,PCB_TOP,width,depth,height),'#b9c3c4'))
    parts.append(('CPU_reference',box(x+25,py-21,PCB_TOP,15,15,1.6),'#333c3d'))
    parts.append(('Heatsink_10mm_reference',box(x+25,py-21,PCB_TOP+1.6,15,15,10),'#8b989a'))
    # Reference for direct-solder wire clearance, not a fitted male header.
    parts.append(('GPIO_wire_space_reference',box(x+7,py-28,PCB_TOP,51,5,4),'#303d3b'))
    ix,iz=P['ir_center_x'],P['ir_center_z']
    iw,ih,idp=(P[key] for key in ('ir_body_width','ir_body_height','ir_body_depth'))
    parts.append(('IR_TSOP4838_reference',box(ix-iw/2,T+P['ir_front_setback'],iz-ih/2,iw,idp,ih),'#202424'))
    parts.append(('IR_lens_reference',cylinder(ix,T+.4,iz+1,1.8,.9,V(0,-1,0)),'#121818'))
    colors={'power':'#c95946','up':'#9cad67','down':'#3c4547'}
    for control in CONTROLS:
        cx,cz,action=control['x'],control['z'],control['action']
        body=cylinder(cx,T,cz,5.5,15,V(0,1,0))
        cap=cylinder(cx,-4,cz,3,4.1,V(0,1,0))
        parts.extend([(f'Switch_{action}_body_reference',body,'#253130'),(f'Switch_{action}_cap_reference',cap,colors[action])])
    return parts

def print_shape(shape,flip=False):
    result=shape.copy()
    if flip:result.rotate(V(W/2,D/2,0),V(1,0,0),180)
    b=result.BoundBox;result.translate(V(-b.XMin,-b.YMin,-b.ZMin))
    return result
def mesh_of(shape):return Mesh.Mesh(shape.tessellate(.12))

def main():
    doc=App.newDocument('ChannelBox_Model_1_Compact_F')
    base,lid=make_base(),make_lid();metrics={};assembly=[]
    parts=[('base',base,False),('lid',lid,True),('switch_fit_coupon',switch_coupon(),False),('ir_fit_coupon',ir_coupon(),False),
           ('screw_fit_coupon',screw_coupon(),False),('base_heatset_optional',make_base(True),False),
           ('insert_fit_coupon_optional',screw_coupon(True),False)]
    for name,shape,flip in parts:
        if not shape.isValid() or len(shape.Solids)!=1:raise RuntimeError(f'{name}: invalid or disconnected solid')
        printable=print_shape(shape,flip);mesh=mesh_of(printable)
        if not mesh.isSolid() or mesh.hasNonManifolds() or mesh.hasNonUniformOrientedFacets() or mesh.countComponents()!=1:raise RuntimeError(f'{name}: mesh validation failed')
        mesh.write(str(OUT/f'{name}.stl'));shape.exportStep(str(OUT/f'{name}.step'))
        metrics[name]={'solid_valid':True,'solid_count':1,'mesh_closed':True,'mesh_components':mesh.countComponents(),
                       'non_manifold_edges':False,'normal_orientation_issues':False,'triangles':mesh.CountFacets,
                       'volume_mm3':round(shape.Volume,3),'print_bounds_mm':[round(getattr(printable.BoundBox,a+'Length'),3) for a in ('X','Y','Z')]}
        if name in ('base','lid'):
            feature=doc.addObject('PartDesign::Feature',name);feature.Label=name.title();feature.Shape=shape;assembly.append(feature)
    overlap=base.common(lid).Volume
    if overlap>.01:raise RuntimeError('Base and lid overlap.')
    collisions={}
    for name,shape,color in references():
        volume=shape.common(base).Volume+shape.common(lid).Volume
        collisions[name]=round(volume,6)
        if volume>.01:raise RuntimeError(f'{name} overlaps printed plastic: {volume}')
        feature=doc.addObject('PartDesign::Feature',name);feature.Label=name.replace('_',' ');feature.Shape=shape
        feature.addProperty('App::PropertyString','ReferenceOnly');feature.ReferenceOnly='Simplified clearance envelope. Not printable.'
    envelopes=[];nuts=[]
    for control in CONTROLS:
        cx,cz=control['x'],control['z']
        envelope=cylinder(cx,T+.5,cz,P['switch_body_keepout_diameter']/2,P['switch_body_keepout_depth']-T-.5,V(0,1,0))
        if envelope.common(base).Volume>.01 or envelope.common(lid).Volume>.01:raise RuntimeError('Switch/wire envelope collides with enclosure.')
        if envelope.common(references()[0][1]).Volume>.01:raise RuntimeError('Switch body collides with PCB.')
        nut=cylinder(cx,P['switch_panel_thickness']+.05,cz,P['switch_nut_clearance_diameter']/2,1.5,V(0,1,0))
        if nut.common(base).Volume>.01 or nut.common(lid).Volume>.01:raise RuntimeError('Switch nut clearance collides with enclosure.')
        if any(envelope.common(other).Volume>.01 for other in envelopes):raise RuntimeError('Switch body envelopes overlap.')
        if any(nut.common(other).Volume>.01 for other in nuts):raise RuntimeError('Switch nut envelopes overlap.')
        envelopes.append(envelope);nuts.append(nut)
    # Check the whole withdrawal path, not only the inserted card envelope.
    extraction=box(-1,P['sd_center_y']-5.5,PCB_BOTTOM-1.2,P['pcb_origin_x']+14,11,1)
    sd_path_overlap=extraction.common(base).Volume
    sd_boss_overlap=sd_access()[1].common(cylinder(SCREWS[2][0],SCREWS[2][1],FLOOR,4,BH-FLOOR)).Volume
    if sd_path_overlap>.001:raise RuntimeError('SD-card extraction path intersects printed plastic.')
    if sd_boss_overlap>.001:raise RuntimeError('SD finger opening cuts the rear lid screw boss.')
    dimensions=doc.addObject('Spreadsheet::Sheet','Dimensions')
    for row,(key,value) in enumerate(P.items(),1):dimensions.set(f'A{row}',key);dimensions.set(f'B{row}',str(value))
    doc.recompute();doc.saveAs(str(OUT/'model_1_compact.FCStd'));Part.export(assembly,str(OUT/'channelbox_assembly.step'))
    metrics['assembly']={'external_mm':[W,D,H],'pcb_mm':[65,30,1.6],'mount_pattern_mm':[58,23],
                         'ir_window_mm':[P['ir_window_width'],P['ir_window_height']],
                         'ir_window_center_xz_mm':[P['ir_center_x'],P['ir_center_z']],
                         'ir_mount':'Adhesive cradle; bare TSOP4838; leads downward',
                         'ir_body_mm':[P['ir_body_width'],P['ir_body_height'],P['ir_body_depth']],
                         'ir_pocket_internal_mm':[P['ir_body_width']+2*P['ir_side_clearance'],P['ir_body_depth']+P['ir_rear_clearance']],
                         'mount_centers_mm':PI_HOLES,'pcb_bottom_mm':PCB_BOTTOM,'button_holes_mm':P['switch_hole'],
                         'sd_access':{'mouth_width_height_mm':[P['sd_mouth_width'],P['sd_mouth_height']],
                                      'inner_window_width_height_mm':[P['sd_window_width'],P['sd_window_height']],
                                      'window_bottom_mm':P['sd_window_bottom'],'outside_recess_depth_mm':SD_FACE,
                                      'inner_frame_to_pcb_gap_mm':P['sd_board_clearance'],
                                      'extraction_path_overlap_mm3':round(sd_path_overlap,6),
                                      'rear_screw_boss_cut_mm3':round(sd_boss_overlap,6)},
                         'controls_xz_mm':{c['action']:[c['x'],c['z']] for c in CONTROLS},
                         'front_labels':['power symbol','CH+','CH-'],'ir_label':False,
                         'channel_center_spacing_mm':16.0,'switch_nut_envelopes_clear':True,
                         'base_lid_overlap_mm3':round(overlap,6),'hardware_overlap_mm3':collisions,
                         'fit_status':'CAD clearance checked; physical fit and thermal testing remain',
                         'printer':'Ender 3; use supplied orientations and your printer profile'}
    (DOCS/'validation.json').write_text(json.dumps(metrics,indent=2),encoding='utf-8')
    render=[]
    for name,shape,color in [('Base',base,'#4d6160'),('Lid',lid,'#e4e2d3'),*references()]:
        vertices,faces=shape.tessellate(.35)
        render.append({'name':name,'color':color,'vertices':[[v.x,v.y,v.z] for v in vertices],'faces':faces})
    (DOCS/'render_meshes.json').write_text(json.dumps(render),encoding='utf-8')
    print(json.dumps(metrics,indent=2),flush=True);App.closeDocument(doc.Name)

if __name__=='__main__':main()
