local options=require 'mp.options'
local cfg={source='',data=''};options.read_options(cfg,'guide-test')
local handlers={};local draw=nil;local tick=0;local wall=1800000000
local overlay={remove=function(self)self.removed=true end,update=function(self)self.updates=(self.updates or 0)+1 end}
mp.create_osd_overlay=function()return overlay end
mp.get_time=function()return tick end
os.time=function()return wall+math.floor(tick) end
mp.register_script_message=function(name,fn)handlers[name]=fn end
mp.add_periodic_timer=function(_,fn)draw=fn;return {} end
mp.register_event=function()end
local function verify()
  local guide=dofile(cfg.source)
  local cells=guide.program_cells({kind='video',programs={{title='Movie',startsAt=0,endsAt=44*60000},{title='Next',startsAt=44*60000,endsAt=120*60000}}},0)
  assert(#cells==2 and cells[1].a==0 and cells[1].b==1 and cells[2].a==1 and cells[2].b==3,'rounded merged half hours are wrong')
  local programs={};for i=0,8 do programs[#programs+1]={title='Episode '..i,startsAt=i*600000,endsAt=(i+1)*600000} end
  cells=guide.program_cells({kind='video',programs=programs},0)
  assert(#cells==9,'rounding hid a short episode')
  local total=0;for _,cell in ipairs(cells) do assert(cell.b>cell.a);total=total+cell.b-cell.a end
  assert(math.abs(total-3)<0.00001,'short cells do not cover the full grid')
  handlers['channelbox-guide'](cfg.data)
  assert(overlay.data:find('TV GUIDE / 042',1,true),'guide header missing')
  assert(overlay.data:find('TODAY',1,true),'weather missing')
  assert(overlay.data:find('40D6FF',1,true),'weather vector icon missing')
  assert(overlay.data:find('NOW',1,true) and overlay.data:find('68°F',1,true),'current temperature missing')
  assert(overlay.data:find('WORLD NEWS',1,true),'expanded news panel missing')
  assert(not overlay.data:find('BBC HEADLINES',1,true),'BBC HEADLINES title should be removed')
  assert(overlay.data:find('029',1,true),'random starting row missing')
  assert(overlay.data:find('3:00 PM',1,true),'half-hour header missing')
  local first=overlay.data
  local function row_color(ass,ch) return ass:match('\\1c&H([0-9A-F]+)&[^\n]*\n[^\n]*'..ch..'\n') end
  local ch30_color=row_color(first,'030')
  assert(ch30_color~=nil,'row 030 background color missing')
  tick=4;draw();assert(row_color(overlay.data,'030')==ch30_color,'row color flickered while scrolling')
  tick=12;draw();local progressed=overlay.data
  assert(first~=progressed,'guide did not advance')
  tick=42;draw();local expected_return=overlay.data
  handlers['channelbox-guide']('');assert(overlay.removed,'guide did not close')
  tick=42;handlers['channelbox-guide'](cfg.data)
  assert(overlay.data~=first,'guide restarted at its first row on return')
  assert(overlay.data==expected_return,'guide did not return to its virtual clock position')
end
local ok,err=pcall(verify)
if ok then mp.msg.info('NATIVE_GUIDE_OK');mp.commandv('quit',0)
else mp.msg.error(tostring(err));mp.commandv('quit',1) end
