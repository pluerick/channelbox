"""Check taller posts against revision D, retaining holes, ports and mating lid."""
from pathlib import Path
import argparse
import json
import FreeCAD as App
import Part

ROOT=Path(__file__).resolve().parent.parent

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--previous',type=Path,default=ROOT.parent/'channelbox-zero2-enclosure-ir-revD')
    previous=parser.parse_args().previous
    before=json.loads((previous/'source/dimensions.json').read_text())
    after=json.loads((ROOT/'source/dimensions.json').read_text())
    changed={key for key in before if before[key]!=after[key]}
    assert changed=={'revision','pcb_standoff_height'},changed
    assert abs(after['pcb_standoff_height']-before['pcb_standoff_height']*1.1)<1e-9
    old_base=Part.read(str(previous/'exports/base.step'))
    new_base=Part.read(str(ROOT/'exports/base.step'))
    old_lid=Part.read(str(previous/'exports/lid.step'))
    new_lid=Part.read(str(ROOT/'exports/lid.step'))
    lid_difference=old_lid.cut(new_lid).Volume+new_lid.cut(old_lid).Volume
    centres=[(after['pcb_origin_x']+x,after['pcb_port_edge_y']-y)
             for x in (3.5,61.5) for y in (3.5,26.5)]
    allowed=None
    z=before['floor']+before['pcb_standoff_height']-.01
    for x,y in centres:
        region=Part.makeCylinder(3.21,.58,App.Vector(x,y,z))
        allowed=region if allowed is None else allowed.fuse(region)
        bore=Part.makeCylinder(after['pcb_mount_pilot']/2-.01,
                              after['floor']+after['pcb_standoff_height']-3.11+.1,App.Vector(x,y,3.11))
        assert new_base.common(bore).Volume<.001,'Mounting pilot is obstructed'
    delta=old_base.cut(new_base).fuse(new_base.cut(old_base))
    unexpected=delta.cut(allowed).Volume
    assert lid_difference<.001,f'Lid geometry changed: {lid_difference}'
    assert unexpected<.001,f'Change outside four post tops: {unexpected}'
    assert delta.Volume>1,'No geometry change was detected'
    result={'previous_revision':'D','new_revision':'E',
        'standoff_before_mm':before['pcb_standoff_height'],
        'standoff_after_mm':after['pcb_standoff_height'],
        'increase_mm':round(after['pcb_standoff_height']-before['pcb_standoff_height'],3),
        'mounting_hole_centres_mm':centres,'mounting_pilot_diameter_mm':after['pcb_mount_pilot'],
        'mounting_holes_unchanged':True,'port_cutouts_unchanged':True,
        'lid_geometry_difference_mm3':round(lid_difference,6),
        'base_change_outside_post_tops_mm3':round(unexpected,6),
        'post_top_change_mm3':round(delta.Volume,6),
        'previous_lid_reusable':True,'physical_print_fit_tested':False}
    (ROOT/'docs/revision_comparison.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
