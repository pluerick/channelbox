-- A persistent on-screen layer. The agent publishes dial changes through a
-- local file so this layer never waits for stream or player IPC commands.
local utils = require 'mp.utils'
local options = require 'mp.options'
local settings = {state = '/run/channelbox-client/display.json'}
options.read_options(settings, 'channelbox-overlay')

local overlay = mp.create_osd_overlay('ass-events')
overlay.res_x = 1280
overlay.res_y = 720
overlay.z = 100
local state = nil
local generation = nil
local loading = false
local splash = ''
local deadline = 0
local visible = false
local was_backdrop = false
local previous_data = nil
local repaint = true
local saved_mute = nil
local last_push = 0
local blackout = '{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H000000&\\p1}' ..
    'm 0 0 l 1280 0 1280 720 0 720{\\p0}\n'

local function escape_ass(text)
    local cleaned = tostring(text or ''):gsub('\\', '/'):gsub('{', '('):gsub('}', ')'):gsub('[\r\n]+', ' ')
    if #cleaned > 44 then
        return cleaned:sub(1, 41) .. '...'
    end
    return cleaned
end

local function format_pairing_code(code)
    local clean = tostring(code or ''):gsub('[%s%-]+', ''):upper()
    if #clean <= 4 then
        return clean
    end
    local groups = {}
    for i = 1, #clean, 4 do
        table.insert(groups, clean:sub(i, i + 3))
    end
    return table.concat(groups, '  ')
end

local function render_splash(value, now)
    local mode = value.splash or 'boot'
    local ch = tonumber(value.channel) or 1
    local title = escape_ass(value.title or 'Loading...')
    local dots = string.rep('.', math.floor(now * 2.5) % 4)
    local sweep = 0.5 - 0.5 * math.cos(now * 3.0)
    local bar_x1 = math.floor(390 + sweep * (500 - 140) + 0.5)
    local bar_x2 = bar_x1 + 140
    local pill_color = (math.floor(now * 2) % 2 == 0) and '&H6BDBC6&' or '&H5AAAE7&'
    local status_text = (mode == 'fresh') and 'FRESH LINEUP · REBUILDING' or 'POWER ON · WARMING UP'
    local headline = (mode == 'fresh')
        and ('REBUILDING FRESH LINEUP' .. dots)
        or string.format('TUNING CH %03d · %s%s', ch, title, dots)
    local subline = (mode == 'fresh')
        and 'Assigning 200 channels with live clocks'
        or 'Resuming your station live clock'
    local hint = escape_ass(value.networkHint or '')
    local footer = (hint ~= '') and ('REMOTE: ' .. hint .. ' · CH 042 TV GUIDE') or 'LIVE CLOCKS ACTIVE · CHANNEL 042 TV GUIDE'
    return table.concat({
        '{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H161811&\\p1}m 0 0 l 1280 0 1280 720 0 720{\\p0}',
        '{\\an7\\pos(0,0)\\bord2\\shad0\\1a&HFF&\\3c&H3B463D&\\p1}m 48 36 l 1232 36 1232 684 48 684{\\p0}',
        '{\\an7\\pos(82,66)\\bord0\\shad0\\fs20\\b1\\1c' .. pill_color .. '}● ' .. status_text,
        string.format('{\\an9\\pos(1198,58)\\bord0\\shad0\\fs34\\b1\\1c&HACE5D7&}CH %03d', ch),
        '{\\an5\\pos(640,262)\\bord0\\shad0\\fs74\\b1\\1c&HEEF4F4&}cb{\\1c&H5AAAE7&}•{\\1c&HEEF4F4&} CHANNELBOX',
        '{\\an5\\pos(640,322)\\bord0\\shad0\\fs22\\fsp4\\1c&HA2B09F&}YOUR OWN LITTLE TV STATION',
        '{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H303D37&\\p1}m 390 442 l 890 442 890 452 390 452{\\p0}',
        string.format('{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H5AAAE7&\\p1}m %d 442 l %d 442 %d 452 %d 452{\\p0}', bar_x1, bar_x2, bar_x2, bar_x1),
        '{\\an5\\pos(640,498)\\bord0\\shad0\\fs28\\b1\\1c&HEEF4F4&}' .. headline,
        '{\\an5\\pos(640,540)\\bord0\\shad0\\fs20\\1c&HA2B09F&}' .. subline,
        '{\\an5\\pos(640,642)\\bord0\\shad0\\fs16\\fsp2\\1c&H78857A&}' .. footer,
    }, '\n')
end

