#!/usr/bin/env python3
"""
Unlimited-SVG 的 UI 逆向胶水层：

  UI 截图 → 可编辑 SVG（Unlimited-SVG 推理/复用已有 SVG）→ 结构化 UI 规格
          → anything2rust 对拍基线（baseline.json）→ 预览画册（gallery.html）

产物目录（--out）:
  svg/<name>.svg         清洗后的可编辑 SVG
  svg/<name>.raw/        推理原始输出（仅推理路径）
  spec/<name>.json       结构化 UI 规格（文本/色板/元素/画布/统计）
  baseline.json          anything2rust 行协议基线，可直接喂 diffcheck.py
  manifest.json          输入 sha256、参数、逐图状态、耗时（逐图增量落盘）
  gallery.html           自包含预览画册（内联 SVG + 规格摘要）

子命令:
  trace   图像 → SVG → 规格/基线/画册；--from-svg-dir 可跳过 GPU 推理复用已有 SVG
  inspect 已有 SVG → 规格 JSON（纯离线，无 GPU/torch）

示例:
  python3 ui_reverse.py trace ui.png --model ./unlimited-svg --out ./ui_out
  python3 ui_reverse.py trace a.png b.png --backend vllm --out ./ui_out
  python3 ui_reverse.py trace ui.png --from-svg-dir ./existing_svg --out ./ui_out
  python3 ui_reverse.py inspect ui.svg --out ui_spec.json
"""

import argparse
import hashlib
import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import svg_trace  # noqa: E402

SCHEMA = "ui-reverse-spec/1"
MAX_ELEMENTS = 2000
MAX_PALETTE = 16
MAX_TEXTS = 1000
_SKIP_TAGS = {"defs", "clipPath", "mask", "symbol", "marker", "pattern", "filter", "linearGradient", "radialGradient", "style", "title", "desc"}


def _version():
    f = HERE.parents[1] / "VERSION"
    return f.read_text(encoding="utf-8").strip() if f.exists() else "0.0.0"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def _local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def sanitize_svg(svg_text):
    """移除 <script> 与 on* 事件属性（破坏性最小，保留其余排版/样式）。返回 (svg, removals)。"""
    removals = 0
    new, n = re.subn(r"<script\b[^>]*>.*?</script\s*>|<script\b[^>]*/>", "", svg_text, flags=re.DOTALL | re.I)
    removals += n
    new, n = re.subn(r"\son[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*')", "", new, flags=re.I)
    removals += n
    return new, removals


def _num(v):
    if v is None:
        return None
    try:
        return float(str(v).strip().replace("px", ""))
    except ValueError:
        return None


def _box(x=None, y=None, w=None, h=None):
    vals = [_num(x), _num(y), _num(w), _num(h)]
    return vals if all(v is not None for v in vals) else None


def _element_bbox(el):
    tag = _local(el.tag)
    a = el.attrib
    if tag == "rect" or tag == "image":
        return _box(a.get("x", 0), a.get("y", 0), a.get("width"), a.get("height"))
    if tag == "circle":
        cx, cy, r = _num(a.get("cx", 0)), _num(a.get("cy", 0)), _num(a.get("r"))
        return [cx, cy, 2 * r, 2 * r] if None not in (cx, cy, r) else None
    if tag == "ellipse":
        cx, cy = _num(a.get("cx", 0)), _num(a.get("cy", 0))
        rx, ry = _num(a.get("rx")), _num(a.get("ry"))
        return [cx, cy, 2 * rx, 2 * ry] if None not in (cx, cy, rx, ry) else None
    if tag == "line":
        x1, y1 = _num(a.get("x1", 0)), _num(a.get("y1", 0))
        x2, y2 = _num(a.get("x2", 0)), _num(a.get("y2", 0))
        if None in (x1, y1, x2, y2):
            return None
        return [min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)]
    if tag == "use" or tag == "text":
        x, y = _num(a.get("x", 0)), _num(a.get("y", 0))
        return [x, y, None, None] if None not in (x, y) else None
    return None


