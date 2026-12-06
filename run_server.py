#!/usr/bin/env python3
"""启动本机排练页签 HTTP 服务（start 入口）。"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pointwise.api import serve


def main():
    parser = argparse.ArgumentParser(description="排练页签本机 HTTP 服务")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("POINTWISE_PORT", "8377")),
                        help="监听端口（默认 8377，0 表示随机空闲端口）")
    args = parser.parse_args()
    serve(args.host, args.port)


if __name__ == "__main__":
    main()