local function render_wifi_screen(wifi, now)
    local mode = wifi.mode or ''
    local dots = string.rep('.', math.floor(now * 2.5) % 4)
    local sweep = 0.5 - 0.5 * math.cos(now * 3.0)
    local bar_x1 = math.floor(390 + sweep * (500 - 140) + 0.5)
    local bar_x2 = bar_x1 + 140
    local pill_color = (math.floor(now * 2) % 2 == 0) and '&H6BDBC6&' or '&H5AAAE7&'
    local lines = {
        '{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H161811&\\p1}m 0 0 l 1280 0 1280 720 0 720{\\p0}',
        '{\\an7\\pos(0,0)\\bord2\\shad0\\1a&HFF&\\3c&H3B463D&\\p1}m 48 36 l 1232 36 1232 684 48 684{\\p0}',
        '{\\an5\\pos(640,148)\\bord0\\shad0\\fs54\\b1\\1c&HEEF4F4&}cb{\\1c&H5AAAE7&}•{\\1c&HEEF4F4&} CHANNELBOX',
    }
    if mode == 'ap' then
        local ap_ssid = escape_ass(wifi.apSsid or 'ChannelBox-Setup')
        local ap_ip = escape_ass(wifi.apIp or '10.42.0.1')
        local local_url = escape_ass(wifi.localUrl or 'http://channelbox.local:8778')
        table.insert(lines, '{\\an7\\pos(82,66)\\bord0\\shad0\\fs20\\b1\\1c' .. pill_color .. '}● WI-FI SETUP MODE')
        table.insert(lines, '{\\an5\\pos(640,214)\\bord0\\shad0\\fs26\\b1\\1c&H5AAAE7&}NO WI-FI CONNECTION DETECTED')
        table.insert(lines, '{\\an5\\pos(640,304)\\bord0\\shad0\\fs28\\b1\\1c&HEEF4F4&}1. Connect your phone to Wi-Fi:  {\\1c&H6BDBC6&}' .. ap_ssid)
        table.insert(lines, '{\\an5\\pos(640,362)\\bord0\\shad0\\fs26\\1c&HEEF4F4&}2. Open the setup popup  {\\1c&HA2B09F&}(or http://' .. ap_ip .. ')')
        table.insert(lines, '{\\an5\\pos(640,420)\\bord0\\shad0\\fs26\\1c&HEEF4F4&}3. Choose your home Wi-Fi & enter password')
        if wifi.error and wifi.error ~= '' then
            table.insert(lines, '{\\an5\\pos(640,510)\\bord0\\shad0\\fs22\\b1\\1c&H6468E0&}' .. escape_ass(wifi.error))
        end
        table.insert(lines, '{\\an5\\pos(640,636)\\bord0\\shad0\\fs18\\1c&HA2B09F&}Plug in a USB drive anytime to play · Hotspot pauses after 5 min')
    elseif mode == 'connecting' then
        local target = escape_ass(wifi.targetSsid or 'Wi-Fi')
        table.insert(lines, '{\\an7\\pos(82,66)\\bord0\\shad0\\fs20\\b1\\1c' .. pill_color .. '}● JOINING WI-FI')
        table.insert(lines, '{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H303D37&\\p1}m 390 382 l 890 382 890 392 390 392{\\p0}')
        table.insert(lines, string.format('{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H5AAAE7&\\p1}m %d 382 l %d 382 %d 392 %d 392{\\p0}', bar_x1, bar_x2, bar_x2, bar_x1))
        table.insert(lines, '{\\an5\\pos(640,452)\\bord0\\shad0\\fs30\\b1\\1c&HEEF4F4&}CONNECTING TO ' .. target .. dots)
        table.insert(lines, '{\\an5\\pos(640,636)\\bord0\\shad0\\fs18\\1c&HA2B09F&}Switch your phone back to ' .. target .. ' while ChannelBox connects')
    elseif mode == 'connected' then
        local ssid = escape_ass(wifi.ssid or 'Wi-Fi')
        local local_url = escape_ass(wifi.localUrl or '')
        local ip_url = escape_ass(wifi.ipUrl or '')
        local pairing = escape_ass(wifi.pairingCode or '')
        table.insert(lines, '{\\an7\\pos(82,66)\\bord0\\shad0\\fs20\\b1\\1c&H6BDBC6&}● WI-FI CONNECTED')
        table.insert(lines, '{\\an5\\pos(640,218)\\bord0\\shad0\\fs28\\b1\\1c&H6BDBC6&}CONNECTED TO ' .. ssid)
        if local_url ~= '' then
            table.insert(lines, '{\\an5\\pos(640,314)\\bord0\\shad0\\fs34\\b1\\1c&HEEF4F4&}' .. local_url)
        end
        if ip_url ~= '' then
            table.insert(lines, '{\\an5\\pos(640,376)\\bord0\\shad0\\fs30\\1c&H5AAAE7&}Direct IP: ' .. ip_url)
        end
        if pairing ~= '' then
            table.insert(lines, '{\\an5\\pos(640,456)\\bord0\\shad0\\fs32\\b1\\1c&HACE5D7&}Pairing code: ' .. escape_ass(format_pairing_code(wifi.pairingCode)))
        end
        table.insert(lines, '{\\an5\\pos(640,636)\\bord0\\shad0\\fs18\\1c&HA2B09F&}Open either address on your phone · Press any button to dismiss')
    elseif mode == 'pair' then
        local local_url = escape_ass(wifi.localUrl or '')
        local ip_url = escape_ass(wifi.ipUrl or '')
        local pairing = escape_ass(format_pairing_code(wifi.pairingCode))
        table.insert(lines, '{\\an7\\pos(82,66)\\bord0\\shad0\\fs20\\b1\\1c' .. pill_color .. '}● READY TO PAIR · ADD MEDIA')
        table.insert(lines, '{\\an5\\pos(640,214)\\bord0\\shad0\\fs26\\b1\\1c&H5AAAE7&}OPEN CHANNELBOX ON YOUR PHONE')
        if local_url ~= '' then
            table.insert(lines, '{\\an5\\pos(640,282)\\bord0\\shad0\\fs32\\b1\\1c&HEEF4F4&}' .. local_url)
        end
        if ip_url ~= '' then
            table.insert(lines, '{\\an5\\pos(640,334)\\bord0\\shad0\\fs24\\1c&HA2B09F&}Direct IP: ' .. ip_url)
        end
        table.insert(lines, '{\\an5\\pos(640,404)\\bord0\\shad0\\fs20\\1c&HA2B09F&}PAIRING CODE')
        if pairing ~= '' then
            table.insert(lines, '{\\an5\\pos(640,454)\\bord0\\shad0\\fs42\\fsp4\\b1\\1c&HACE5D7&}' .. pairing)
        end
        table.insert(lines, '{\\an5\\pos(640,534)\\bord0\\shad0\\fs22\\1c&HEEF4F4&}Plug in a USB drive or choose a folder in Library')
        table.insert(lines, '{\\an5\\pos(640,636)\\bord0\\shad0\\fs18\\1c&HA2B09F&}Channel 042 TV Guide works now · Clears automatically once videos are added')
    elseif mode == 'timeout' then
        table.insert(lines, '{\\an7\\pos(82,66)\\bord0\\shad0\\fs20\\b1\\1c&H5AAAE7&}● WI-FI SETUP PAUSED')
        table.insert(lines, '{\\an5\\pos(640,226)\\bord0\\shad0\\fs30\\b1\\1c&H5AAAE7&}HOTSPOT TIMED OUT')
        table.insert(lines, '{\\an5\\pos(640,324)\\bord0\\shad0\\fs28\\b1\\1c&HEEF4F4&}Restart to connect Wi-Fi,')
        table.insert(lines, '{\\an5\\pos(640,374)\\bord0\\shad0\\fs28\\b1\\1c&HEEF4F4&}or plug in a USB drive to play.')
        table.insert(lines, '{\\an5\\pos(640,636)\\bord0\\shad0\\fs18\\1c&HA2B09F&}Hotspot paused after 5 min to prevent overheating')
    end
    return table.concat(lines, '\n')
