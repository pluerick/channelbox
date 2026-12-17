"""Opaque, depth-buffered render of CAD triangulations. Requires numpy/Pillow."""
from pathlib import Path
import json
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
PARTS = json.loads((ROOT/'docs/render_meshes.json').read_text(encoding='utf-8'))
BG = (243, 241, 232)
INK = (37, 54, 50)
MUTED = (106, 119, 106)


def font(size, bold=False):
    names = [('C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf'),
             '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
    for name in names:
        if Path(name).exists():
            return ImageFont.truetype(name, size)
    return ImageFont.load_default()


def rgb(value):
    return np.array([int(value[i:i+2], 16) for i in (1,3,5)], dtype=float)


def render(width, height, names, azim, elev, explode=False):
    a, e = math.radians(azim), math.radians(elev)
    view = np.array([math.cos(e)*math.cos(a), math.cos(e)*math.sin(a), math.sin(e)])
    right = np.array([-math.sin(a), math.cos(a), 0.0])
    up = np.cross(view, right)
    basis = np.stack([right, up, view], axis=1)
    parts = []
    for part in PARTS:
        if not names(part['name']):
            continue
        vertices = np.asarray(part['vertices'],dtype=float)
        if explode and part['name'] == 'Lid':
            vertices = vertices + np.array([0,0,26])
        faces = np.asarray(part['faces'],dtype=int)
        projected = vertices @ basis
        parts.append((part,vertices,faces,projected))
    all_points = np.concatenate([part[3] for part in parts])
    lo, hi = all_points[:,:2].min(axis=0), all_points[:,:2].max(axis=0)
    scale = min((width-30)/(hi[0]-lo[0]), (height-30)/(hi[1]-lo[1]))
    left = (width-(hi[0]-lo[0])*scale)/2
    top = (height-(hi[1]-lo[1])*scale)/2
    pixels = np.full((height,width,3),BG,dtype=np.uint8)
    depth = np.full((height,width),-np.inf,dtype=float)
    light = np.array([-0.3,-0.6,0.85]); light /= np.linalg.norm(light)
    for part, vertices, faces, projected in parts:
        screen = np.column_stack([(projected[:,0]-lo[0])*scale+left,
                                  (hi[1]-projected[:,1])*scale+top, projected[:,2]])
        world_triangles = vertices[faces]
        normals = np.cross(world_triangles[:,1]-world_triangles[:,0], world_triangles[:,2]-world_triangles[:,0])
        normals /= np.maximum(np.linalg.norm(normals,axis=1)[:,None],1e-12)
        illumination = .71 + .29*np.abs(normals@light)
        colors = np.clip(rgb(part['color'])[None,:]*illumination[:,None],0,255).astype(np.uint8)
        for number, triangle in enumerate(screen[faces]):
            x0,y0,z0 = triangle[0]; x1,y1,z1 = triangle[1]; x2,y2,z2 = triangle[2]
            determinant = (y1-y2)*(x0-x2)+(x2-x1)*(y0-y2)
            if abs(determinant)<1e-10:
                continue
            xmin=max(0,int(math.floor(min(x0,x1,x2))))
            xmax=min(width-1,int(math.ceil(max(x0,x1,x2))))
            ymin=max(0,int(math.floor(min(y0,y1,y2))))
            ymax=min(height-1,int(math.ceil(max(y0,y1,y2))))
            if xmax<xmin or ymax<ymin:
                continue
            yy,xx=np.mgrid[ymin:ymax+1,xmin:xmax+1]
            xx=xx+.5; yy=yy+.5
            b0=((y1-y2)*(xx-x2)+(x2-x1)*(yy-y2))/determinant
            b1=((y2-y0)*(xx-x2)+(x0-x2)*(yy-y2))/determinant
            b2=1-b0-b1
            z=b0*z0+b1*z1+b2*z2
            current=depth[ymin:ymax+1,xmin:xmax+1]
            mask=(b0>=-1e-8)&(b1>=-1e-8)&(b2>=-1e-8)&(z>current+1e-7)
            current[mask]=z[mask]
            pixels[ymin:ymax+1,xmin:xmax+1][mask]=colors[number]
    return Image.fromarray(pixels)


def main():
    image=Image.new('RGB',(2200,1400),BG)
    draw=ImageDraw.Draw(image)
    draw.text((95,45),'CHANNELBOX',fill=INK,font=font(62,True))
    draw.text((98,122),'Raspberry Pi Zero 2 W / Twidec PBS-110 / Model 1 / revision F / vertical controls / TSOP4838',fill=MUTED,font=font(23))
    draw.text((1660,68),'88 x 68 x 38 mm',fill=INK,font=font(31))
    draw.text((1660,113),'Printed shell dimensions',fill=MUTED,font=font(21))
    hero=render(1390,780,lambda n:n in ('Base','Lid') or 'cap_reference' in n or 'IR_' in n,-61,25)
    image.paste(hero,(20,220))
    rear=render(660,440,lambda n:n in ('Base','Lid'),124,25)
    image.paste(rear,(1490,220))
    inside=render(660,480,lambda n:True,-61,43,explode=True)
    image.paste(inside,(1490,745))
    draw.text((120,1020),'POWER LEFT / CHANNELS STACKED',fill=INK,font=font(24,True))
    draw.text((120,1063),'Power symbol only / CH+ above CH-',fill=INK,font=font(31))
    draw.text((120,1114),'Unlabelled sensor window / 7.2 mm switch holes',fill=MUTED,font=font(23))
    draw.text((1535,660),'NATIVE PORTS',fill=INK,font=font(23,True))
    draw.text((1535,700),'Mini-HDMI + micro-USB power',fill=INK,font=font(23))
    draw.text((1535,1230),'SERVICEABLE INSIDE',fill=INK,font=font(23,True))
    draw.text((1535,1270),'IR cradle + board posts + wire tie-downs',fill=INK,font=font(22))
    draw.text((95,1280),'ENDER 3 / STL + 3MF + editable CAD',fill=INK,font=font(25,True))
    draw.text((95,1330),'CAD-derived preview. Hardware simplified. Physical fit and thermal testing remain.',fill=MUTED,font=font(21))
    image.save(ROOT/'docs/enclosure_preview.png')
    print('Rendered CAD preview.',flush=True)


if __name__=='__main__':
    main()
