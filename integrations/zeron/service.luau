local zeron = require("./zeron")("graphimo-canvas")

local DEFAULT_PORT = 8765
local MAX_REPLY = 60000

local saved = zeron.store("port", DEFAULT_PORT)
local sessions: { [number]: { token: string, canvas: string? } } = {}

local SCAN_FROM, SCAN_TO = 8765, 8799

local function probe(port: number): boolean
	local ok, reply = pcall(function()
		return zeron.fetch(`http://127.0.0.1:{port}/api/bootstrap`, { timeout = 1 }):await()
	end)
	if not ok or reply.status ~= 200 then
		return false
	end
	local decoded, body = pcall(zeron.json.decode, reply.body)
	return decoded and type(body) == "table" and type(body.token) == "string"
end

-- The port to use: one the caller names; else the last one that answered; else
-- the first Graphimo server found on the usual ports (it may have been started
-- elsewhere, by hand or by another tool); else the preferred port, where a new
-- server would start.
local function port_of(args: any): number
	local port = if type(args) == "table" then args.port else nil
	if type(port) == "number" and port >= 1024 and port <= 65535 then
		return math.floor(port)
	end
	local preferred = saved:get() or DEFAULT_PORT
	if probe(preferred) then
		return preferred
	end
	for candidate = SCAN_FROM, SCAN_TO do
		if candidate ~= preferred and probe(candidate) then
			saved:set(candidate)
			return candidate
		end
	end
	return preferred
end

local function escape(text: string): string
	return (string.gsub(text, "[^%w%-_.~]", function(c: string): string
		return string.format("%%%02X", string.byte(c))
	end))
end

local function url(port: number, path: string): string
	return `http://127.0.0.1:{port}{path}`
end

local function detail(reply: any): string
	local ok, body = pcall(zeron.json.decode, reply.body)
	if ok and type(body) == "table" and type(body.detail) == "string" then
		return body.detail
	end
	return `HTTP {reply.status}`
end

local function connect(port: number): { token: string, canvas: string? }
	local reply = zeron.fetch(url(port, "/api/bootstrap"), { timeout = 5 }):await()
	if reply.status ~= 200 then
		error(`graphimo_unavailable: server on port {port} answered HTTP {reply.status}`, 0)
	end
	local body = zeron.json.decode(reply.body)
	local made = { token = body.token, canvas = body.canvas }
	sessions[port] = made
	return made
end

-- One request with the server's token. A 401 means the server restarted: fetch
-- a new token once and retry.
local function request(port: number, method: string, path: string, body: any?): any
	local function send(): any
		local session = sessions[port] or connect(port)
		local headers = { ["X-Graphimo-Token"] = session.token, Accept = "application/json" }
		if session.canvas then
			headers["X-Graphimo-Canvas"] = session.canvas
		end
		local options: any = { method = method, headers = headers, timeout = 60 }
		if body ~= nil then
			headers["Content-Type"] = "application/json"
			options.body = zeron.json.encode(body)
		end
		return zeron.fetch(url(port, path), options):await()
	end
	local ok, reply = pcall(send)
	if not ok then
		sessions[port] = nil
		error(`graphimo_unavailable: nothing is listening on port {port}. Start it with: graphimo workspace --port {port}`, 0)
	end
	if reply.status == 401 then
		sessions[port] = nil
		reply = send()
	end
	if reply.status >= 400 then
		error(`{if reply.status == 409 then "conflict" else "graphimo_error"}: {detail(reply)}`, 0)
	end
	return zeron.json.decode(reply.body)
end

local function bounded(value: any): any
	if #zeron.json.encode(value) > MAX_REPLY then
		error("too_large: the reply is too big. Narrow it with `query`, or ask for one block with `source`.", 0)
	end
	return value
end

local function status(port: number): any
	local ok, session = pcall(connect, port)
	if not ok then
		return { running = false, port = port }
	end
	return { running = true, port = port, canvas = session.canvas }
end

local function brief(port: number, query: string?, source: boolean?): any
	local path = "/api/canvas?mode=brief"
	if type(query) == "string" and query ~= "" then
		path ..= `&q={escape(query)}`
	end
	if source then
		path ..= "&source=true"
	end
	local reply = request(port, "GET", path)
	return bounded({
		session = reply.session,
		revision = reply.graph.revision,
		graph = reply.graph,
	})
end

-- Starts the server in the background (graphimo --detach returns once it
-- answers), so it outlives the 300 s a plugin's program may run.
local function start(port: number, workspace: string?): any
	local folder = if type(workspace) == "string" and workspace ~= "" then workspace else "~/Graphimo"
	local ok, result = pcall(function()
		return zeron.run("graphimo-canvas", { folder, "--port", tostring(port), "--create", "--detach" }, { timeout = 60 }):await()
	end)
	if not ok then
		error(`not_installed: could not run graphimo-canvas ({tostring(result)}). Install Graphimo (pipx install ./graphimo-web) so that graphimo-canvas is on your PATH, or start it yourself: graphimo-canvas <folder> --port {port}`, 0)
	end
	if result.status ~= 0 then
		local why = if result.stderr ~= "" then result.stderr else result.stdout
		error(`start_failed: {string.sub(why, 1, 400)}`, 0)
	end
	sessions[port] = nil
	return status(port)
end

zeron.serve("start", function(args: any): any
	return start(port_of(args), if type(args) == "table" then args.workspace else nil)
end)

zeron.serve("status", function(args: any): any
	return status(port_of(args))
end, { safe = true })

-- The window tells the service which port its setting names, so a tool that
-- names none reaches the same server the page shows.
zeron.serve("configure", function(args: any): any
	if type(args) == "table" and type(args.port) == "number" then
		saved:set(math.floor(args.port))
	end
	return { port = saved:get() }
end)

zeron.tool { name = "status", run = function(args: any): any
	return status(port_of(args))
end }

zeron.tool { name = "start", run = function(args: any): any
	local port = port_of(args)
	local current = status(port)
	if current.running then
		return current
	end
	return start(port, args.workspace)
end }

zeron.tool { name = "brief", run = function(args: any): any
	args = args or {}
	return brief(port_of(args), args.query, args.source)
end }

zeron.tool { name = "apply", run = function(args: any): any
	local actor = if type(args.actor) == "string" and args.actor ~= "" then args.actor else "zeron-agent"
	local reply = request(port_of(args), "POST", "/api/canvas", {
		actor = actor,
		action = args.action,
		payload = args.payload,
		session = args.session,
		revision = args.revision,
	})
	return bounded(reply)
end }

zeron.tool { name = "wait", run = function(args: any): any
	args = args or {}
	local port = port_of(args)
	local timeout = if type(args.timeout) == "number" then math.min(math.max(args.timeout, 1), 600) else 120
	local waited = 0
	while waited < timeout do
		local head = request(port, "GET", "/api/canvas?mode=head")
		if not head.graph.busy then
			return brief(port, nil, false)
		end
		zeron.sleep(0.5):await()
		waited += 0.5
	end
	error("timeout: Graphimo is still running blocks", 0)
end }