end

local function render()
    local file = io.open(settings.state, 'r')
    if file then
        local value = utils.parse_json(file:read('*a'))
        file:close()
        if value then
            local now = mp.get_time()
            local value_splash = value.splash or ''
            if generation ~= value.generation or value.loading or (loading and not value.loading) then
                deadline = now + 5
            end
            if value.power and value.loading and saved_mute == nil then
                saved_mute = mp.get_property_native('mute', false)
                mp.set_property_native('mute', true)
            elseif not value.loading and saved_mute ~= nil then
                mp.set_property_native('mute', saved_mute)
                saved_mute = nil
            end
            generation = value.generation
            loading = value.loading
            splash = value_splash
            state = value
        end
    end
    local now = mp.get_time()
    local wifi_active = state and type(state.wifi) == 'table' and state.wifi.mode and state.wifi.mode ~= ''
    local is_backdrop = (wifi_active and true or false) or (loading and true or false)
    local show = wifi_active or (state and state.power and (loading or now < deadline))
    if show then
        local data = wifi_active and render_wifi_screen(state.wifi, now)
            or ((loading and splash ~= '') and render_splash(state, now) or ((loading and blackout or '') .. state.ass))
        if visible and was_backdrop and not is_backdrop then
            overlay:remove()
            previous_data = nil
            repaint = true
        end
        if repaint or not visible or data ~= previous_data or (now - last_push) >= 0.5 then
            overlay.data = data
            overlay:update()
            previous_data = data
            last_push = now
        end
        visible = true
        was_backdrop = is_backdrop
    elseif visible then
        overlay:remove()
        visible = false
        previous_data = nil
        was_backdrop = false
    end
    repaint = false
end

local function redraw()
    repaint = true
    render()
end

mp.observe_property('osd-dimensions', 'native', redraw)
mp.register_event('start-file', redraw)
mp.register_event('end-file', redraw)
mp.register_event('file-loaded', redraw)
mp.register_event('video-reconfig', redraw)
mp.register_event('playback-restart', redraw)
if mp.register_script_message then mp.register_script_message('channelbox-overlay-refresh', redraw) end
mp.add_periodic_timer(1 / 15, render)
