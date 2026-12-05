"""Desktop OAuth and run-scoped feedback over Alloy's Streamable HTTP MCP endpoint."""

import asyncio
import hashlib
import json
import re
import secrets
import webbrowser
from contextlib import asynccontextmanager
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from review_run import review_context

DEFAULT_ENDPOINT = "https://aus.usealloy.ai/mcp"
CALLBACK = "http://127.0.0.1:46781/callback"


def endpoint(value):
    url = urlsplit(value.strip())
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path.rstrip("/") not in ("", "/mcp")):
        raise ValueError("Enter your HTTPS Alloy sign-in address or its /mcp endpoint.")
    return f"https://{url.netloc}/mcp"


class Credentials:
    def __init__(self, url):
        self.service = "PID Payloads / Alloy / " + hashlib.sha256(url.encode()).hexdigest()

    def load(self, key, model):
        import keyring
        data = keyring.get_password(self.service, key)
        return model.model_validate_json(data) if data else None

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        return self.load("tokens", OAuthToken)

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        return self.load("registration", OAuthClientInformationFull)

    async def set_tokens(self, tokens):
        import keyring
        keyring.set_password(self.service, "tokens", tokens.model_dump_json())

    async def set_client_info(self, info):
        import keyring
        keyring.set_password(self.service, "registration", info.model_dump_json())

    def forget(self):
        import keyring
        for key in ("tokens", "registration"):
            if keyring.get_password(self.service, key) is not None:
                keyring.delete_password(self.service, key)


@asynccontextmanager
async def session(url):
    import httpx
    from mcp import ClientSession
    from mcp.client.auth import OAuthClientProvider
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientMetadata

    reply = asyncio.get_running_loop().create_future()
    listener = None

    async def open_browser(auth_url):
        nonlocal listener
        expected_state = parse_qs(urlsplit(auth_url).query)["state"][0]

        async def receive(reader, writer):
            try:
                request = await asyncio.wait_for(reader.readline(), 5)
                words = request.decode("ascii", "replace").split()
                target = urlsplit(words[1]) if len(words) == 3 else None
                query = parse_qs(target.query) if target else {}
                state = query.get("state", [""])[0]
                valid = (target and words[0] == "GET" and target.path == "/callback"
                         and secrets.compare_digest(state.encode(), expected_state.encode()) and not reply.done())
                if valid and query.get("code"):
                    reply.set_result((query["code"][0], state))
                    status, body = "200 OK", "Sign-in received. Return to PID Payloads."
                elif valid and query.get("error"):
                    reply.set_exception(ValueError("Alloy sign-in was declined."))
                    status, body = "200 OK", "Sign-in cancelled. Return to PID Payloads."
                else:
                    status, body = "400 Bad Request", "Invalid callback."
                writer.write((f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nCache-Control: no-store\r\n"
                              f"Connection: close\r\nContent-Length: {len(body)}\r\n\r\n{body}").encode())
                await writer.drain()
            finally:
                writer.close()

        if listener is None:
            listener = await asyncio.start_server(receive, "127.0.0.1", urlsplit(CALLBACK).port)
        if not await asyncio.to_thread(webbrowser.open, auth_url):
            raise ValueError("Could not open the default browser for Alloy sign-in.")

    async def callback():
        return await asyncio.wait_for(reply, 180)

    auth = OAuthClientProvider(url, OAuthClientMetadata(client_name="PID Payloads",
                               redirect_uris=[CALLBACK], token_endpoint_auth_method="none"),
                               Credentials(url), open_browser, callback)
    try:
        async with httpx.AsyncClient(auth=auth, timeout=httpx.Timeout(180, connect=12),
                                     follow_redirects=True) as client:
            async with streamable_http_client(url, http_client=client) as (read, write, _):
                async with ClientSession(read, write) as connected:
                    await connected.initialize()
                    yield connected
    finally:
        if listener:
            listener.close()
            await listener.wait_closed()


def display(result):
    content = "\n".join(block.text for block in result.content if getattr(block, "type", "") == "text")
    if not content and result.structuredContent is not None:
        content = json.dumps(result.structuredContent, indent=2, ensure_ascii=False)
    if result.isError:
        raise ValueError(content or "Alloy returned a tool error.")
    if not content:
        raise ValueError("Alloy returned no readable result.")
    return content


async def discover(client):
    tools = {}
    cursor = None
    while True:
        page = await client.list_tools(cursor=cursor)
        tools.update({tool.name: tool for tool in page.tools})
        cursor = page.nextCursor
        if not cursor:
            return tools


def role(tool):
    name = tool.name
    if name in ("alloy_request", "ask_alloy", "ask_alloy_agent", "handoff_to_alloy"):
        return "analyse"
    if name in ("get_report", "get_mission_summary"):
        return "retrieve"
    if re.fullmatch(r"(get|check|poll)_(alloy_|agent_)?(task|request|investigation|job)(_(status|result))?", name):
        return "status"
    description = (getattr(tool, "description", "") or "").lower()
    if (re.search(r"\b(delegate|hand off|hand-off|handoff|ask)\b", description)
            and re.search(r"\balloy(?: ai)? (?:sub)?agent\b", description)
            and re.match(r"ask_|handoff_|delegate_|request_", name)):
        return "analyse"
    return None


