-- Run with mpv --vo=null --ao=null --idle=yes --script=test/overlay_harness.lua
local real_mp = mp
local clock = 0
local state = {generation = 1, power = true, loading = true, ass = '029 Show'}
local tick = nil
local events = {}
local updates = 0
local removes = 0
local muted = false
local layer = {update = function(self) updates = updates + 1 end,
               remove = function(self) removes = removes + 1 end}
local original_open = io.open
local original_options = package.loaded['mp.options']
local original_utils = package.loaded['mp.utils']
local script_dir = 'test'
local function run()
    mp = {
        create_osd_overlay = function() return layer end,
        get_time = function() return clock end,
        get_property_native = function() return muted end,
        set_property_native = function(name, value) muted = value end,
        observe_property = function() end,
        register_event = function(name, fn) events[name] = fn end,
        add_periodic_timer = function(interval, fn) tick = fn end,
    }
    package.loaded['mp.options'] = {read_options = function() end}
    package.loaded['mp.utils'] = {parse_json = function() return state end}
    io.open = function() return {read = function() return '' end, close = function() end} end
    dofile(script_dir .. '/../pi/channelbox-overlay.lua')
    tick()
    assert(layer.data:find('029 Show', 1, true) and muted)
    clock = 10
    tick()
    assert(removes == 0, 'Overlay must remain during a long video load')
    state.loading = false
    tick()
    assert(not muted and layer.data == '029 Show')
    clock = 14.9
    tick()
    assert(removes == 1, 'Show the title for five full seconds after video starts')
    local previous = updates
    events['video-reconfig']()
    assert(updates > previous, 'Reapply the overlay when the video surface changes')
    clock = 15.1
    tick()
    assert(removes == 2)
    state = {generation = 2, power = true, loading = true, ass = '030 Next Show'}
    tick()
    assert(layer.data:find('030 Next Show', 1, true), 'A new key press must draw before video is loaded')
    clock = 16.0
    previous = updates
    tick()
    assert(updates > previous, 'Overlay must refresh periodically while active')
    state = {generation = 2, power = true, loading = false, ass = '030 Next Show'}
    tick()
    clock = 20.9
    tick()
    assert(removes == 3, 'Overlay must stay loaded for five full seconds after last channel move')
    clock = 21.1
    tick()
    assert(removes == 4)
    state = {generation = 3, power = true, loading = true, splash = 'boot', channel = 7, title = 'Cheers', ass = '007 Cheers'}
    tick()
    assert(layer.data:find('CHANNELBOX', 1, true) and layer.data:find('TUNING CH 007', 1, true), 'Power-on loading must render splash screen')
    clock = 21.5
    previous = updates
    tick()
    assert(updates > previous, 'Splash screen must animate while loading')
    state = {generation = 3, power = true, loading = false, splash = '', channel = 7, title = 'Cheers', ass = '007 Cheers'}
    tick()
    assert(layer.data == '007 Cheers', 'Playback start must transition splash directly to channel banner')
    state = {generation = 4, power = false, loading = false, splash = '',
             wifi = {mode = 'ap', apSsid = 'ChannelBox-6A55', apIp = '10.42.0.1', localUrl = 'http://channelbox-6a55.local:8778'},
             ass = '007 Cheers'}
    tick()
    assert(layer.data:find('ChannelBox-6A55', 1, true) and layer.data:find('10.42.0.1', 1, true), 'AP setup mode must display even in standby')
    state = {generation = 5, power = false, loading = false, splash = '',
             wifi = {mode = 'connected', ssid = 'HomeWifi', localUrl = 'http://channelbox-6a55.local:8778', ipUrl = 'http://192.168.0.99:8778'},
             ass = '007 Cheers'}
    tick()
    assert(layer.data:find('HomeWifi', 1, true) and layer.data:find('http://192.168.0.99:8778', 1, true), 'Connected Wi-Fi banner must display SSID and URLs')
    assert(not layer.data:find('Pairing code', 1, true), 'Connected Wi-Fi banner must not show a pairing code')
    state = {generation = 6, power = false, loading = false, splash = '',
             wifi = {mode = 'media', localUrl = 'http://channelbox-6a55.local:8778', ipUrl = 'http://192.168.0.99:8778'},
             ass = '007 Cheers'}
    tick()
    assert(layer.data:find('READY', 1, true) and layer.data:find('http://channelbox-6a55.local:8778', 1, true))
    assert(not layer.data:find('PAIRING CODE', 1, true))
    state = {generation = 7, power = false, loading = true, splash = 'shutdown',
             wifi = {mode = 'ap', apSsid = 'ChannelBox-6A55'},
             channel = 7, title = 'Cheers', ass = '007 Cheers'}
    tick()
    assert(layer.data:find('SHUTTING DOWN SAFELY', 1, true), 'Shutdown splash must render even in standby and over wifi screens')
    state = {generation = 8, power = true, loading = true, splash = 'reboot',
             channel = 7, title = 'Cheers', ass = '007 Cheers'}
    tick()
    assert(layer.data:find('REBOOTING CHANNELBOX', 1, true), 'Reboot splash must render')
end
local ok, err = pcall(run)
io.open = original_open
package.loaded['mp.options'] = original_options
package.loaded['mp.utils'] = original_utils
mp = real_mp
if ok then
    print('OVERLAY REGRESSION CHECKS PASSED')
    real_mp.commandv('quit', '0')
else
    real_mp.msg.error(err)
    real_mp.commandv('quit', '1')
end