_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$|^rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\)$", re.I)


def normalize_color(value):
    """#rgb / #rrggbb / rgb(r,g,b) → #rrggbb；其余（none/url()/currentColor/named）返回 None。"""
    if not value:
        return None
    v = value.strip()
    if not _COLOR_RE.match(v):
        return None
    if v.startswith("#"):
        v = v[1:].lower()
        if len(v) == 3:
            v = "".join(c * 2 for c in v)
        return "#" + v
    nums = [int(x) for x in re.findall(r"\d{1,3}", v)]
    if any(n > 255 for n in nums):
        return None
    return "#{:02x}{:02x}{:02x}".format(*nums)


def build_spec(name, svg_text, source_path=None):
    """从 SVG 文本抽取结构化 UI 规格（确定性，无随机/时间字段）。"""
    root = ET.fromstring(svg_text)
    if _local(root.tag) != "svg":
        raise ValueError(f"根元素不是 svg: {root.tag}")

    by_tag = {}
    palette = {}
    texts = []
    elements = []
    total = 0

    for el in root.iter():
        tag = _local(el.tag)
        if tag in _SKIP_TAGS:
            continue
        total += 1
        by_tag[tag] = by_tag.get(tag, 0) + 1
        for attr in ("fill", "stroke", "stop-color", "flood-color"):
            c = normalize_color(el.attrib.get(attr))
            if c:
                palette[c] = palette.get(c, 0) + 1
        item = {"tag": tag, "bbox": _element_bbox(el)}
        if tag == "text":
            txt = "".join(el.itertext()).strip()
            if txt:
                item["text"] = txt
                if len(texts) < MAX_TEXTS:
                    texts.append({"text": txt, "pos": [_num(el.attrib.get("x", 0)), _num(el.attrib.get("y", 0))]})
        if len(elements) < MAX_ELEMENTS:
            elements.append(item)

    vb = root.attrib.get("viewBox")
    view_box = [float(x) for x in re.split(r"[,\s]+", vb.strip())] if vb else None
    src_info = None
    if source_path and Path(source_path).exists():
        p = Path(source_path)
        src_info = {"path": str(p), "sha256": sha256_file(p), "bytes": p.stat().st_size}
        try:
            with svg_trace.Image.open(p) as im:
                src_info.update({"width": im.size[0], "height": im.size[1]})
        except Exception:
            pass

    return {
        "schema": SCHEMA,
        "name": name,
        "source": src_info,
        "svg": {
            "sha256": sha256_bytes(svg_text.encode("utf-8")),
            "chars": len(svg_text),
            "width": _num(root.attrib.get("width")),
            "height": _num(root.attrib.get("height")),
            "viewBox": view_box,
        },
        "stats": {
            "elements": total,
            "by_tag": dict(sorted(by_tag.items())),
            "texts": by_tag.get("text", 0),
            "paths": by_tag.get("path", 0),
            "images": by_tag.get("image", 0),
        },
        "palette": [c for c, _ in sorted(palette.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_PALETTE]],
        "texts": texts,
        "elements": elements,
        "truncated": total > MAX_ELEMENTS,
    }


def derived_cases(spec, prefix=""):
    """把 UI 规格映射为 anything2rust 可对拍的确定性用例。"""
    cases = {
        "canvas": {"viewBox": spec["svg"]["viewBox"], "width": spec["svg"]["width"], "height": spec["svg"]["height"]},
        "stats": spec["stats"],
        "texts": [t["text"] for t in spec["texts"]],
        "palette": spec["palette"],
        "elements": spec["elements"],
    }
    return [{"name": f"{prefix}{k}", "ok": True, "value": v} for k, v in cases.items()]


