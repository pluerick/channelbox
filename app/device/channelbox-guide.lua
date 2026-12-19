-- Native guide: draw directly over mpv's idle surface; no video encoder.
local utils=require 'mp.utils'
local overlay=mp.create_osd_overlay('ass-events')
overlay.res_x=1280;overlay.res_y=720;overlay.z=10
local source=nil;local data=nil;local loaded=0;local received=0
local cached_data=nil;local cached_start=nil;local cached_cells={};local static_ass=''
local wall_origin=os.time()*1000;local time_origin=mp.get_time()
local function safe(value)
  return tostring(value or ''):gsub('[{}\\\r\n]',' ')
end
local function rect(x,y,w,h,color,clip)
  return string.format('{\\r\\an7\\pos(%d,%d)\\bord0\\shad0\\1c&H%s&%s\\p1}m 0 0 l %d 0 %d %d 0 %d{\\p0}\n',x,y,color,clip or '',w,w,h,h)
end
local function text(x,y,size,value,color,clip)
  return string.format('{\\r\\an7\\pos(%d,%d)\\fs%d\\bord0\\shad0\\1c&H%s&%s}%s\n',math.floor(x),math.floor(y),size,color or 'FFFFFF',clip or '',safe(value))
end
local function draw_shape(x,y,color,path_str)
  return string.format('{\\r\\an7\\pos(%d,%d)\\bord0\\shad0\\1c&H%s&\\p1}%s{\\p0}\n',math.floor(x),math.floor(y),color,path_str)
end
local function ass_circle(cx,cy,r)
  local k=r*0.55228
  return string.format('m %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f b %.1f %.1f %.1f %.1f %.1f %.1f ',
    cx+r,cy, cx+r,cy+k, cx+k,cy+r, cx,cy+r,
    cx-k,cy+r, cx-r,cy+k, cx-r,cy,
    cx-r,cy-k, cx-k,cy-r, cx,cy-r,
    cx+k,cy-r, cx+r,cy-k, cx+r,cy)
end
local function ass_cloud(ox,oy,s,color)
  return draw_shape(ox,oy,color,
    ass_circle(10*s,14*s,7.5*s)..
    ass_circle(18*s,9.5*s,9*s)..
    ass_circle(26.5*s,13.5*s,7*s)..
    string.format('m %.1f %.1f l %.1f %.1f %.1f %.1f %.1f %.1f ',9*s,12*s,27*s,12*s,27*s,21.5*s,9*s,21.5*s))
