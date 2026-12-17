"""ChannelBox Model 2 revision B: exact solids, printable meshes and clearance checks.

Run with FreeCAD 1.0 bundled Python. Coordinate system: X right, Y rear,
Z up. Reference hardware is deliberately simplified and never printable.
The switch cap projection is adjustable: test the supplied jig first.
"""
from pathlib import Path
import json, math, os
import FreeCAD as App
import Part, Mesh

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'exports'; DOCS=ROOT/'docs'
OUT.mkdir(exist_ok=True); DOCS.mkdir(exist_ok=True)
P=json.loads((ROOT/'source/dimensions.json').read_text())
V=App.Vector
W,D,H=[P[k] for k in ('width','depth','height')]
T,F,LT=[P[k] for k in ('wall','floor','lid')]; BH=H-LT
PCB_Z=F+P['pcb_standoff_height']; PY=P['pcb_port_edge_y']; PX=P['pcb_origin_x']
PI_HOLES=[(PX+x,PY-y) for x in (3.5,61.5) for y in (3.5,26.5)]
LID_HOLES=[(x,y) for x in (5.5,W-5.5) for y in (5.5,D-5.5)]
FASCIA_HOLES=[(x,z) for x in (9.4,180.6) for z in (9.0,33.2)]
CONTROLS=P['controls']

def box(x,y,z,dx,dy,dz): return Part.makeBox(dx,dy,dz,V(x,y,z))
def cyl(x,y,z,r,h,axis=V(0,0,1)): return Part.makeCylinder(r,h,V(x,y,z),axis)
def union(shapes):
    s=shapes[0]
    for other in shapes[1:]: s=s.fuse(other)
    return s.removeSplitter()
def rounded(x,y,z,w,d,h,r):
    return union([*[cyl(a,b,z,r,h) for a in (x+r,x+w-r) for b in (y+r,y+d-r)],
                  box(x+r,y,z,w-2*r,d,h),box(x,y+r,z,w,d-2*r,h)])
def panel(cx,y,cz,w,h,depth,r=.7):
    s=rounded(-w/2,-h/2,0,w,h,depth,r)
    s.rotate(V(),V(1,0,0),90); s.translate(V(cx,y+depth,cz)); return s
def xz_profile(points,y,depth):
    pts=[V(x,y,z) for x,z in points]
    return Part.Face(Part.makePolygon(pts+[pts[0]])).extrude(V(0,depth,0))
def xy_profile(points,z,height):
    pts=[V(x,y,z) for x,y in points]
    return Part.Face(Part.makePolygon(pts+[pts[0]])).extrude(V(0,0,height))
def cut_many(shape,cuts):
    for c in cuts: shape=shape.cut(c)
    return shape.removeSplitter()
