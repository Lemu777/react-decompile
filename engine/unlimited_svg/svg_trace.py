#!/usr/bin/env python3
"""
Unlimited-SVG 统一 CLI（内置子模块）: 图像 → 可编辑矢量 SVG。

后端:
  hf   本地/远程 HuggingFace 模型（transformers，BF16，需要 CUDA GPU）
  vllm 已启动的 vLLM OpenAI 兼容服务（--server，如 http://127.0.0.1:10000/v1）

离线权重:
  把 Release `models-unlimited-svg` 还原到目录后，用 --model ./unlimited-svg 指向它即可
  （hf 后端对本地目录以 local_files_only 加载，不访问网络）。

示例:
  python3 svg_trace.py diagram.png --model ./unlimited-svg --out diagram.svg
  python3 svg_trace.py photo.jpg --model ./unlimited-svg --temperature 0.6 --out photo.svg
  python3 svg_trace.py ui.png --backend vllm --server http://127.0.0.1:10000/v1 --out ui.svg
  python3 svg_trace.py any.png --prepare-only prepared.png     # 仅预处理，验证环境
"""

import argparse
import base64
import io
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageOps

CANVAS = 2048
DEFAULT_MODEL = os.environ.get("UNLIMITED_SVG_MODEL", "baidu/Unlimited-SVG")
PROMPT = "<image> SVG:"


def flatten_alpha(image):
    """透明像素合成到白底，避免转黑。"""
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    white = Image.new("RGB", rgba.size, (255, 255, 255))
    white.paste(rgba, mask=rgba.getchannel("A"))
    return white


def prepare_image(image_path, canvas=CANVAS):
    """EXIF 矫正 + 透明铺白 + 等比缩放居中到 canvas×canvas 灰底。"""
    with Image.open(image_path) as image:
        img = flatten_alpha(ImageOps.exif_transpose(image))
    return ImageOps.pad(img, (canvas, canvas), method=Image.Resampling.BICUBIC, color=(127, 127, 127))


def extract_svg(raw):
    """从模型输出抽取首个完整 <svg>...</svg> 并校验 XML 良构。"""
    match = re.search(r"<svg\b.*?</svg>", raw, re.DOTALL)
    if match is None:
        raise ValueError("输出中未找到完整 <svg>...</svg>（Incomplete SVG）")
    svg = match.group()
    try:
        ElementTree.fromstring(svg)
    except ElementTree.ParseError as e:
        raise ValueError(f"SVG 不是良构 XML: {e}")
    return svg


def run_hf(image_path, model, out_dir, temperature, max_new_tokens, device):
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModel, AutoTokenizer

    if os.path.isdir(model):
        model_path = model
        extra = {"local_files_only": True}
    else:
        model_path = snapshot_download(model)
        extra = {}
    tokenizer = AutoTokenizer.from_pretrained(model_path, trust_remote_code=True, **extra)

    options = {"low_cpu_mem_usage": True}
    weights = list(Path(model_path).glob("model*.safetensors"))
    if len(weights) == 1:
        from safetensors import safe_open
        from safetensors.torch import load_file

        with safe_open(weights[0], framework="pt", device="cpu") as shard:
            if shard.metadata() is None:
                options = {"low_cpu_mem_usage": False, "state_dict": load_file(weights[0])}

    model_obj = AutoModel.from_pretrained(
        model_path, trust_remote_code=True, use_safetensors=True,
        torch_dtype=torch.bfloat16, attn_implementation="eager", **extra, **options,
    ).eval()
    if device:
        model_obj = model_obj.to(device)

    original_generate = model_obj.generate

    def generate(*args, **kwargs):
        kwargs.pop("temperature", None)
        kwargs.update(
            max_new_tokens=max_new_tokens,
            no_repeat_ngram_size=0,
            do_sample=temperature > 0,
            repetition_penalty=1,
        )
        if temperature > 0:
            kwargs.update(temperature=temperature, top_p=1.0, top_k=0)
        return original_generate(*args, **kwargs)

    model_obj.generate = generate

    prepared = Path(out_dir) / "input-2048.png"
    prepare_image(image_path).save(prepared)
    with torch.inference_mode():
        return model_obj.infer(
            tokenizer, prompt=PROMPT, image_file=str(prepared),
            output_path=out_dir, base_size=CANVAS, image_size=CANVAS,
            crop_mode=False, eval_mode=True,
        )


def run_vllm(image_path, server, temperature, max_new_tokens, timeout):
    from openai import OpenAI

    buf = io.BytesIO()
    prepare_image(image_path).save(buf, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    client = OpenAI(base_url=server, api_key="EMPTY", timeout=timeout)
    chunks = []
    with client.chat.completions.create(
        model="Unlimited-SVG",
        messages=[{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": url}},
            {"type": "text", "text": PROMPT},
        ]}],
        temperature=temperature, top_p=1, max_tokens=max_new_tokens, stream=True,
        extra_body={"top_k": 0, "repetition_penalty": 1},
    ) as stream:
        for chunk in stream:
            if chunk.choices:
                delta = chunk.choices[0].delta.content or ""
                chunks.append(delta)
                sys.stderr.write(delta)
                sys.stderr.flush()
    return "".join(chunks)


def main():
    p = argparse.ArgumentParser(description="Unlimited-SVG: 图像 → 可编辑 SVG（子模块 CLI）")
    p.add_argument("image", help="输入图像（png/jpg/...）")
    p.add_argument("--model", default=DEFAULT_MODEL,
                   help="HF repo id 或本地权重目录（默认 $UNLIMITED_SVG_MODEL 或 baidu/Unlimited-SVG）")
    p.add_argument("--backend", choices=["hf", "vllm"], default="hf")
    p.add_argument("--server", default="http://127.0.0.1:10000/v1", help="vLLM OpenAI 兼容服务地址")
    p.add_argument("--out", "-o", default="output.svg", help="输出 SVG 路径")
    p.add_argument("--temperature", type=float, default=0.0,
                   help="0=贪心（CAD/图表/文字）；自然照片可 0.5-0.8")
    p.add_argument("--max-new-tokens", type=int, default=30000)
    p.add_argument("--timeout", type=int, default=6000, help="vllm 请求超时（秒）")
    p.add_argument("--device", default="cuda", help="hf 后端设备（cuda / cuda:0 / cpu）")
    p.add_argument("--prepare-only", metavar="PNG", help="只做 2048 预处理并保存，不推理")
    args = p.parse_args()

    if args.prepare_only:
        prepare_image(args.image).save(args.prepare_only)
        print(f"prepared -> {args.prepare_only} ({CANVAS}x{CANVAS})")
        return 0

    if not os.path.isfile(args.image):
        print(f"输入图像不存在: {args.image}", file=sys.stderr)
        return 2

    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    raw_dir = out.parent / (out.stem + ".raw")
    raw_dir.mkdir(exist_ok=True)

    if args.backend == "hf":
        raw = run_hf(args.image, args.model, str(raw_dir), args.temperature,
                     args.max_new_tokens, args.device)
    else:
        raw = run_vllm(args.image, args.server, args.temperature,
                       args.max_new_tokens, args.timeout)
    raw = raw or ""
    (raw_dir / "output.txt").write_text(raw, encoding="utf-8")
    try:
        svg = extract_svg(raw)
    except ValueError as e:
        print(f"{e}; 原始输出见 {raw_dir / 'output.txt'}", file=sys.stderr)
        return 1
    out.write_text(svg, encoding="utf-8")
    print(f"SVG -> {out} ({len(svg)} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
