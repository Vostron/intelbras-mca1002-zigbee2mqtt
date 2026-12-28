import asyncio
import contextlib
import os
import socket
from pathlib import Path

BINARY = Path(__file__).resolve().parent.parent / "linux" / "zbridge"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def until(condition, timeout=10.0, what="condição"):
    deadline = asyncio.get_running_loop().time() + timeout
    while not (value := condition()):
        assert asyncio.get_running_loop().time() < deadline, f"não aconteceu a tempo: {what}"
        await asyncio.sleep(0.01)
    return value


class Bridge:
    """A ponte compilada para Linux, configurada pelo console como será no chip."""

    def __init__(self, folder, radio_port, binary=BINARY, **env):
        self.binary, self.env, self.flash = binary, env, folder
        self.config = folder / "config.bin"
        self.link_down = folder / "link-down"
        self.radio_port = radio_port
        self.port, self.metrics_port = free_port(), free_port()
        self.output = ""
        self.process = None

    async def start(self):
        env = {**os.environ, "ZB_RADIO_PORT": str(self.radio_port), "ZB_CONFIG": str(self.config), "ZB_LINK_DOWN": str(self.link_down),
               "ZB_FLASH": str(self.flash), **self.env}
        self.process = await asyncio.create_subprocess_exec(
            self.binary, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        self.reader = asyncio.create_task(self._read(self.process.stdout))
        await until(lambda: "\r\n> " in self.output or self.process.returncode is not None, what="início da ponte")
        if self.process.returncode is not None:
            await self.reader

    async def _read(self, stream):
        while data := await stream.read(4096):
            self.output += data.decode()

    async def stop(self):
        if self.process and self.process.returncode is None:
            self.process.terminate()
            await self.process.wait()
        assert "Sanitizer" not in self.output and "runtime error" not in self.output, self.output

    async def exited(self, timeout=10):
        code = await asyncio.wait_for(self.process.wait(), timeout)
        await self.reader
        return code

    async def type(self, line):
        """Digita uma linha e devolve o que apareceu até o próximo prompt."""
        start = len(self.output)
        self.process.stdin.write(line.encode() + b"\r")
        echo = (line[:4] + "*" * len(line[4:]) if line.startswith("key ") else line)[:40]
        await until(lambda: "\r\n> " in self.output[start:].partition(echo)[2] or self.process.returncode is not None, what=f"resposta a {line}")
        return self.output[start:]

    async def configure(self, **extra):
        settings = {"ssid": "Rede de Teste", "key": "senha, com espaco=1?", "allow": "127.0.0.1", "metrics-allow": "127.0.0.1",
                    "port": self.port, "metrics-port": self.metrics_port, **extra}
        await self.start()
        for name, value in settings.items():
            assert "ok (not saved yet)" in await self.type(f"{name} {value}"), name
        self.process.stdin.write(b"save\r")
        assert await self.exited() == 42
        assert "saved, rebooting" in self.output
        self.output = ""
        await self.start()
        await until(lambda: "online 127.0.0.1" in self.output, what="ponte no ar")

    async def http(self, request=b"GET /metrics HTTP/1.1\r\nHost: x\r\n\r\n"):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.metrics_port)
        writer.write(request)
        try:
            return (await asyncio.wait_for(reader.read(), 5)).decode()
        finally:
            writer.close()

    async def metrics(self):
        head, body = (await self.http()).split("\r\n\r\n", 1)
        assert head.startswith("HTTP/1.1 200 OK") and f"Content-Length: {len(body)}" in head
        return {name: float(value) for name, value in (line.rsplit(" ", 1) for line in body.splitlines() if not line.startswith("#"))}


@contextlib.asynccontextmanager
async def running(folder, radio_port, **extra):
    bridge = Bridge(folder, radio_port)
    try:
        await bridge.configure(**extra)
        yield bridge
    finally:
        await bridge.stop()
