"""Package the printable revision and editable CAD, checking exported meshes."""
from pathlib import Path
import hashlib
import json
import zipfile
import FreeCAD
import Mesh

ROOT=Path(__file__).resolve().parent.parent
ARCHIVE=ROOT.parent/(ROOT.name+'.zip')

def main():
    meshes=[]
    for file in sorted((ROOT/'exports').glob('*.stl')):
        mesh=Mesh.Mesh(str(file))
        assert mesh.isSolid() and mesh.countComponents()==1,file.name
        assert not mesh.hasNonManifolds() and not mesh.hasNonUniformOrientedFacets(),file.name
        meshes.append({'file':file.name,'triangles':mesh.CountFacets,'closed':True,'components':1})
    assert len(meshes)==7
    assert (ROOT/'exports/channelbox_zero2_revE.FCStd').exists()
    assert not (ROOT/'exports/channelbox_zero2_revC.FCStd').exists()
    files=[]
    for file in sorted(ROOT.rglob('*')):
        if not file.is_file() or '__pycache__' in file.parts:continue
        relative=file.relative_to(ROOT)
        if len(relative.parts)==1 and file.name!='README.md':continue
        if file.suffix.lower() not in ('.py','.json','.svg','.png','.md','.stl','.step','.fcstd','.3mf'):continue
        if file.name in ('package-verification.json','delivery-receipt.json'):continue
        files.append(file)
    with zipfile.ZipFile(ARCHIVE,'w',zipfile.ZIP_DEFLATED) as bundle:
        for file in files:bundle.write(file,ROOT.name+'/'+file.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(ARCHIVE) as bundle:
        assert bundle.testzip() is None
        for name in ('base.stl','base_heatset_optional.stl','lid.stl'):
            assert bundle.read(ROOT.name+'/exports/'+name)==(ROOT/'exports'/name).read_bytes()
    result={'revision':'E','archive':str(ARCHIVE),'bytes':ARCHIVE.stat().st_size,
            'sha256':hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
            'file_count':len(files),'exported_meshes':meshes,'physical_fit_tested':False}
    (ROOT/'docs/package-verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
