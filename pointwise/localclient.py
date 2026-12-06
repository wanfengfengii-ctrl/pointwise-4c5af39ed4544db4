"""校验/演示共用的本机客户端：启动真实服务进程并发起真实 HTTP 调用。"""

import json
import os
import select
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ServerProc:
    """以子进程方式启动 run_server.py（与 start 入口一致），绑定随机空闲端口。"""

    def __init__(self):
        self.proc = None
        self.port = None

    def __enter__(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-B", os.path.join(ROOT, "run_server.py"),
             "--port", "0"],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ready, _, _ = select.select([self.proc.stdout], [], [], 15)
        if not ready:
            self.proc.kill()
            raise RuntimeError("服务启动超时（15 秒未就绪）")
        line = self.proc.stdout.readline().strip()
        if not line.startswith("POINTWISE_LISTENING "):
            err = self.proc.stderr.read()
            self.proc.kill()
            raise RuntimeError(f"服务启动失败：{line} {err}")
        self.port = json.loads(line[len("POINTWISE_LISTENING "):])["port"]
        return self

    def __exit__(self, *exc):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        return False


def call(port, method, path, body=None):
    """发起一次真实 HTTP 调用，返回 (status, json_obj)。"""
    url = f"http://127.0.0.1:{port}{path}"
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw}
