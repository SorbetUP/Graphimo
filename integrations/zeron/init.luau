local zeron = require("./zeron")("graphimo-canvas")
local Button = require("@ds/button")
local EmptyState = require("@ds/empty_state")

-- "checking" until the service has answered, then "up" or "down".
local state = ui.shared("graphimo-canvas.state", "checking" :: string)
local port = zeron.setting("port")

-- The port of the server actually found: it may differ from the setting when
-- Graphimo was started elsewhere.
local found = ui.shared("graphimo-canvas.found", 0 :: number)

local function active_port(): number
	local f = found:peek()
	if f ~= 0 then
		return f
	end
	return port:peek() or 8765
end

local function address(): string
	return `http://127.0.0.1:{active_port()}/`
end

local web: any = nil
local loaded: string? = nil

local function show_canvas()
	if web == nil then
		web = ui.web("graphimo-canvas-page", { new_windows = true })
	end
	local target = address()
	if loaded ~= target then
		loaded = target
		web:load(target)
	end
end

local problem = ui.shared("graphimo-canvas.problem", "" :: string)
local busy = false

-- Checks the server; when none answers and the person allows it, starts one
-- in the background (once per call), then shows the canvas.
local function check(may_start: boolean)
	if busy then
		return
	end
	busy = true
	problem:set("")
	local current = port:peek() or 8765
	local service = zeron.service()
	local function finish(up: boolean, why: string?)
		busy = false
		if up then
			show_canvas()
			state:set("up")
		else
			-- Whatever the web view holds is stale once the server is gone.
			loaded = nil
			problem:set(why or "")
			state:set("down")
		end
	end
	service:call("configure", { port = current }):after(function()
		service:call("status", {}):after(function(result: any)
			if result.running then
				found:set(result.port)
				return finish(true)
			end
			if not may_start then
				return finish(false)
			end
			state:set("starting")
			service:call("start", { port = current, workspace = zeron.setting("workspace"):peek() }, { timeout = 90 }):after(function(started: any)
				if started.running then
					found:set(started.port)
				end
				finish(started.running == true, if started.running then nil else "Graphimo did not answer.")
			end, function(err: any)
				finish(false, string.sub(tostring(err), 1, 300))
			end)
		end, function(err: any)
			finish(false, zeron.reason(err))
		end)
	end, function(err: any)
		finish(false, zeron.reason(err))
	end)
end

zeron.on_setting(function(id: string)
	if id == "port" then
		loaded = nil
		found:set(0)
		check(false)
	end
end)

zeron.page {
	id = "canvas",
	title = zeron.t("page.title"),
	icon = "refresh",
	build = function(_page: any): Node
		ui.after(0, function()
			check(zeron.setting("autostart"):peek() ~= false)
		end)
		return ui.column {
			w_full = true,
			h_full = true,
			min_h = 0,
			ui.show(function(): boolean
				return state:get() == "up"
			end, ui.webview {
				id = "graphimo-canvas-view",
				label = "Graphimo",
				web = (function()
					if web == nil then
						web = ui.web("graphimo-canvas-page", { new_windows = true })
					end
					return web
				end)(),
				w_full = true,
				grow = 1,
				min_h = 0,
			}),
			ui.show(function(): boolean
				return state:get() == "starting"
			end, ui.column {
				w_full = true,
				grow = 1,
				items = "center",
				justify = "center",
				EmptyState { icon = "status-working", title = zeron.t("starting.title"), body = zeron.t("starting.body") },
			}),
			ui.show(function(): boolean
				return state:get() == "down" or state:get() == "checking"
			end, ui.column {
				w_full = true,
				grow = 1,
				items = "center",
				justify = "center",
				EmptyState {
					icon = "plug-circle",
					title = zeron.t("offline.title"),
					body = function(): string
						local why = problem:get()
						local text = zeron.s("offline.body", { port = port:get() or 8765 })
						return if why ~= "" then `{why}\n{text}` else text
					end,
					action = { label = zeron.t("offline.retry"), on_click = function()
						check(true)
					end },
					secondary = {
						label = zeron.t("offline.browser"),
						on_click = function()
							zeron.open_url(address())
						end,
					},
				},
			}),
		}
	end,
}