def text_shape(text,cx,y,z,size=2.6,depth=.4):
    candidates=[Path('C:/Windows/Fonts/segoeuib.ttf'),Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')]
    font=next((p for p in candidates if p.exists()),None)
    if font is None: raise RuntimeError('Install Segoe UI Bold or DejaVu Sans Bold for engraved labels.')
    wires=Part.makeWireString(text,str(font.parent)+os.sep,font.name,size)
    s=Part.makeCompound([Part.makeFace(w,'Part::FaceMakerBullseye').extrude(V(0,0,depth)) for w in wires if w])
    s.rotate(V(),V(1,0,0),90); b=s.BoundBox
    s.translate(V(cx-(b.XMin+b.XMax)/2,y+depth-b.YMax,z-b.ZMin)); return s
def power_symbol(cx,y,cz):
    angles=[math.radians(125+290*i/80) for i in range(81)]
    pts=[(cx+2.65*math.cos(a),cz+2.65*math.sin(a)) for a in angles]
    pts += [(cx+1.95*math.cos(a),cz+1.95*math.sin(a)) for a in reversed(angles)]
    return union([xz_profile(pts,y,.45),box(cx-.35,y,cz,.7,.45,3.2)])

def sd_section(x,width,bottom,height):
    cy=P['sd_center_y']; pts=[V(x,cy-width/2,bottom),V(x,cy+width/2,bottom),V(x,cy+width/2,bottom+height),V(x,cy-width/2,bottom+height)]
    return Part.makePolygon(pts+[pts[0]])
def sd_access():
    back=PX-1; face=back-T; b=P['sd_window_bottom']
    w,h,mw,mh=[P[k] for k in ('sd_window_width','sd_window_height','sd_mouth_width','sd_mouth_height')]
    shell=Part.makeLoft([sd_section(x,ww+2*T,F-.1,b+hh+T-F+.1) for x,ww,hh in [(0,mw,mh),(face,w,h),(back,w,h)]],True,True)
    opening=Part.makeLoft([sd_section(x,ww,b,hh) for x,ww,hh in [(-.4,mw,mh),(0,mw,mh),(face,w,h),(back+.3,w,h)]],True,True)
    return shell,opening
def rear_port(cx,w):
    b=7.4; h=10.6; bevel=3.5
    pts=[(cx-w/2,b),(cx+w/2,b),(cx+w/2,b+h-bevel),(cx+w/2-bevel,b+h),(cx-w/2+bevel,b+h),(cx-w/2,b+h-bevel)]
    return xz_profile(pts,D-5,7)

def ir_cradle():
    cx=P['ir_center_x']
    # Floor-supported guides, front support shelf; leads leave through the open rear.
    s=union([box(cx-5.3,2.3,F-.1,2,8.2,28.8-F+.1),
             box(cx+3.3,2.3,F-.1,2,8.2,28.8-F+.1),
             box(cx-3.4,2.3,18.4,6.8,1.9,1.1)])
    # A 45-degree ramp supports the shallow front shelf during an upright print.
    pts=[V(cx-3.4,2.3,16.5),V(cx-3.4,2.3,18.4),V(cx-3.4,4.2,18.4)]
    ramp=Part.Face(Part.makePolygon(pts+[pts[0]])).extrude(V(6.8,0,0))
    s=s.fuse(ramp)
    # Keeper drops in from above. No snap tabs, no glue against the optical face.
    return s.cut(box(cx-4.25,8.5,19.1,8.5,1.8,11)).removeSplitter()
def ir_keeper():
    cx=P['ir_center_x']
    return union([box(cx-4,8.7,19.4,8,1.4,9.4),
                  box(cx-6,8.7,28.8,12,1.4,2),
                  box(cx-3.1,3.0,26.8,6.2,5.8,2),
                  box(cx-3.1,8.5,22.0,6.2,.5,3.8)])

def make_base():
    s=rounded(0,0,0,W,D,BH,3.5).cut(rounded(T,T,F,W-2*T,D-2*T,BH+1,1.1))
    extras=[cyl(x,y,F-.1,4,BH-F+.1) for x,y in LID_HOLES]
    extras += [cyl(x,y,F-.1,3.2,P['pcb_standoff_height']+.1) for x,y in PI_HOLES]
    extras += [box(x-2.8,1.8,F-.1,5.6,5,36-F+.1) for x in (9.4,180.6)]
    for cx in (22,168): extras += [cyl(cx+dx,21,F-.1,3.2,3.1) for dx in (-8.7,8.7)]
    sd_shell,sd_cut=sd_access(); extras += [sd_shell,ir_cradle()]
    # Wire tie saddles, safely away from Pi and controls.
    extras += [box(x-4,y-2,F-.1,8,4,4.1) for x,y in [(36,62),(116,62),(160,82)]]
    s=union([s,*extras]); cuts=[]
    # Fascia rebate leaves 0.6 mm of front wall behind it.
    cuts += [box(5.7,-.2,5.7,178.6,2.0,32.0)]
    # Open to the top: a lid skirt closes this notch, avoiding a 77 mm bridge.
    cuts += [box(36.5,1.7,10.5,77,6,BH-10.5+.3)]
    for c in CONTROLS: cuts += [panel(c['x'],1.7,c['z'],17,12,2.3,1)]
    cuts += [panel(126,-.2,24,5.4,6.0,3,.7),sd_cut]
    for x,y in LID_HOLES: cuts += [cyl(x,y,BH-7,1.3,8)]
    for x,y in PI_HOLES: cuts += [cyl(x,y,F+.7,1.1,P['pcb_standoff_height']+1)]
    for cx in (22,168):
        for dx in (-8.7,8.7): cuts += [cyl(cx+dx,21,1.4,1.1,5)]
    for x,z in FASCIA_HOLES: cuts += [cyl(x,1.75,z,1.1,4.7,V(0,1,0))]
    cuts += [rear_port(PX+12.4,19),rear_port(PX+47.7,27)]
    for y in (43,50,57,64):
        for x in (-.2,W-T-.2): cuts += [box(x,y,15,T+.4,2.2,8)]
    for x in (29,45,61):
        for y in (96,104,112): cuts += [rounded(x-5,y-1.1,-.2,10,2.2,F+.4,1)]
    for x,y in [(36,62),(116,62),(160,82)]: cuts += [box(x-2,y-2.3,F+1.2,4,4.6,1.6)]
    # A shallow lower-front belt line gives the face the cable-box chin.
    cuts += [box(3,-.1,3.4,W-6,.55,.6)]
    return cut_many(s,cuts)

def make_lid():
    s=rounded(0,0,BH,W,D,LT,3.5)
    inset=T+.35
    rim=rounded(inset,inset,BH-2.6,W-2*inset,D-2*inset,2.7,.7)
    rim=rim.cut(rounded(inset+1.2,inset+1.2,BH-2.7,W-2*(inset+1.2),D-2*(inset+1.2),3,.5))
    for x,y in LID_HOLES: rim=rim.cut(cyl(x,y,BH-2.8,4.4,3))
    # Lid also traps the IR keeper with 0.4 mm clearance when assembled.
    s=union([s,rim,box(36.6,1.8,37.5,76.8,.6,1.6),box(121,8.2,31.2,10,2.4,7.9)]); cuts=[]
    for x,y in LID_HOLES:
        cuts += [cyl(x,y,BH-.2,1.7,LT+.4),Part.makeCone(1.7,3.25,1.55,V(x,y,H-1.5))]
    for x in (124,138,152,166):
        for y in (74,81,88,95,102): cuts += [rounded(x-5,y-1.1,BH-.2,10,2.2,LT+.4,1)]
    # Recessed surround to the vent bank, 0.35 deep.
    border=rounded(115,67,H-.35,61,42,.5,2).cut(rounded(115.65,67.65,H-.5,59.7,40.7,.9,1.35))
    cuts += [border]
    return cut_many(s,cuts)

def make_fascia():
    s=panel(95,0,21.7,178,31.4,1.8,1)
    s=union([s,*[cyl(x,1.7,23,3,3.7,V(0,1,0)) for x in (40,110)]])
    cuts=[panel(75,-.2,23,58,18,2.3,1.0),panel(126,-.2,24,5.4,6,2.3,.7)]
    for c in CONTROLS: cuts += [panel(c['x'],-.2,c['z'],13.6,8.6,2.4,.9)]
    for x,z in FASCIA_HOLES: cuts += [cyl(x,-.2,z,1.45,2.4,V(0,1,0))]
    for x in (40,110): cuts += [cyl(x,2.0,23,1.1,3.8,V(0,1,0))]
    cuts += [text_shape('CHANNELBOX',75,-.05,8.5,2.6),text_shape('CH+',148,-.05,26.8,2.4),text_shape('CH-',148,-.05,10.8,2.4)]
    return cut_many(s,cuts)

def make_key(c):
    x,z=c['x'],c['z']
    s=union([panel(x,-1,z,13,8,2.85,.6),panel(x,1.8,z,16.2,11.2,1.2,1)])
    if c['name']=='power': cut=power_symbol(x,-1.05,z-.2)
    else:
        sign=1 if c['name']=='up' else -1
        pts=[(x-2.7,z-sign*1.6),(x+2.7,z-sign*1.6),(x,z+sign*1.9)]
        cut=xz_profile(pts,-1.05,.45)
    return s.cut(cut).removeSplitter()

def carrier(cx,centres):
    s=box(cx-9,7,2.4,18,1.8,33.3)
    # Narrow stems avoid the fascia pillars. Rear wings carry adjustment slots.
    for sign in (-1,1):
        profile=[(6.4,7),(9,7),(9,9),(11,12),(11,29),(6.4,29)]
        foot=xy_profile([(cx+sign*x,y) for x,y in profile],5.4,2.4)
        s=s.fuse(foot)
    cuts=[cyl(cx,6.8,z,3.6,2.3,V(0,1,0)) for z in centres]
    for dx in (-8.7,8.7): cuts += [rounded(cx+dx-1.45,17,5.2,2.9,8,2.8,1.4)]
    return cut_many(s,cuts)

def display_blank():
    return union([panel(75,.2,23,57.5,17.5,1.65,.8),panel(75,1.8,23,63,23,1.2,1.0)])
def display_retainer():
    s=union([box(37,5.4,20.8,76,2.4,4.4),box(44,3,21.8,62,2.5,2.4)])
    return cut_many(s,[cyl(x,5.2,23,1.4,3,V(0,1,0)) for x in (40,110)])
def foot(): return rounded(0,0,0,16,16,3,3)
def jig():
    s=union([rounded(0,0,0,36,34,2.4,2),box(0,0,0,36,1.8,35.7),
             *[cyl(x,21,2.3,3.2,3.1) for x in (9.3,26.7)]])
    return cut_many(s,[panel(18,-.2,21,13.6,8.6,2.3,.9),*[cyl(x,21,1.4,1.1,5) for x in (9.3,26.7)]])

def moved(s,dx=0,dy=0,dz=0):
    n=s.copy(); n.translate(V(dx,dy,dz)); return n
def printable(s,orientation):
    n=s.copy()
    if orientation=='top_down': n.rotate(V(),V(1,0,0),180)
    elif orientation=='front_down': n.rotate(V(),V(1,0,0),90)
    elif orientation=='back_down': n.rotate(V(),V(1,0,0),-90)
    b=n.BoundBox; n.translate(V(-b.XMin,-b.YMin,-b.ZMin)); return n
def references():
    pcb=rounded(PX,PY-30,PCB_Z,65,30,1.6,3)
    for x,y in PI_HOLES: pcb=pcb.cut(cyl(x,y,PCB_Z-.1,1.375,2))
    refs=[('Pi_PCB_reference',pcb,'#2a8054'),('SD_card_reference',box(PX-2.5,96.3,PCB_Z-1.2,15,11,1),'#bcaa7d')]
    for name,bx,w,d,h in [('HDMI',12.4,11.2,7,3.2),('USB_data',41.4,7.8,5.8,2.8),('USB_power',54,7.8,5.8,2.8)]:
        refs += [(name+'_reference',box(PX+bx-w/2,PY-d+.7,PCB_Z+1.6,w,d,h),'#a7abad')]
    refs += [('CPU_reference',box(PX+25,PY-21,PCB_Z+1.6,15,15,1.6),'#343739'),
             ('GPIO_wire_reference',box(PX+7,PY-28,PCB_Z-4,51,5,4),'#30393a'),
             ('IR_body_reference',box(123,2.7,19.525,6,5.6,6.95),'#25202a'),
             ('IR_lens_reference',cyl(126,2.8,24,1.8,.9,V(0,-1,0)),'#19151d')]
    for c in CONTROLS:
        cx,cz=c['x'],c['z']
        refs += [(f"Switch_{c['name']}_body_reference",cyl(cx,8.8,cz,5.5,15,V(0,1,0)),'#4d5150'),
                 (f"Switch_{c['name']}_cap_reference",cyl(cx,3,cz,3,4.05,V(0,1,0)),'#9b5651')]
    return refs

def validate(parts,refs):
    result={'parts':{},'clearances':{},'warning':'CAD checked only. Print button jig first; physical fit and thermal tests remain.'}
    for name,shape,ori,color in parts:
        assert shape.isValid() and len(shape.Solids)==1, f'{name}: invalid/disconnected solid'
        p=printable(shape,ori); mesh=Mesh.Mesh(p.tessellate(.12))
        assert mesh.isSolid() and not mesh.hasNonManifolds() and not mesh.hasNonUniformOrientedFacets() and mesh.countComponents()==1, f'{name}: bad mesh'
        mesh.write(str(OUT/f'{name}.stl')); shape.exportStep(str(OUT/f'{name}.step'))
        b=p.BoundBox
        result['parts'][name]={'valid_solid':True,'watertight_mesh':True,'components':1,'facets':mesh.CountFacets,
                              'orientation':ori,'bounds_mm':[round(b.XLength,3),round(b.YLength,3),round(b.ZLength,3)],'volume_mm3':round(shape.Volume,2)}
        assert b.XLength<=220 and b.YLength<=220, f'{name}: outside Ender 3 bed'
        print('Exported',name,flush=True)
    shapes={name:s for name,s,_,_ in parts}
    # Fit jig and optional feet are not in the assembled model.
    assembly={k:s for k,s in shapes.items() if k not in ('button_fit_jig','adhesive_foot')}
    collisions={}
    for i,(a,s) in enumerate(assembly.items()):
        for b,t in list(assembly.items())[i+1:]:
            vol=s.common(t).Volume
            if vol>.001: collisions[f'{a}/{b}']=round(vol,6)
    assert not collisions, f'Plastic assembly collisions: {collisions}'
    result['clearances']['plastic_overlap_mm3']=collisions
    ref_collisions={}
    for name,ref,_ in refs:
        for part,s in assembly.items():
            vol=s.common(ref).Volume
            if vol>.001: ref_collisions[f'{name}/{part}']=round(vol,6)
    assert not ref_collisions, f'Hardware reference collisions: {ref_collisions}'
    result['clearances']['hardware_overlap_mm3']=ref_collisions
    # Full permitted key travel must remain clear, not merely the rest position.
    for c in CONTROLS:
        for dy in (0,.4,.8,1.2):
            key=moved(shapes['key_'+c['name']],dy=dy)
            for name in ('base','fascia','carrier_power','carrier_channels','lid'):
                vol=key.common(shapes[name]).Volume
                assert vol<.001, f"{c['name']} key at {dy}: {name} collision {vol}"
    result['clearances']['key_travel_checked_mm']=[0,.4,.8,1.2]
    for name in ('carrier_power','carrier_channels'):
        for dy in (-2.5,0,2.5):
            for other in ('base','lid','fascia'):
                assert moved(shapes[name],dy=dy).common(shapes[other]).Volume<.001, f'{name} adjustment collides with {other}'
    result['clearances']['carrier_adjustment_checked_mm']=[-2.5,0,2.5]
    # Keeper must be removable vertically with the lid off, not just fit at rest.
    for dz in (0,2,5,10,15):
        keeper=moved(shapes['ir_keeper'],dz=dz)
        assert keeper.common(shapes['base']).Volume<.001, f'IR keeper removal obstructed at {dz}'
        for name,ref,_ in refs:
            if name.startswith('IR_'):assert keeper.common(ref).Volume<.001, f'IR keeper hits receiver at {dz}'
    result['clearances']['ir_keeper_lift_checked_mm']=[0,2,5,10,15]
    # Conservative nut cylinders and rear switch/wiring volumes.
    for c in CONTROLS:
        nut=cyl(c['x'],8.85,c['z'],7,1.5,V(0,1,0))
        wire=cyl(c['x'],10.4,c['z'],6,20.6,V(0,1,0))
        for target in ('base','lid','carrier_power','carrier_channels'):
            for kind,s in [('nut',nut),('wire',wire)]:
                assert s.common(shapes[target]).Volume<.001, f"{c['name']} {kind} collides with {target}"
    result['clearances']['nut_diameter_mm']=14
    result['clearances']['wire_envelope_diameter_length_mm']=[12,20.6]
    extraction=box(-1,96.3,PCB_Z-1.2,PX+14,11,1)
    assert extraction.common(shapes['base']).Volume<.001, 'SD withdrawal path obstructed'
    assert sd_access()[1].common(cyl(5.5,D-5.5,F,4,BH-F)).Volume<.001, 'SD opening cuts rear screw post'
    result['clearances']['sd_extraction_clear']=True
    # Future display volume is reserved, not a promise to fit an unselected module.
    bay=box(40,7.8,8,70,14,27.5)
    assert all(bay.common(s).Volume<.001 for s in assembly.values()), 'Future display bay obstructed'
    result['clearances']['future_display_bay_mm']=[70,14,27.5]
    result['assembly']={'width_depth_height_mm':[W,D,H],'pcb_holes_xy_mm':PI_HOLES,'pcb_standoffs_mm':P['pcb_standoff_height'],
                        'pcb_bottom_z_mm':PCB_Z,'front_key_protrusion_mm':1,'display_opening_mm':[58,18],
                        'sensor':'Bare TSOP4838; 6 x 6.95 x 5.6 mm nominal body; eye faces front; legs down',
                        'native_ports':'rear mini-HDMI and two micro-USB; left recessed microSD'}
    (DOCS/'validation.json').write_text(json.dumps(result,indent=2))
    return result

def main():
    parts=[('base',make_base(),'floor_down','#3d4144'),('lid',make_lid(),'top_down','#45494b'),
           ('fascia',make_fascia(),'front_down','#28242b'),('display_blank',display_blank(),'back_down','#582630'),
           ('display_retainer',display_retainer(),'back_down','#777b7b'),
           ('carrier_power',carrier(22,[21]),'front_down','#858b85'),
           ('carrier_channels',carrier(168,[12,28]),'front_down','#858b85'),
           ('ir_keeper',ir_keeper(),'back_down','#8b8e85'),
           *[('key_'+c['name'],make_key(c),'back_down','#707577') for c in CONTROLS],
           ('button_fit_jig',jig(),'floor_down','#6d7973'),('adhesive_foot',foot(),'floor_down','#252a2b')]
    refs=references(); validate(parts,refs)
    doc=App.newDocument('ChannelBox_Model_2_Cable_Box_B'); assembly=[]; render=[]
    for name,shape,ori,color in parts:
        if name in ('button_fit_jig','adhesive_foot'): continue
        obj=doc.addObject('PartDesign::Feature',name); obj.Shape=shape; assembly.append(obj)
        obj.addProperty('App::PropertyString','PrintOrientation'); obj.PrintOrientation=ori
        vertices,faces=shape.tessellate(.28)
        render += [{'name':name,'color':color,'vertices':[[v.x,v.y,v.z] for v in vertices],'faces':faces}]
    for name,shape,color in refs:
        obj=doc.addObject('PartDesign::Feature',name); obj.Shape=shape
        obj.addProperty('App::PropertyString','ReferenceOnly'); obj.ReferenceOnly='Simplified envelope; not printable'
        vertices,faces=shape.tessellate(.35)
        render += [{'name':name,'color':color,'vertices':[[v.x,v.y,v.z] for v in vertices],'faces':faces}]
    doc.recompute();doc.saveAs(str(OUT/'model_2_cable_box.FCStd'));Part.export(assembly,str(OUT/'channelbox_retro_assembly.step'))
    (DOCS/'render_meshes.json').write_text(json.dumps(render))
    App.closeDocument(doc.Name)
    print('Model 2 revision B CAD and clearance checks passed.',flush=True)

if __name__=='__main__': main()