def render_gallery(specs):
    """自包含 HTML 画册：每张 SVG 预览 + 规格摘要。"""
    cards = []
    for spec, svg in specs:
        swatches = "".join(
            f'<span class="sw" style="background:{c}" title="{c}"></span>' for c in spec["palette"][:12]
        )
        texts = " / ".join(html.escape(t["text"]) for t in spec["texts"][:6]) or "—"
        cards.append(
            f'<section class="card"><h2>{html.escape(spec["name"])}</h2>'
            f'<div class="preview">{svg}</div>'
            f'<p class="meta">elements {spec["stats"]["elements"]} · texts {spec["stats"]["texts"]} '
            f'· paths {spec["stats"]["paths"]}</p>'
            f'<p class="swatches">{swatches}</p>'
            f'<p class="texts">{texts}</p></section>'
        )
    return (
        "<!doctype html><html lang='zh'><head><meta charset='utf-8'>"
        "<title>UI Reverse — Unlimited-SVG</title><style>"
        "body{margin:0;padding:24px;background:#111;color:#eee;font:14px/1.5 system-ui,sans-serif}"
        "h1{font-size:18px;margin:0 0 16px}.card{background:#1c1c1e;border:1px solid #333;border-radius:10px;padding:16px;margin:0 0 20px}"
        ".preview{background:#fff;border-radius:6px;padding:8px;display:flex;justify-content:center}"
        ".preview svg{max-width:100%;height:auto}.meta,.texts{color:#aaa;margin:8px 0 0}"
        ".sw{display:inline-block;width:18px;height:18px;border-radius:4px;margin-right:4px;border:1px solid #444}"
        "</style></head><body><h1>UI Reverse — Unlimited-SVG</h1>"
        + "".join(cards)
        + "</body></html>"
    )


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def trace_one(image, out_dir, args, spec_registry):
    """处理单张图，返回 manifest item；失败抛异常由调用方记录。"""
    img = Path(image)
    stem = img.stem
    svg_dir = out_dir / "svg"
    svg_dir.mkdir(parents=True, exist_ok=True)
    raw_path = None

    if args.from_svg_dir:
        src_svg = Path(args.from_svg_dir) / f"{stem}.svg"
        if not src_svg.exists():
            raise FileNotFoundError(f"--from-svg-dir 缺少 {src_svg}")
        raw = src_svg.read_text(encoding="utf-8")
        svg = svg_trace.extract_svg(raw)
    else:
        raw_dir = svg_dir / f"{stem}.raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        if args.backend == "hf":
            raw = svg_trace.run_hf(str(img), args.model, str(raw_dir), args.temperature,
                                   args.max_new_tokens, args.device)
        else:
            raw = svg_trace.run_vllm(str(img), args.server, args.temperature,
                                     args.max_new_tokens, args.timeout)
        raw = raw or ""
        (raw_dir / "output.txt").write_text(raw, encoding="utf-8")
        raw_path = str(raw_dir / "output.txt")
        svg = svg_trace.extract_svg(raw)

    clean, removals = sanitize_svg(svg)
    spec = build_spec(stem, clean, source_path=str(img))
    spec["svg"]["sanitized_removals"] = removals
    svg_path = svg_dir / f"{stem}.svg"
    svg_path.write_text(clean, encoding="utf-8")
    write_json(out_dir / "spec" / f"{stem}.json", spec)
    spec_registry.append((spec, clean))
    item = {
        "name": stem,
        "input": str(img),
        "input_sha256": sha256_file(img) if img.exists() else None,
        "svg": str(svg_path),
        "svg_sha256": spec["svg"]["sha256"],
        "spec": str(out_dir / "spec" / f"{stem}.json"),
        "raw": raw_path,
        "status": "ok",
        "elements": spec["stats"]["elements"],
        "texts": len(spec["texts"]),
        "palette": spec["palette"],
    }
    return item


def write_baseline(out_dir, specs):
    cases = []
    for spec in specs:
        cases.extend(derived_cases(spec, prefix=f"{spec['name']}::"))
    write_json(out_dir / "baseline.json", {"module": "ui_reverse_" + out_dir.name, "cases": cases})


