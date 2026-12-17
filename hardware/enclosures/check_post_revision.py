"""Compare new STEP geometry with the previous model, including inverted ports.

FreeCAD Python check_post_revision.py --model MODEL_FOLDER --previous OLD_FOLDER
Only post tops may differ. Mount holes, ports and every other part stay fixed.
"""
from pathlib import Path
import argparse,json
import FreeCAD as App
import Part

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--model',type=Path,required=True);parser.add_argument('--previous',type=Path,required=True)
    args=parser.parse_args();new=args.model;old=args.previous
    p=json.loads((new/'source/dimensions.json').read_text());before=json.loads((old/'source/dimensions.json').read_text())
    changed={k for k in before if before[k]!=p[k]}
    assert changed=={'revision','pcb_standoff_height'},changed
    increase=p['pcb_standoff_height']-before['pcb_standoff_height'];assert abs(increase-3)<1e-8
    centres=[(p['pcb_origin_x']+x,p['pcb_port_edge_y']-y) for x in (3.5,61.5) for y in (3.5,26.5)]
    z0=p['floor']+before['pcb_standoff_height']
    allowed=Part.makeCompound([Part.makeCylinder(3.21,increase+.02,App.Vector(x,y,z0-.01)) for x,y in centres])
    parts={}
    for file in sorted((new/'exports').glob('*.step')):
        previous=old/'exports'/file.name
        assert previous.exists(),previous
        a=Part.read(str(previous));b=Part.read(str(file))
        delta=a.cut(b).fuse(b.cut(a));volume=delta.Volume
        if file.stem in ('base','base_heatset_optional','channelbox_assembly','channelbox_retro_assembly'):
            outside=delta.cut(allowed).Volume
            assert outside<.001,(file.name,'change outside post tops',outside)
            assert volume>1,(file.name,'missing post change')
        else:
            outside=volume;assert volume<.001,(file.name,'non-base part changed',volume)
        parts[file.name]={'difference_mm3':round(volume,6),'unexpected_difference_mm3':round(outside,6)}
    # Conservative bare-board connector envelopes, upside down as in the photo.
    base=Part.read(str(new/'exports/base.step'));lid=Part.read(str(new/'exports/lid.step'))
    board_z=p['floor']+p['pcb_standoff_height'];x=p['pcb_origin_x'];y=p['pcb_port_edge_y']
    inverted={}
    for name,bx,w,d,h in [('mini_hdmi',12.4,11.2,7,3.2),('usb_data',41.4,7.8,5.8,2.8),('usb_power',54,7.8,5.8,2.8)]:
        envelope=Part.makeBox(w,d,h,App.Vector(x+bx-w/2,y-d+.7,board_z-h))
        overlap=envelope.common(base).Volume+envelope.common(lid).Volume
        assert overlap<.001,(name,'inverted connector blocked',overlap)
        inverted[name]={'overlap_mm3':round(overlap,6),'body_lower_edge_z_mm':round(board_z-h,3)}
    for xh,yh in centres:
        bore=Part.makeCylinder(1.09,p['pcb_standoff_height'],App.Vector(xh,yh,p['floor']+.71))
        assert base.common(bore).Volume<.001,'Mounting pilot is obstructed'
    report={'post_height_before_mm':before['pcb_standoff_height'],'post_height_after_mm':p['pcb_standoff_height'],
            'increase_mm':round(increase,3),'pcb_lower_face_z_mm':round(board_z,3),
            'mount_hole_centres_xy_mm':centres,'mount_hole_diameter_mm':2.2,
            'only_four_post_tops_changed':True,'port_openings_unchanged':True,'lid_geometry_unchanged':True,
            'step_parts':parts,'inverted_bare_board_connector_checks':inverted,
            'limitations':'Simplified connector bodies checked; cable mouldings and physical screw/print fit still need testing.'}
    (new/'docs/post_revision_check.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'model':new.name,'post_height_mm':p['pcb_standoff_height'],'step_parts_checked':len(parts),'only_post_tops_changed':True,'inverted_connectors_clear':True}))

if __name__=='__main__':main()
