"""HTTP 层：把核心业务能力暴露为本机 JSON API（仅标准库）。"""

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .core import DomainError, Store

ROUTES = []


def endpoint(method, pattern):
    rx = re.compile("^" + pattern + "$")

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn

    return deco


@endpoint("GET", r"/api/health")
def h_health(store, body):
    return 200, {"ok": True, "service": "pointwise-rehearsal", "version": 1}


@endpoint("POST", r"/api/families")
def h_create_family(store, body):
    return 201, store.create_family(body.get("name"), body.get("beats"))


@endpoint("GET", r"/api/families/(?P<fid>[^/]+)")
def h_get_family(store, body, fid):
    return 200, store.family_view(fid)


@endpoint("POST", r"/api/families/(?P<fid>[^/]+)/beats")
def h_add_beat(store, body, fid):
    return 201, store.add_beat(fid, body.get("label"), body.get("cue"),
                               body.get("after_beat_id"))


@endpoint("POST", r"/api/families/(?P<fid>[^/]+)/splits")
def h_split(store, body, fid):
    return 201, {"family_id": fid,
                 "parts": store.split_beat(fid, body.get("beat_id"),
                                           body.get("parts"))}


@endpoint("GET", r"/api/families/(?P<fid>[^/]+)/printings")
def h_family_printings(store, body, fid):
    return 200, store.printings_of_family(fid)


@endpoint("POST", r"/api/printings")
def h_register_printing(store, body):
    p = store.register_printing(body.get("family_id"), body.get("name"),
                                body.get("marks"),
                                body.get("parent_printing_id"))
    return 201, store.printing_view(p["printing_id"])


@endpoint("GET", r"/api/printings/(?P<pid>[^/]+)")
def h_get_printing(store, body, pid):
    return 200, store.printing_view(pid)


@endpoint("GET", r"/api/printings/(?P<pid>[^/]+)/tabs")
def h_printing_tabs(store, body, pid):
    return 200, store.tabs_of_printing(pid)


@endpoint("POST", r"/api/tabs")
def h_issue_tab(store, body):
    return 201, store.issue_tab(body.get("printing_id"), body.get("entries"),
                                body.get("note"))


@endpoint("GET", r"/api/tabs/(?P<tid>[^/]+)")
def h_get_tab(store, body, tid):
    return 200, store._tab(tid)


@endpoint("POST", r"/api/tabs/(?P<tid>[^/]+)/exchanges")
def h_exchange(store, body, tid):
    return 201, store.exchange_tab(tid, body.get("target_printing_id"))


@endpoint("GET", r"/api/tabs/(?P<tid>[^/]+)/exchanges")
def h_tab_exchanges(store, body, tid):
    return 200, store.exchanges_of_tab(tid)


@endpoint("GET", r"/api/exchanges/(?P<eid>[^/]+)")
def h_get_exchange(store, body, eid):
    return 200, store._exchange(eid)


def route(store, method, path, body):
    for m, rx, fn in ROUTES:
        if m != method:
            continue
        match = rx.match(path)
        if match:
            return fn(store, body, **match.groupdict())
    for m, rx, fn in ROUTES:
        if rx.match(path):
            raise DomainError("该资源不支持此请求方法",
                              code="method_not_allowed", status=405)
    raise DomainError(f"未知路径：{path}", code="not_found", status=404)


class ApiHandler(BaseHTTPRequestHandler):
    store = None  # 由 serve() 注入
    server_version = "PointwiseRehearsal/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 保持安静
        pass

    def _send(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise DomainError("请求体不是合法 JSON", code="invalid_json")
        if not isinstance(data, dict):
            raise DomainError("请求体必须是 JSON 对象", code="invalid_json")
        return data

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._readonly()

    def do_DELETE(self):
        self._readonly()

    def do_PATCH(self):
        self._readonly()

    def _readonly(self):
        self._send(405, {"error": {"code": "method_not_allowed",
                                   "message": "资源登记后只读，不支持修改或删除"}})

    def _dispatch(self, method):
        path = urlsplit(self.path).path
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        try:
            body = self._body() if method == "POST" else {}
            with self.store.lock:
                status, obj = route(self.store, method, path, body)
            self._send(status, obj)
        except DomainError as e:
            self._send(e.status, {"error": {"code": e.code, "message": e.message}})
        except Exception as e:  # pragma: no cover - 兜底
            self._send(500, {"error": {"code": "internal", "message": str(e)}})


def serve(host, port):
    store = Store()
    handler = type("BoundApiHandler", (ApiHandler,), {"store": store})
    httpd = ThreadingHTTPServer((host, port), handler)
    actual_host, actual_port = httpd.server_address[0], httpd.server_address[1]
    # 第一行 stdout 为机器可读的就绪信号（verify/demo 依赖）
    print("POINTWISE_LISTENING "
          + json.dumps({"host": actual_host, "port": actual_port}), flush=True)
    import sys
    print(f"排练页签服务已启动：http://{actual_host}:{actual_port}/api "
          f"(Ctrl+C 停止)", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
