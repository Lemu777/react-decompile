#!/usr/bin/env python3
"""
把 LLM4Decompile 权重从 HuggingFace 镜像到 GitHub Releases（分卷，单卷 ≤ 1.9GB）。
支持断点续传、幂等重跑、上传后清理本地分卷。

用法:
  export GH_TOKEN=ghp_xxx
  python scripts/mirror_models.py --model 1.3b-v2 \
      --repo Lemu777/react-decompile

分卷还原（用户侧，在解压目录）:
  cat <model>__<filename>.part* > <filename>
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

MODEL_REPOS = {
    "1.3b-v2": "LLM4Binary/llm4decompile-1.3b-v2",
    "6.7b-v2": "LLM4Binary/llm4decompile-6.7b-v2",
    "9b-v2": "LLM4Binary/llm4decompile-9b-v2",
    "22b-v2": "LLM4Binary/llm4decompile-22b-v2",
    "1.3b-v1.5": "LLM4Binary/llm4decompile-1.3b-v1.5",
    "6.7b-v1.5": "LLM4Binary/llm4decompile-6.7b-v1.5",
    "33b": "arise-sustech/llm4decompile-33b",
    # 图像 → 可编辑 SVG 引擎（engine/unlimited_svg）
    "unlimited-svg": "baidu/Unlimited-SVG",
}

HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")
GH_API = "https://api.github.com"
DEFAULT_SPLIT = 1900 * 1024 * 1024  # 1.9GB < GitHub 2GB asset 上限


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def http_json(url, token=None, method="GET", data=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Mozilla/5.0"}
    if token:
        headers["Authorization"] = f"token {token}"
    body = json.dumps(data).encode() if data is not None else None
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def hf_list_files(repo):
    """返回 [(filename, size, lfs_sha256|None)]，优先带 blobs 的真实大小"""
    last = None
    for attempt in range(1, 6):
        for endpoint in (HF_ENDPOINT, "https://huggingface.co"):
            url = f"{endpoint}/api/models/{repo}?blobs=true"
            try:
                d = http_json(url)
                files = []
                for s in d.get("siblings", []):
                    size = s.get("size")
                    if size is None:
                        size = hf_head_size(endpoint, repo, s["rfilename"])
                    sha = (s.get("lfs") or {}).get("sha256")
                    files.append((s["rfilename"], size or 0, sha))
                return endpoint, files
            except Exception as e:
                last = e
                log(f"[warn] {url} 失败: {e}")
        if attempt < 5:
            log(f"  文件列表获取失败，{15 * attempt}s 后重试 ({attempt}/5)")
            time.sleep(15 * attempt)
    raise RuntimeError(f"无法获取 {repo} 文件列表: {last}")


def hf_head_size(endpoint, repo, filename):
    url = f"{endpoint}/{repo}/resolve/main/{filename}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return int(r.headers.get("Content-Length", 0))
    except Exception:
        return 0


def download_resumable(url, dest, expected_size):
    """断点续传下载；返回本地文件大小"""
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    for attempt in range(1, 11):
        have = os.path.getsize(dest) if os.path.exists(dest) else 0
        if expected_size and have == expected_size:
            return have
        headers = {"User-Agent": "Mozilla/5.0"}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                mode = "ab" if have and r.status == 206 else "wb"
                if mode == "wb":
                    have = 0
                log(f"  ↓ {os.path.basename(dest)} 从 {have/1e6:.1f}MB 开始")
                with open(dest, mode) as f:
                    last = time.time()
                    while True:
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        if time.time() - last > 30:
                            log(f"    ... {have/1e6:.0f}MB / {expected_size/1e6:.0f}MB")
                            last = time.time()
        except Exception as e:
            log(f"  [warn] 下载中断(attempt {attempt}): {e}")
            time.sleep(min(5 * attempt, 30))
            continue

        have = os.path.getsize(dest)
        if expected_size and have < expected_size:
            time.sleep(3)
            continue
        return have
    raise RuntimeError(f"下载失败: {url}")



def download_parallel(url, dest, expected_size, workers=6, chunk_size=8 * 1024 * 1024):
    """多连接分块并行下载（分块级断点续传 + 429 全局退避）；返回本地文件大小。"""
    # 小文件（<=32MB）走单连接，避免部分 CDN 忽略 Range 返回整文件导致块长度不符
    if not expected_size or expected_size <= max(chunk_size, 32 * 1024 * 1024):
        return download_resumable(url, dest, expected_size)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    total_chunks = (expected_size + chunk_size - 1) // chunk_size
    state_path = dest + ".state"
    done = set()
    if os.path.exists(state_path):
        try:
            done = set(json.load(open(state_path)))
        except Exception:
            done = set()
    done = {i for i in done if 0 <= i < total_chunks}
    if os.path.exists(dest) and os.path.getsize(dest) == expected_size and len(done) == total_chunks:
        return expected_size

    fd = os.open(dest, os.O_RDWR | os.O_CREAT)
    os.ftruncate(fd, expected_size)
    lock = threading.Lock()
    cooldown_until = {"t": 0.0}

    def fetch(idx):
        if idx in done:
            return idx
        start = idx * chunk_size
        end = min(start + chunk_size, expected_size) - 1
        delay = 3
        last_err = None
        for attempt in range(1, 21):
            with lock:
                wait = cooldown_until["t"] - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                req = urllib.request.Request(
                    url,
                    headers={"Range": f"bytes={start}-{end}", "User-Agent": "Mozilla/5.0"},
                )
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                if len(data) != end - start + 1:
                    raise IOError(f"short read {len(data)} != {end-start+1}")
                os.pwrite(fd, data, start)
                with lock:
                    done.add(idx)
                    _save_state(state_path, done)
                    if len(done) % 8 == 0 or len(done) == total_chunks:
                        mb = len(done) * chunk_size / 1e6
                        log(f"    ... {min(mb, expected_size/1e6):.0f}MB / {expected_size/1e6:.0f}MB")
                return idx
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code == 429:
                    # 配额限流：所有 worker 共享退避窗口，指数加大等待
                    with lock:
                        cooldown_until["t"] = max(cooldown_until["t"], time.time() + delay)
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                else:
                    time.sleep(min(delay, 15))
            except Exception as e:
                last_err = e
                time.sleep(min(delay, 15))
        raise RuntimeError(f"chunk {idx} 下载失败（重试 20 次）: {last_err}")

    log(f"  ↓ {os.path.basename(dest)} 并行 {workers} 连接分块下载（{total_chunks} 块，已完成 {len(done)}）")
    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(fetch, i) for i in range(total_chunks)]
            for f in as_completed(futs):
                f.result()
    finally:
        os.close(fd)
        if len(done) == total_chunks:
            if os.path.exists(state_path):
                os.remove(state_path)
        else:
            _save_state(state_path, done)
    return os.path.getsize(dest)


def _save_state(path, done):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(done), f)
    os.replace(tmp, path)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def ensure_release(repo, tag, title, body, token):
    url = f"{GH_API}/repos/{repo}/releases/tags/{tag}"
    try:
        rel = http_json(url, token)
        log(f"[release] 已存在: {rel['html_url']}")
        return rel
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    rel = http_json(
        f"{GH_API}/repos/{repo}/releases", token, "POST",
        {"tag_name": tag, "name": title, "body": body, "draft": False},
    )
    log(f"[release] 创建: {rel['html_url']}")
    return rel


def existing_assets(release, token):
    assets = {}
    base = release["assets_url"]
    page = 1
    while True:
        batch = http_json(f"{base}?per_page=100&page={page}", token)
        if not batch:
            break
        for a in batch:
            assets[a["name"]] = a
        if len(batch) < 100:
            break
        page += 1
    return assets


def uploaded_assets(release, token):
    """仅返回 state=uploaded 的 asset（未完成的残留不计入）"""
    return {
        n: a for n, a in existing_assets(release, token).items()
        if a.get("state", "uploaded") == "uploaded"
    }


def delete_asset(repo, asset, token):
    http_json(f"{GH_API}/repos/{repo}/releases/assets/{asset['id']}", token, "DELETE")


def upload_asset(upload_url, name, path, token):
    size = os.path.getsize(path)
    cmd = [
        "curl", "-sS", "--retry", "5", "--retry-all-errors", "--retry-delay", "5",
        "-X", "POST",
        "-H", f"Authorization: token {token}",
        "-H", "Content-Type: application/octet-stream",
        # 用 -T 流式上传；--data-binary @@file 会把 1.9GB 整个读进内存导致 OOM
        "-T", path,
        f"{upload_url}?name={name}",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"上传失败 {name}: {proc.stderr[-500:]}")
    try:
        resp = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"上传响应非 JSON: {proc.stdout[:300]}")
    if resp.get("size") == size:
        return
    # curl 不加 -f 时 HTTP 错误也会返回 0：识别已存在/已入库的情况，
    # 其余交给文件级复核（uploaded_assets 重新拉取列表+size 校对）
    msg = str(resp.get("message") or "")
    if "already_exists" in msg:
        return
    if resp.get("id") and resp.get("state", "uploaded") == "uploaded":
        return
    raise RuntimeError(f"上传失败 {name}: resp={proc.stdout[:300]}")


def upload_asset_resilient(repo, release, name, path, token):
    """上传失败时清理残留 asset 并重试"""
    last = None
    for attempt in range(1, 4):
        try:
            upload_asset(release["upload_url"].split("{")[0], name, path, token)
            return
        except Exception as e:
            last = e
            log(f"  [warn] 上传失败({attempt}/3): {e}")
            try:
                assets = existing_assets(release, token)
                if name in assets and assets[name].get("state") != "uploaded":
                    http_json(
                        f"{GH_API}/repos/{repo}/releases/assets/{assets[name]['id']}",
                        token, "DELETE",
                    )
                    log(f"  [warn] 已清理未完成 asset {name}")
            except Exception as e2:
                log(f"  [warn] 清理残留失败: {e2}")
            time.sleep(10 * attempt)
    raise last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="别名或组织/模型")
    ap.add_argument("--repo", default="Lemu777/react-decompile")
    ap.add_argument("--token", default=os.environ.get("GH_TOKEN", ""))
    ap.add_argument("--split-mb", type=int, default=DEFAULT_SPLIT // (1024 * 1024))
    ap.add_argument("--workers", type=int, default=6, help="并行分块连接数")
    ap.add_argument("--workdir", default="./mirror_work")
    ap.add_argument("--skip-files", default="", help="逗号分隔的要跳过的文件名")
    ap.add_argument("--keep-local", action="store_true")
    args = ap.parse_args()

    if not args.token:
        sys.exit("缺少 GH_TOKEN")

    hf_repo = MODEL_REPOS.get(args.model, args.model)
    model_name = args.model.split("/")[-1]
    tag = f"models-{model_name}"
    part_size = args.split_mb * 1024 * 1024
    skip = {s for s in args.skip_files.split(",") if s}

    endpoint, files = hf_list_files(hf_repo)
    files = [(f, s, h) for f, s, h in files if f not in skip]
    total = sum(s for _, s, _ in files)
    log(f"[{model_name}] {len(files)} 文件, 合计 {total/1e9:.2f}GB, endpoint={endpoint}")

    body = (
        f"LLM4Decompile `{model_name}` 权重镜像（上游 `{hf_repo}`，MIT 协议）。\n\n"
        f"共 {len(files)} 个原始文件，按 ≤{args.split_mb}MB 分卷。\n\n"
        "还原方法：\n"
        "```bash\n"
        f"gh release download {tag} -R {args.repo} -D ./parts\n"
        "cd parts\n"
        f"# 对每个原始文件：合并同名分卷\n"
        "for f in *.part000; do base=${f%.part000}; cat ${base}.part* > ../${base}; done\n"
        "```\n"
        "每个 `<model>__<filename>.partNNN` 对应原始文件 `<filename>`。\n"
    )
    release = ensure_release(args.repo, tag, f"LLM4Decompile {model_name} weights", body, args.token)
    have_assets = uploaded_assets(release, args.token)

    manifest_path = os.path.join(args.workdir, "..", f"{model_name}.manifest.json")
    manifest_path = os.path.abspath(manifest_path)
    manifest = {"model": model_name, "hf_repo": hf_repo, "files": []}
    if os.path.exists(manifest_path):
        try:
            manifest = json.load(open(manifest_path))
        except Exception:
            pass
    done_files = {m["filename"]: m for m in manifest.get("files", [])}

    for filename, size, want_sha in files:
        safe = filename.replace("/", "__")
        prefix = f"{model_name}__{safe}"
        log(f"\n=== {filename} ({size/1e9:.2f}GB) ===")

        # 如果该文件所有分卷都已上传，跳过
        if filename in done_files:
            prev = done_files[filename]
            prev_parts = prev.get("parts", [])
            if prev_parts and all(
                p["name"] in have_assets and have_assets[p["name"]].get("size") == p["size"]
                for p in prev_parts
            ):
                log("  已完整上传，跳过")
                continue

        src = os.path.join(args.workdir, "downloads", safe)
        url = f"{endpoint}/{hf_repo}/resolve/main/{filename}"
        # 已有 .state 说明上次分块下载未完成（文件是 ftruncate 的稀疏文件，大小不可信），必须续传
        state_path = src + ".state"
        complete = os.path.exists(src) and (size == 0 or os.path.getsize(src) == size) and not os.path.exists(state_path)
        if not complete:
            download_parallel(url, src, size, workers=args.workers)
        if want_sha:
            got = sha256_of(src)
            if got != want_sha:
                raise RuntimeError(f"sha256 校验失败 {filename}: {got} != {want_sha}")
            log("  sha256 校验通过")

        log("  分卷上传中...")
        parts = []
        part_dir = os.path.join(args.workdir, "parts")
        os.makedirs(part_dir, exist_ok=True)
        idx = 0
        with open(src, "rb") as f:
            while True:
                pname = f"{prefix}.part{idx:03d}"
                ppath = os.path.join(part_dir, pname)
                # 按 4MB 缓冲流式切片并增量算 sha256，避免把 1.9GB 读进内存 OOM
                h = hashlib.sha256()
                remaining = part_size
                psize = 0
                with open(ppath, "wb") as out:
                    while remaining > 0:
                        buf = f.read(min(4 * 1024 * 1024, remaining))
                        if not buf:
                            break
                        out.write(buf)
                        h.update(buf)
                        psize += len(buf)
                        remaining -= len(buf)
                if psize == 0:
                    os.remove(ppath)
                    break
                parts.append({
                    "name": pname,
                    "size": psize,
                    "sha256": h.hexdigest(),
                    "path": ppath,
                })
                remote = have_assets.get(pname)
                if remote and remote.get("size") == psize:
                    log(f"  = 已上传 {pname}")
                else:
                    if remote:
                        log(f"  [warn] {pname} 远端大小不符（{remote.get('size')} != {psize}），删除后重传")
                        delete_asset(args.repo, remote, args.token)
                    log(f"  ↑ {pname} ({psize/1e6:.0f}MB)")
                    upload_asset_resilient(args.repo, release, pname, ppath, args.token)
                if not args.keep_local:
                    os.remove(ppath)
                idx += 1
        log(f"  {len(parts)} 卷")

        if not args.keep_local:
            os.remove(src)

        # 上传后重新拉取远端列表复核，防止 asset 未真正落库
        fresh = uploaded_assets(release, args.token)
        bad = [
            p["name"] for p in parts
            if p["name"] not in fresh or fresh[p["name"]].get("size") != p["size"]
        ]
        if bad:
            raise RuntimeError(f"上传后校验失败，缺失/大小不符分卷: {bad}；请重跑本命令补传")

        done_files[filename] = {
            "filename": filename,
            "size": size,
            "sha256": want_sha,
            "parts": [{k: p[k] for k in ("name", "size", "sha256")} for p in parts],
        }
        manifest["files"] = list(done_files.values())
        with open(manifest_path, "w") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)

        log(f"  完成 {filename}")

    # 上传 manifest
    mname = f"{model_name}.manifest.json"
    msize = os.path.getsize(manifest_path)
    mremote = have_assets.get(mname)
    if not mremote or mremote.get("size") != msize:
        if mremote:
            delete_asset(args.repo, mremote, args.token)
        upload_asset_resilient(args.repo, release, mname, manifest_path, args.token)
        log(f"↑ {mname}")
    log(f"\n✓ {model_name} 全部完成: {release['html_url']}")


if __name__ == "__main__":
    main()
