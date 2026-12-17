# Unlimited-SVG（内置子模块）

> 图像 → 可编辑矢量 SVG。上游：[baidu/Unlimited-SVG](https://github.com/baidu/Unlimited-SVG)（MIT），
> 固化提交 `0ec023b0ef3e421fb431acb64d753d6d4928c1f2`；权重 `baidu/Unlimited-SVG`（6.69GB），
> 已镜像到本仓库 Release [`models-unlimited-svg`](https://github.com/Lemu777/react-decompile/releases/tag/models-unlimited-svg)。

## 文件

| 文件 | 来源 | 说明 |
|---|---|---|
| `svg_trace.py` | 本仓库 | 统一 CLI：离线本地权重 / vLLM 服务、温度控制、SVG 抽取+XML 校验 |
| `infer_hf.py` | 上游原样 | transformers 官方示例 |
| `infer_vllm.py` | 上游原样 | vLLM OpenAI 兼容服务官方示例 |
| `LICENSE` | 上游原样 | MIT（Baidu） |

## 用法

```bash
# 1) 还原离线权重（Release 内含 HF 自定义代码/tokenizer/config + 分卷 safetensors）
gh release download models-unlimited-svg -R Lemu777/react-decompile -D ./parts
cd parts && mkdir -p ../unlimited-svg
for f in unlimited-svg__*.part000; do
  base="${f%.part000}"; name="${base#unlimited-svg__}"
  name="$(echo "$name" | sed 's/__/\//g')"
  mkdir -p "../unlimited-svg/$(dirname "$name")"
  cat "${base}".part* > "../unlimited-svg/${name}"
done

# 2) 推理（hf 后端，BF16 需要 CUDA GPU）
python3 svg_trace.py diagram.png --model ./unlimited-svg --out diagram.svg
python3 svg_trace.py photo.jpg  --model ./unlimited-svg --temperature 0.6 --out photo.svg

# 或 vLLM 服务
python3 svg_trace.py ui.png --backend vllm --server http://127.0.0.1:10000/v1 --out ui.svg

# 只验证预处理链路（无需 GPU/torch）
python3 svg_trace.py any.png --prepare-only prepared.png
```

温度建议：CAD/图表/流程图/文字密集用 `0–0.3`；自然照片用 `0.5–0.8`。
依赖（与上游一致）：`torch==2.6.0 transformers==4.46.3 tokenizers==0.20.3 safetensors==0.8.0
pillow==13.0.0 einops==0.8.2 addict==2.4.0 easydict==1.14 accelerate==1.16.0 huggingface_hub==0.36.0`。
vLLM 后端另需 `openai`。

## 门禁

输出必须是良构 XML 且包含完整 `<svg>...</svg>`，否则 `svg_trace.py` 返回非零并把原始输出留在 `<out>.raw/output.txt`。
