"""Portable geometry-only 3MF plates; intentionally no printer profile or G-code."""
from pathlib import Path
import zipfile, json
import xml.etree.ElementTree as ET
import FreeCAD, Mesh
ROOT=Path(__file__).resolve().parent.parent
NS='http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
ET.register_namespace('',NS)
def tag(name):return '{'+NS+'}'+name

def write_plate(filename,parts):
    model=ET.Element(tag('model'),{'unit':'millimeter','{http://www.w3.org/XML/1998/namespace}lang':'en-US'})
    ET.SubElement(model,tag('metadata'),{'name':'Title'}).text='ChannelBox Model 2 revision B / '+filename+' / geometry only'
    resources=ET.SubElement(model,tag('resources'));build=ET.SubElement(model,tag('build'))
    boxes=[]
    for ident,(name,x,y) in enumerate(parts,1):
        mesh=Mesh.Mesh(str(ROOT/'exports'/f'{name}.stl')); assert mesh.isSolid()
        b=mesh.BoundBox; assert x>=0 and y>=0 and x+b.XLength<=220 and y+b.YLength<=220
        extent=(x,y,x+b.XLength,y+b.YLength)
        assert not any(extent[0]<o[2] and extent[2]>o[0] and extent[1]<o[3] and extent[3]>o[1] for o in boxes), 'Packed parts overlap'
        boxes.append(extent)
        points,facets=mesh.Topology
        obj=ET.SubElement(resources,tag('object'),{'id':str(ident),'type':'model','name':name})
        geometry=ET.SubElement(obj,tag('mesh'));vertices=ET.SubElement(geometry,tag('vertices'));triangles=ET.SubElement(geometry,tag('triangles'))
        for v in points:ET.SubElement(vertices,tag('vertex'),{'x':f'{v.x:.6f}','y':f'{v.y:.6f}','z':f'{v.z:.6f}'})
        for f in facets:ET.SubElement(triangles,tag('triangle'),{'v1':str(f[0]),'v2':str(f[1]),'v3':str(f[2])})
        ET.SubElement(build,tag('item'),{'objectid':str(ident),'transform':f'1 0 0 0 1 0 0 0 1 {x} {y} 0'})
    path=ROOT/'exports'/filename
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels','<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr('3D/3dmodel.model',ET.tostring(model,encoding='utf-8',xml_declaration=True))
    with zipfile.ZipFile(path) as z:
        tree=ET.fromstring(z.read('3D/3dmodel.model'));assert len(tree.find(tag('build')))==len(parts)
        for obj in tree.find(tag('resources')):
            geom=obj.find(tag('mesh'));count=len(geom.find(tag('vertices')))
            assert count>0
            for tri in geom.find(tag('triangles')):assert all(0<=int(tri.get(k))<count for k in ('v1','v2','v3'))
    return {'file':filename,'objects':len(parts),'bed_mm':[220,220],'bounds_xy_mm':boxes}

def main():
    plates=[]
    plates.append(write_plate('01_button_test.3mf',[('button_fit_jig',10,10),('carrier_power',60,10),('key_power',100,10)]))
    plates.append(write_plate('02_base.3mf',[('base',15,15)]))
    plates.append(write_plate('03_lid.3mf',[('lid',15,15)]))
    plates.append(write_plate('04_front_and_small_parts.3mf',[
        ('fascia',10,10),('display_blank',10,50),('display_retainer',85,50),
        ('carrier_power',10,90),('carrier_channels',45,90),('key_power',85,90),
        ('key_up',110,90),('key_down',135,90),('ir_keeper',165,90),
        *[('adhesive_foot',x,140) for x in (85,110,135,160)]]))
    (ROOT/'docs/plate_validation.json').write_text(json.dumps(plates,indent=2))
    print('Four geometry-only plates validated within 220 x 220 mm.',flush=True)

if __name__=='__main__':main()
