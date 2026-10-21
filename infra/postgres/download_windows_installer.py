"""从官方 EDB 地址并行下载并校验 PostgreSQL Windows 安装器。"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests


URL = "https://get.enterprisedb.com/postgresql/postgresql-17.11-4-windows-x64.exe"
SHA256 = "c9828fd3a4daebbeeace19bec2de5f38d73c047fce47278148b525cfbe28a5e4"
WORKERS = 8


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download_part(url: str, path: Path, start: int, end: int) -> None:
    expected = end - start + 1
    existing = path.stat().st_size if path.exists() else 0
    if existing == expected:
        return
    if existing > expected:
        path.unlink()
        existing = 0

    for attempt in range(5):
        try:
            headers = {"Range": f"bytes={start + existing}-{end}"}
            with requests.get(url, headers=headers, stream=True, timeout=(20, 60)) as response:
                response.raise_for_status()
                if response.status_code != 206:
                    raise RuntimeError(f"服务器未返回分段响应：{response.status_code}")
                with path.open("ab") as stream:
                    for block in response.iter_content(chunk_size=1024 * 1024):
                        if block:
                            stream.write(block)
            if path.stat().st_size != expected:
                raise RuntimeError(f"分段大小不匹配：{path.stat().st_size}/{expected}")
            return
        except Exception:
            if attempt == 4:
                raise
            existing = path.stat().st_size if path.exists() else 0
            time.sleep(2**attempt)


def main() -> int:
    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ["TEMP"]) / Path(URL).name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and file_sha256(destination) == SHA256:
        print(f"安装器已存在且校验通过：{destination}", flush=True)
        return 0

    with requests.head(URL, allow_redirects=True, timeout=30) as response:
        response.raise_for_status()
        total = int(response.headers["Content-Length"])

    chunk_size = (total + WORKERS - 1) // WORKERS
    ranges = [
        (index, index * chunk_size, min(total - 1, (index + 1) * chunk_size - 1))
        for index in range(WORKERS)
        if index * chunk_size < total
    ]
    parts = [destination.with_suffix(destination.suffix + f".part{index}") for index, _, _ in ranges]
    finished = threading.Event()

    def report_progress() -> None:
        while not finished.wait(5):
            downloaded = sum(path.stat().st_size for path in parts if path.exists())
            print(f"下载进度：{downloaded / 1024 / 1024:.1f}/{total / 1024 / 1024:.1f} MB", flush=True)

    reporter = threading.Thread(target=report_progress, daemon=True)
    reporter.start()
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as executor:
            futures = [
                executor.submit(download_part, URL, parts[index], start, end)
                for index, start, end in ranges
            ]
            for future in futures:
                future.result()
    finally:
        finished.set()
        reporter.join()

    temporary = destination.with_suffix(destination.suffix + ".assembling")
    with temporary.open("wb") as output:
        for part in parts:
            with part.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    output.write(block)

    actual_hash = file_sha256(temporary)
    if actual_hash != SHA256:
        temporary.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 校验失败：{actual_hash}")
    temporary.replace(destination)
    for part in parts:
        part.unlink(missing_ok=True)
    print(f"下载并校验完成：{destination}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
