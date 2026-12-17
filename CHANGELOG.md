# Changelog

遵循 [Semantic Versioning](https://semver.org/)（`MAJOR.MINOR.PATCH`）与 [Keep a Changelog](https://keepachangelog.com/)。
版本号真源为仓库根目录 [`VERSION`](VERSION)，发布对应 git tag `v<版本>`。

## [1.1.0] - 2026-12-17

### Added
- 内置子模块 `engine/unlimited_svg/`：图像 → 可编辑矢量 SVG（vendored from [baidu/Unlimited-SVG](https://github.com/baidu/Unlimited-SVG) @ `0ec023b0`，MIT）。
  - `svg_trace.py`：统一 CLI（本地离线权重 / vLLM OpenAI 兼容服务、温度控制、SVG 抽取 + XML 良构校验、`--prepare-only` 预处理自检）。
  - 上游 `infer_hf.py` / `infer_vllm.py` 原样保留，`LICENSE` 随附。
- Release `models-unlimited-svg`：`baidu/Unlimited-SVG` 全量 6.69GB（含 HF 自定义代码/tokenizer/config）按 ≤1.9GB 分卷镜像。
- 版本管理：`VERSION`、`CHANGELOG.md`、`react_decompile.py --version`、git tag + GitHub Release `v1.1.0`。
- `scripts/mirror_models.py` 新增 `unlimited-svg` 别名。

### Fixed
- 镜像脚本仅认 `state=uploaded` 且 size 一致的 asset；上传后复核所有分卷；manifest 按大小重传。

## [1.0.0] - 2026-12-16

### Added
- 五层架构：L0 `engine/autopilot/`、L1 `react_decompile.py`、L2 `engine/swarm/`、L3 REA + LLM4Decompile、L4 `engine/anything2rust/`（默认交付 Rust）。
- `SKILL.md` 完整协议、`README.md`、MIT `LICENSE`。
- 7 个 LLM4Decompile 家族权重（202.7GB，33b 仅 safetensors）按 ≤1.9GB 分卷镜像到 Releases `models-<别名>`，各含 manifest（sha256/大小）。
- `scripts/mirror_models.py`：并行分块下载、断点续传、429 退避、流式切片上传、上传后完整性复核。