end
local function ass_sun(x,y,cx,cy,r,ray,color)
  local parts={ass_circle(cx,cy,r)}
  for i=0,7 do
    local a=i*(math.pi/4)
    local ca,sa=math.cos(a),math.sin(a)
    local nx,ny=-sa*1.2,ca*1.2
    local x1,y1=cx+ca*(r+2.8),cy+sa*(r+2.8)
    local x2,y2=cx+ca*(r+2.8+ray),cy+sa*(r+2.8+ray)
    parts[#parts+1]=string.format('m %.1f %.1f l %.1f %.1f %.1f %.1f %.1f %.1f ',x1-nx,y1-ny,x2-nx,y2-ny,x2+nx,y2+ny,x1+nx,y1+ny)
  end
  return draw_shape(x,y,color,table.concat(parts))
end
local function infer_icon(day)
  local icon=tostring(day.icon or ''):lower()
  if icon~='' then return icon end
  local cond=tostring(day.condition or ''):lower()
  if cond=='' or cond=='?' then return 'unknown' end
  if cond:find('thunder',1,true) then return 'storm' end
  if cond:find('snow',1,true) then return 'snow' end
  if cond:find('drizzle',1,true) then return 'drizzle' end
  if cond:find('rain',1,true) or cond:find('shower',1,true) then return 'rain' end
  if cond:find('fog',1,true) then return 'fog' end
  if cond:find('overcast',1,true) then return 'cloudy' end
  if cond:find('partly',1,true) then return 'partly-cloudy' end
  if cond:find('mostly clear',1,true) then return 'mostly-sunny' end
  if cond:find('clear',1,true) then return 'sun' end
  return 'unknown'
end
local function weather_icon(x,y,icon)
  local sun='40D6FF';local cloud='FFF7F2';local shade='E6C4AE';local rain='FFD170';local snow='FFF5E0';local fog='EDDBCC';local bolt='47DBFF'
  if icon=='sun' then return ass_sun(x,y,23,21,8.5,5.2,sun) end
  if icon=='mostly-sunny' then return ass_sun(x,y,27,16,7.5,4.2,sun)..ass_cloud(x+5,y+17,0.78,cloud) end
  if icon=='partly-cloudy' then return ass_sun(x,y,29,15,7,4,sun)..ass_cloud(x+4,y+14,0.96,cloud) end
  if icon=='cloudy' then return ass_cloud(x+12,y+8,0.85,shade)..ass_cloud(x+3,y+14,0.95,cloud) end
  if icon=='fog' then
    return ass_cloud(x+6,y+5,0.9,shade)..draw_shape(x,y,fog,'m 6 28 l 40 28 40 31 6 31 m 9 34 l 37 34 37 37 9 37 m 7 40 l 39 40 39 43 7 43')
  end
  if icon=='drizzle' then
    return ass_cloud(x+6,y+4,0.92,shade)..draw_shape(x,y,rain,ass_circle(14,31,2.1)..ass_circle(23,31,2.1)..ass_circle(32,31,2.1)..ass_circle(12,38,2.0)..ass_circle(21,38,2.0)..ass_circle(30,38,2.0))
  end
  if icon=='rain' then
    return ass_cloud(x+6,y+4,0.94,shade)..draw_shape(x,y,rain,'m 13 27 l 16 27 12 39 9 39 m 22 27 l 25 27 21 39 18 39 m 31 27 l 34 27 30 39 27 39')
  end
  if icon=='snow' then
    return ass_cloud(x+6,y+4,0.92,shade)..draw_shape(x,y,snow,ass_circle(14,31,2.4)..ass_circle(23,36,2.4)..ass_circle(32,31,2.4)..ass_circle(23,29,2.4))
  end
  if icon=='storm' then
    return ass_cloud(x+6,y+3,0.94,shade)..draw_shape(x,y,bolt,'m 24 23 l 29.5 23 23.5 30.5 29 30.5 18 42 22.5 33 17 33')
  end
  return ''
end
local function rounded(t) return math.floor(t/1800000+.5)*1800000 end
local function program_cells(row,start)
  if row.kind=='guide' or row.kind=='empty' then return {{a=0,b=3,title=row.title or 'NO PROGRAM'}} end
  local programs=row.programs or {};local valid={};local exact={}
  if #programs==0 then programs={{title=row.title,startsAt=start,endsAt=start+5400000}} end
  for index,p in ipairs(programs) do
    local a=p.startsAt;local b=p.endsAt
    if type(a)=='number' and type(b)=='number' and a==a and b==b and b>a and math.abs(a)<math.huge and math.abs(b)<math.huge then
      valid[#valid+1]={index=index,title=p.title or 'Untitled video',a=a,b=b}
      if rounded(b)<=rounded(a) then exact[a]=true;exact[b]=true end
    end
  end
  local intervals={};local points={[start]=true,[start+5400000]=true}
  for _,p in ipairs(valid) do
    local a=math.max(start,exact[p.a] and p.a or rounded(p.a))
    local b=math.min(start+5400000,exact[p.b] and p.b or rounded(p.b))
    if b>a then intervals[#intervals+1]={index=p.index,title=p.title,a=a,b=b};points[a]=true;points[b]=true end
  end
  local edges={};for point in pairs(points) do edges[#edges+1]=point end;table.sort(edges)
  local cells={}
  for i=1,#edges-1 do
    local a=edges[i];local b=edges[i+1];local selected=nil
    for _,p in ipairs(intervals) do if p.a<=a and p.b>=b then selected=p;break end end
    local index=selected and selected.index or nil
    if #cells>0 and cells[#cells].index==index then cells[#cells].b=(b-start)/1800000
    else cells[#cells+1]={a=(a-start)/1800000,b=(b-start)/1800000,index=index,title=selected and selected.title or 'Schedule unavailable'} end
  end
  return cells
end
local function wrap_lines(value,limit,max_lines)
  local lines={};local line=''
  for word in safe(value):gmatch('%S+') do
    if #line==0 then line=word
    elseif #line+1+#word<=limit then line=line..' '..word
    else lines[#lines+1]=line;if #lines>=max_lines then return lines end;line=word end
  end
  if #line>0 and #lines<max_lines then lines[#lines+1]=line end
  return lines
end
local function draw()
  if not source then return end
  local tick=mp.get_time()
  if tick-loaded>=1 or not data then
    local file=io.open(source,'r')
    if file then local value=utils.parse_json(file:read('*a'));file:close()
      if value and (not data or value.now~=data.now) then data=value;received=tick end
    end
    loaded=tick
  end
  if not data then return end
  local now=wall_origin+(tick-time_origin)*1000
  if math.abs(os.time()*1000-now)>2000 then wall_origin=os.time()*1000;time_origin=tick;now=wall_origin end
  local online=data.online or {}
  local offline_usb=data.offlineUsb==true or online.offlineUsb==true
  if data~=cached_data then
    local header={rect(0,0,1280,180,'572513')}
    header[#header+1]=text(24,14,28,'CHANNELBOX','FFEFE9')
    header[#header+1]=text(24,54,20,'TV GUIDE / 042','81EBFF')
    header[#header+1]=text(24,88,22,data.clock or '?')
    if offline_usb then
      header[#header+1]=rect(256,10,1003,160,'6A3920')
      header[#header+1]=rect(256,10,1003,30,'32297A')
      header[#header+1]=rect(256,40,5,130,'81EBFF')
      header[#header+1]=text(268,16,15,'OFFLINE · USB PLAYBACK','81EBFF')
      header[#header+1]=text(286,62,26,'Network not available.','F2FDFF','\\clip(280,54,1240,94)')
      header[#header+1]=text(286,106,21,'Restart with no USB drive connected to configure network.','FFFFFF','\\clip(280,98,1240,136)')
    else
      header[#header+1]=rect(256,10,415,160,'6A3920')
      header[#header+1]=rect(256,10,415,30,'32297A')
      header[#header+1]=text(266,16,15,'WORLD NEWS','81EBFF')
      local weather=online.weather or {};local curr=online.currentWeather or {}
      for i=1,3 do
        local x=687+(i-1)*194;local day=weather[i] or {}
        header[#header+1]=rect(x,10,184,118,'6A3920')
        header[#header+1]=text(x+10,18,16,day.label or ({'TODAY','TOMORROW','NEXT DAY'})[i],'99ECFF')
        header[#header+1]=weather_icon(x+128,12,infer_icon(day))
        header[#header+1]=text(x+10,58,21,'H '..tostring(day.high or '?')..'  L '..tostring(day.low or '?')..' F')
        header[#header+1]=text(x+10,90,16,day.condition or '?','FFFFFF',string.format('\\clip(%d,86,%d,122)',x+6,x+178))
      end
      header[#header+1]=rect(687,134,572,36,'62331C')
      header[#header+1]=rect(687,134,4,36,'81EBFF')
      header[#header+1]=text(700,143,15,'NOW','99ECFF')
      local ctemp=curr.temp~=nil and tostring(curr.temp) or '?'
      header[#header+1]=text(750,140,20,ctemp..'°F · '..tostring(curr.condition or '?'),'FFFFFF','\\clip(746,136,1032,168)')
      header[#header+1]=text(1038,143,15,(online.location or '?')..' · '..(online.zipCode or 'ZIP ?'),'F4D9C8','\\clip(1034,136,1252,168)')
    end
    header[#header+1]=rect(0,180,1280,42,'944C3E')
    header[#header+1]=text(22,188,20,'CH','AAFFFF')
    for i=1,3 do header[#header+1]=text(128+(i-1)*384+14,188,20,(data.headers or {})[i] or '?','AAFFFF') end
    static_ass=table.concat(header)
    cached_data=data;cached_start=nil;cached_cells={}
  end
  local out={static_ass}
  if not offline_usb then
    local news=online.headlines or {};if #news==0 then news={'? HEADLINES UNAVAILABLE ?'} end
    local fidx=math.floor(now/12000)%#news+1
    local flines=wrap_lines(news[fidx],30,4)
    local block_h=math.max(24,(#flines-1)*28+24)
    local start_y=40+math.floor((130-block_h)/2)
    for li,line in ipairs(flines) do
      out[#out+1]=text(268,start_y+(li-1)*28,21,line,'F2FDFF','\\clip(262,42,666,166)')
    end
  end
  local rows=data.channels or {};if #rows==0 then rows={{channel=42,title='TV GUIDE'}} end
  local clock=data.scroll or {};local rowh=67
  local scroll=((clock.offsetRows or 0)*rowh+math.max(0,now-(clock.startedAt or now))/1000*(clock.pixelsPerSecond or 22))%(#rows*rowh)
  local first=math.floor(scroll/rowh);local shift=scroll%rowh;local start=math.floor(now/1800000)*1800000
  if start~=cached_start then cached_start=start;cached_cells={} end
  for j=0,8 do
    local idx=(first+j)%#rows
    local row=rows[idx+1];local y=math.floor(222+j*rowh-shift)
    local clip='\\clip(0,222,1280,720)'
    out[#out+1]=rect(0,y,1280,66,idx%2==0 and '782B19' or '6A2214',clip)
    out[#out+1]=text(22,y+18,28,string.format('%03d',row.channel),'A1F5FF',clip)
    local cells=cached_cells[idx]
    if not cells then cells=program_cells(row,start);cached_cells[idx]=cells end
    for _,cell in ipairs(cells) do
      local a=cell.a;local b=cell.b
      if b>a then
        local x=math.floor(128+a*384);local right=math.floor(128+b*384)
        out[#out+1]=rect(x,y,1,67,'F6E1DB',clip)
        local title=safe(cell.title);local maxchars=math.max(5,math.floor((right-x-24)/12))
        if #title>maxchars*2 then title=title:sub(1,maxchars*2-3)..'...' end
        local titleclip=string.format('\\clip(%d,%d,%d,%d)',x+8,math.max(222,y),right-6,math.min(720,y+65))
        out[#out+1]=text(x+12,y+10,22,title:sub(1,maxchars),'FFFFFF',titleclip)
        if #title>maxchars then out[#out+1]=text(x+12,y+35,22,title:sub(maxchars+1),'FFFFFF',titleclip) end
      end
    end
    out[#out+1]=rect(0,y+66,1280,1,'F6E1DB',clip)
  end
  overlay.data=table.concat(out);overlay:update()
end
mp.register_script_message('channelbox-guide',function(filename)
  source=filename~='' and filename or nil;data=nil;loaded=0;cached_data=nil;cached_start=nil;cached_cells={};static_ass=''
  if not source then overlay:remove() else draw() end
end)
mp.add_periodic_timer(1/12,draw)
mp.register_event('video-reconfig',draw)
return {program_cells=program_cells}