def cmd_trace(args):
    images = args.images
    if not args.from_svg_dir:
        missing = [p for p in images if not Path(p).is_file()]
        if missing:
            print(f"输入图像不存在: {missing}", file=sys.stderr)
            return 2
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    manifest = {
        "schema": SCHEMA,
        "tool": "unlimited_svg/ui_reverse.py",
        "version": _version(),
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": {
            "backend": "from-svg-dir" if args.from_svg_dir else args.backend,
            "model": None if args.from_svg_dir else args.model,
            "server": args.server if args.backend == "vllm" and not args.from_svg_dir else None,
            "temperature": args.temperature,
            "max_new_tokens": args.max_new_tokens,
            "from_svg_dir": args.from_svg_dir,
        },
        "items": [],
    }
    specs = []
    rc = 0
    for image in images:
        t0 = time.time()
        item = {"input": image}
        try:
            item = trace_one(image, out, args, specs)
        except Exception as e:  # 单图失败不拖垮整批，记录后非零退出
            rc = 1
            item.update({"name": Path(image).stem, "status": "error", "error": f"{type(e).__name__}: {e}"})
            print(f"[error] {image}: {item['error']}", file=sys.stderr)
        item["elapsed_s"] = round(time.time() - t0, 2)
        manifest["items"].append(item)
        manifest["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        write_json(manifest_path, manifest)

    write_baseline(out, [s for s, _ in specs])
    if not args.no_gallery and specs:
        (out / "gallery.html").write_text(render_gallery(specs), encoding="utf-8")

    ok = sum(1 for i in manifest["items"] if i["status"] == "ok")
    print(f"[ui_reverse] {ok}/{len(images)} ok -> {out} (manifest.json, baseline.json"
          + (", gallery.html)" if specs and not args.no_gallery else ")"))
    if rep := manifest["items"]:
        errors = [i for i in rep if i["status"] == "error"]
        if errors:
            print(f"[ui_reverse] {len(errors)} failed: " + ", ".join(i.get("name", "?") for i in errors), file=sys.stderr)
    return rc


def cmd_inspect(args):
    p = Path(args.svg)
    if not p.is_file():
        print(f"SVG 不存在: {p}", file=sys.stderr)
        return 2
    raw = p.read_text(encoding="utf-8")
    try:
        svg = svg_trace.extract_svg(raw)
        clean, removals = sanitize_svg(svg)
        spec = build_spec(p.stem, clean)
        spec["svg"]["sanitized_removals"] = removals
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if args.out:
        write_json(Path(args.out), spec)
        print(f"[ui_reverse] spec -> {args.out}")
    else:
        print(json.dumps(spec, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


def build_parser():
    p = argparse.ArgumentParser(description="Unlimited-SVG UI 逆向胶水层（截图→SVG→UI规格/对拍基线/画册）")
    sub = p.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("trace", help="图像 → SVG → 规格/基线/画册")
    t.add_argument("images", nargs="+", help="UI 截图/界面图路径（可多张）")
    t.add_argument("--out", "-o", required=True, help="输出目录")
    t.add_argument("--model", default=svg_trace.DEFAULT_MODEL, help="HF repo id 或本地离线权重目录")
    t.add_argument("--backend", choices=["hf", "vllm"], default="hf")
    t.add_argument("--server", default="http://127.0.0.1:10000/v1", help="vLLM OpenAI 兼容服务地址")
    t.add_argument("--temperature", type=float, default=0.0, help="UI 建议 0–0.3（贪心确定性）")
    t.add_argument("--max-new-tokens", type=int, default=30000)
    t.add_argument("--device", default="cuda")
    t.add_argument("--timeout", type=int, default=6000, help="vllm 请求超时（秒）")
    t.add_argument("--from-svg-dir", help="跳过推理：从该目录读取 <stem>.svg 作为结果（复用/离线调试）")
    t.add_argument("--no-gallery", action="store_true", help="不生成 gallery.html")
    t.set_defaults(func=cmd_trace)

    i = sub.add_parser("inspect", help="已有 SVG → 规格 JSON（离线）")
    i.add_argument("svg", help="现有 SVG 文件")
    i.add_argument("--out", "-o", help="规格 JSON 输出路径（缺省打印到 stdout）")
    i.set_defaults(func=cmd_inspect)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
