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
  if data~=cached_data then
    local header={rect(0,0,1280,180,'572513')}
    header[#header+1]=text(24,10,28,'CHANNELBOX','FFEFE9')
    header[#header+1]=text(24,49,20,'TV GUIDE / 042','81EBFF')
    header[#header+1]=text(24,81,20,data.clock or '?')
    local weather=online.weather or {}
    for i=1,3 do
      local x=687+(i-1)*194;local day=weather[i] or {}
      header[#header+1]=rect(x,10,184,118,'6A3920')
      header[#header+1]=text(x+10,18,16,day.label or ({'TODAY','TOMORROW','NEXT DAY'})[i],'99ECFF')
      header[#header+1]=text(x+10,48,22,'H '..tostring(day.high or '?')..'  L '..tostring(day.low or '?')..' F')
      header[#header+1]=text(x+10,87,17,day.condition or '?')
    end
    header[#header+1]=text(693,136,16,(online.location or '?')..' / '..(online.zipCode or 'ZIP ?'),'F4D9C8')
    header[#header+1]=rect(0,180,1280,42,'944C3E')
    header[#header+1]=text(22,188,20,'CH','AAFFFF')
    for i=1,3 do header[#header+1]=text(128+(i-1)*384+14,188,20,(data.headers or {})[i] or '?','AAFFFF') end
    static_ass=table.concat(header)
    cached_data=data;cached_start=nil;cached_cells={}
  end
  local out={static_ass}
  local news=online.headlines or {};if #news==0 then news={'? HEADLINES UNAVAILABLE ?'} end
  local headline=news[(math.floor(now/90000)*2654435761)%#news+1]
  local offset=((now%90000)/1000*45)%(#headline*12+500)
  out[#out+1]=text(665-offset,40,20,headline,'9CEDFF','\\clip(324,20,668,115)')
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
