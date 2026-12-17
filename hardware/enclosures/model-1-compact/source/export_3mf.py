from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET
import FreeCAD
import Mesh
ROOT=Path(__file__).resolve().parent.parent

def write_3mf():
    ns='http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
    ET.register_namespace('',ns)
    def tag(name):return '{'+ns+'}'+name
    model=ET.Element(tag('model'),{'unit':'millimeter','{http://www.w3.org/XML/1998/namespace}lang':'en-US'})
    metadata=ET.SubElement(model,tag('metadata'),{'name':'Title'})
    metadata.text='ChannelBox Model 1 compact revision F - vertical controls, base and lid (geometry only)'
    resources=ET.SubElement(model,tag('resources'))
    build=ET.SubElement(model,tag('build'))
    for ident,(name,dy) in enumerate([('base',5),('lid',104)],1):
        mesh=Mesh.Mesh(str(ROOT/'exports'/f'{name}.stl'))
        if not mesh.isSolid():raise RuntimeError(f'{name} STL is not closed.')
        points,facets=mesh.Topology
        obj=ET.SubElement(resources,tag('object'),{'id':str(ident),'type':'model','name':name})
        geometry=ET.SubElement(obj,tag('mesh'))
        vertices=ET.SubElement(geometry,tag('vertices'))
        triangles=ET.SubElement(geometry,tag('triangles'))
        for v in points:ET.SubElement(vertices,tag('vertex'),{'x':f'{v.x:.6f}','y':f'{v.y:.6f}','z':f'{v.z:.6f}'})
        for f in facets:ET.SubElement(triangles,tag('triangle'),{'v1':str(f[0]),'v2':str(f[1]),'v3':str(f[2])})
        ET.SubElement(build,tag('item'),{'objectid':str(ident),'transform':f'1 0 0 0 1 0 0 0 1 5 {dy} 0'})
    with zipfile.ZipFile(ROOT/'exports/enclosure_parts.3mf','w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels','<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr('3D/3dmodel.model',ET.tostring(model,encoding='utf-8',xml_declaration=True))
    # Reopen and validate the package, object references and triangle indices.
    with zipfile.ZipFile(ROOT/'exports/enclosure_parts.3mf') as z:
        tree=ET.fromstring(z.read('3D/3dmodel.model'))
        objects=tree.find(tag('resources')).findall(tag('object'))
        assert len(objects)==2 and len(tree.find(tag('build')).findall(tag('item')))==2
        for obj in objects:
            geometry=obj.find(tag('mesh'))
            count=len(geometry.find(tag('vertices')))
            assert count>0
            for tri in geometry.find(tag('triangles')):
                assert all(0<=int(tri.get(key))<count for key in ('v1','v2','v3'))

if __name__=="__main__":
    write_3mf()
    print("Geometry-only 3MF validated.",flush=True)