async def connect(url):
    async with session(url) as client:
        tools = await discover(client)
        identity = None
        if "whoami" in tools and not tools["whoami"].inputSchema.get("required"):
            identity = display(await client.call_tool("whoami", {}))
        return {"tools": {name: role(tool) for name, tool in tools.items() if role(tool)},
                "total": len(tools), "identity": identity}


def evidence(run):
    rows = run["samples"]
    # Include evenly spaced context and full-resolution samples around the actual response.
    indices = set(range(0, len(rows), max(1, len(rows)//16)))
    indices.add(len(rows)-1)
    latency = run["checks"].get("latency", {}).get("value")
    times = [e["time_s"] for e in run["events"]]
    if latency is not None:
        times.append(times[1] + latency / 1000)
    for second in times:
        center = round(second / run["timestep_s"]) - 1
        indices.update(range(max(0, center-2), min(len(rows), center+4)))
    return {**review_context(run), "run_id": run["id"], "status": run.get("status", "complete"),
            "firmware_sha256": run["assembly"]["firmware_sha256"],
            "scene_sha256": run["scene_sha256"], "timestep_s": run["timestep_s"], "sample_count": len(rows),
            "target_events": run["events"], "sample_excerpt": [rows[i] for i in sorted(indices)]}


def arguments(tool, run, reference):
    """Use only fields the signed-in server actually advertises."""
    schema = tool.inputSchema
    properties = schema.get("properties", {})
    fields = {}
    if role(tool) == "analyse":
        prompt_key = next((k for k in ("prompt", "request", "task", "message", "question", "instructions",
                                       "query", "input", "user_request", "user_message")
                           if k in properties and properties[k].get("type", "string") == "string"), None)
        if prompt_key is None:
            string_fields = [k for k, v in properties.items() if v.get("type") == "string" and k in schema.get("required", [])]
            if len(string_fields) == 1 and not string_fields[0].endswith("id"):
                prompt_key = string_fields[0]
        if not prompt_key:
            raise ValueError(f"No supported text input in {tool.name}. Advertised fields: {', '.join(properties)}.")
        fields[prompt_key] = ("Review this measured MuJoCo run. Compare the recorded sensor readings with their "
                              "expectations and each completed check with its saved limit. Distinguish sensor readings "
                              "from controller outputs. Identify failed checks, cite simulation timestamps "
                              "in the form [t=0.444s], "
                              "distinguish observations from hypotheses and suggest one next test. Reply here. "
                              "Do not modify missions, reports or devices.\n"
                              + (f"Operator-supplied mission reference: {reference}\n" if reference else "")
                              + json.dumps(evidence(run), separators=(",", ":"), allow_nan=False))
    identifiers = ("mission_id", "missionId", "report_id", "reportId", "request_id", "task_id",
                   "investigation_id", "job_id", "id")
    for key in sorted(identifiers, key=lambda k: k not in schema.get("required", [])):
        if key in properties and reference:
            fields[key] = int(reference) if properties[key].get("type") == "integer" else reference
            break
    missing = set(schema.get("required", [])) - fields.keys()
    if missing:
        raise ValueError(f"{tool.name} requires {', '.join(sorted(missing))}. Check the reference and the advertised tool.")
    return fields


async def request_feedback(url, name, run, reference):
    async with session(url) as client:
        tools = await discover(client)
        if name not in tools or role(tools[name]) is None:
            raise ValueError("This tool is unavailable. Reconnect to refresh the organisation's tools.")
        args = arguments(tools[name], run, reference)
        result = await client.call_tool(name, args, read_timeout_seconds=timedelta(seconds=180))
        text = display(result)
        if role(tools[name]) != "analyse":
            return text
        # Some organisations return a finished answer, others advertise a job reader.
        status_tool = next((tool for tool in tools.values() if role(tool) == "status"), None)
        for _ in range(12):
            payload = result.structuredContent
            if payload is None:
                try:
                    payload = json.loads(text)
                except ValueError:
                    break
            if not isinstance(payload, dict) or status_tool is None:
                break
            status = str(payload.get("status", "")).lower()
            job = next((payload[k] for k in ("request_id", "job_id", "task_id", "investigation_id", "id")
                        if payload.get(k)), None)
            if status not in ("queued", "running", "pending", "processing", "in_progress") or not job:
                break
            try:
                params = arguments(status_tool, run, str(job))
                await asyncio.sleep(2.5)
                result = await client.call_tool(status_tool.name, params, read_timeout_seconds=timedelta(seconds=15))
                text = display(result)
            except Exception:
                return f"{text}\n\nCheck {status_tool.name} using job ID {job} to continue."
        return text
