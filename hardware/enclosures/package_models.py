"""Build independent, self-contained downloads for each available case model."""
from pathlib import Path
import hashlib,json,zipfile
import FreeCAD,Mesh
ROOT=Path(__file__).resolve().parent
MODELS={'model-1-compact':7,'model-2-cable-box':13}
EXTENSIONS={'.py','.json','.svg','.png','.md','.stl','.step','.fcstd','.3mf'}

def package(name,expected):
    folder=ROOT/name
    meshes=list((folder/'exports').glob('*.stl'));assert len(meshes)==expected
    for path in meshes:
        mesh=Mesh.Mesh(str(path))
        assert mesh.isSolid() and mesh.countComponents()==1 and not mesh.hasNonManifolds() and not mesh.hasNonUniformOrientedFacets(),path
    report=json.loads((folder/'docs/post_revision_check.json').read_text())
    assert report['only_four_post_tops_changed'] and report['lid_geometry_unchanged'] and report['post_height_after_mm']==9.16
    entries={}
    for path in sorted(folder.rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix.lower() not in EXTENSIONS:continue
        if path.name in ('MANIFEST.sha256','package-verification.json'):continue
        entries[name+'/'+path.relative_to(folder).as_posix()]=path
    for filename in ('check_post_revision.py','package_models.py'):entries[filename]=ROOT/filename
    manifest={path:hashlib.sha256(src.read_bytes()).hexdigest() for path,src in entries.items()}
    output=folder/('channelbox-'+name+'.zip')
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for relative,path in entries.items():z.write(path,relative)
        z.writestr('MANIFEST.sha256',''.join(f'{sha}  {path}\n' for path,sha in manifest.items()))
    with zipfile.ZipFile(output) as z:
        assert z.testzip() is None
        for relative,sha in manifest.items():assert hashlib.sha256(z.read(relative)).hexdigest()==sha
    result={'model':name,'post_height_mm':9.16,'archive':output.name,'bytes':output.stat().st_size,
            'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'stl_count':len(meshes),'entries':len(entries)+1,
            'all_archive_hashes_verified':True,'physical_print_tested':False}
    (folder/'docs/package-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    return result

def main():
    available=[(name,count) for name,count in MODELS.items() if (ROOT/name).is_dir()]
    assert available,'No model directories found'
    for name,count in available:print(json.dumps(package(name,count)),flush=True)

if __name__=='__main__':main()
