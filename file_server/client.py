"""
TALK to the file server over stdio, by hand: one line of JSON goes out, one comes back.

    with Server(server_command("hunt", permissions=..., log=...)) as s:
        s.tools()                                      # tools/list: the menu
        s.call("read_file", {"path": "app/db.py"})     # tools/call: one request

The program itself uses this client (to open the file under review and to check the tool
lock). Red and Blue use the same server through LangChain's or Strands' MCP client.
"""
import json
import os
import queue
import subprocess
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# The server needs the `mcp` package 2.x. The agents' environment has 1.x (the MCP adapters
# pin it), so the server runs with its own interpreter. See "How to run" in the README.
SERVER_PYTHON = Path(os.environ.get("ESCAPE_HUNTER_SERVER_PYTHON") or ROOT / ".venv-server" / "bin" / "python")

# The tag every message carries in version 2026-07-28 of the protocol.
TAG = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "escape-hunter", "version": "0.1"},
    "io.modelcontextprotocol/clientCapabilities": {},
}


def server_command(agent, permissions=None, log=None):
    """The whole command that starts the file server for one agent."""
    command = [str(SERVER_PYTHON), str(HERE / "server.py"), "--agent", agent]
    if permissions:
        command += ["--permissions", str(permissions)]
    if log:
        command += ["--log", str(log)]
    return command


class ServerDown(Exception):
    """The server closed or did not answer in time. The message carries what it left written."""


class Server:
    def __init__(self, command, wait=30):
        self._wait = wait
        self._notes = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        try:
            self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=self._notes, text=True, encoding="utf-8")
        except FileNotFoundError:
            raise ServerDown(f"The file server's Python was not found: {command[0]}. "
                             "Create .venv-server or set ESCAPE_HUNTER_SERVER_PYTHON (see the README).") from None
        self._number = 0
        # A separate thread reads what the server answers. If it does not answer, that shows
        # within seconds instead of waiting for ever.
        self._lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put(None)   # the server closed

    def request(self, method, data=None):
        """Sends one message and returns the whole answer, as it arrives."""
        self._number += 1
        message = {"jsonrpc": "2.0", "id": self._number, "method": method,
                   "params": {**(data or {}), "_meta": TAG}}
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
            line = self._lines.get(timeout=self._wait)
        except (BrokenPipeError, queue.Empty):
            line = None
        if line is None:
            raise ServerDown(self.notes() or "The server did not answer.")
        return json.loads(line)

    def tools(self):
        """tools/list: the list of tools, each with its description and its contract."""
        return self.request("tools/list")["result"]["tools"]

    def call(self, name, arguments=None):
        """tools/call: returns (it went well, what it answered)."""
        result = self.request("tools/call", {"name": name, "arguments": arguments or {}})["result"]
        if result.get("isError"):
            return False, result["content"][0]["text"]
        return True, result.get("structuredContent", result.get("content"))

    def notes(self):
        """What the server wrote for whoever operates it (it does not travel to the client)."""
        self._notes.seek(0)
        return self._notes.read().strip()

    def close(self):
        try:
            self._process.stdin.close()
            self._process.wait(timeout=5)
        except Exception:
            self._process.kill()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
