#!/usr/bin/env python3
"""
ReAct × REA × LLM4Decompile — 五层逆向 Agent
--------------------------------------------
Layer 1: ReAct 循环（Thought→Action→Observation）· 驱动层
Layer 2: REA 42工具（macOS+Hopper 时自动启用）· 调度层
Layer 3: LLM4Decompile（汇编→C / 伪代码→润色C）· LLM反编译层

用法：
    python react_decompile.py --binary ./target --model 22b-v2
    python react_decompile.py --asm ./func.asm --mode end
    python react_decompile.py --ghidra ./pseudo.c --mode ref
    python react_decompile.py --binary ./app --stage understand --keyword auth
"""

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path


def _read_version():
    f = Path(__file__).resolve().parent / "VERSION"
    return f.read_text(encoding="utf-8").strip() if f.exists() else "0.0.0"


VERSION = _read_version()
from typing import Optional

# ──────────────────────────────────────────────────
# 模型后端抽象（本地 / Ollama / 预留 API）
# ──────────────────────────────────────────────────

MODEL_REPOS = {
    # v2 系列（LLM4Binary 官方，MIT）
    "1.3b-v2": "LLM4Binary/llm4decompile-1.3b-v2",
    "6.7b-v2": "LLM4Binary/llm4decompile-6.7b-v2",
    "9b-v2": "LLM4Binary/llm4decompile-9b-v2",
    "22b-v2": "LLM4Binary/llm4decompile-22b-v2",
    # v1.5 系列
    "1.3b-v1.5": "LLM4Binary/llm4decompile-1.3b-v1.5",
    "6.7b-v1.5": "LLM4Binary/llm4decompile-6.7b-v1.5",
    # v1 归档
    "33b": "arise-sustech/llm4decompile-33b",
    # 简写别名
    "1.3b": "LLM4Binary/llm4decompile-1.3b-v2",
    "6.7b": "LLM4Binary/llm4decompile-6.7b-v2",
    "9b": "LLM4Binary/llm4decompile-9b-v2",
    "22b": "LLM4Binary/llm4decompile-22b-v2",
}


class LLM4DecompileBackend:
    """统一封装 LLM4Decompile 的三种运行后端"""

    def __init__(self, backend: str = "transformers", model_size: str = "1.3b-v2"):
        self.backend = backend
        self.model_size = model_size
        self._model = None
        self._tokenizer = None

    def _repo_id(self) -> str:
        """解析模型标识：本地目录 / HF repo id / 预设别名"""
        if os.path.isdir(self.model_size):
            return self.model_size
        if "/" in self.model_size:
            return self.model_size
        repo = MODEL_REPOS.get(self.model_size)
        if repo is None:
            raise ValueError(
                f"未知模型: {self.model_size}，可选: {', '.join(MODEL_REPOS)}"
            )
        return repo

    def _load_transformers(self):
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoTokenizer, AutoModelForCausalLM
        except ImportError:
            raise RuntimeError("transformers/torch 未安装，pip install transformers torch")

        repo = self._repo_id()

        print(f"[模型] 加载 {repo} ...", file=sys.stderr)
        self._tokenizer = AutoTokenizer.from_pretrained(repo)
        dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
        kwargs = {"torch_dtype": dtype}
        if torch.cuda.is_available():
            kwargs["device_map"] = "auto"
        self._model = AutoModelForCausalLM.from_pretrained(repo, **kwargs)
        if torch.cuda.is_available():
            self._model = self._model.cuda()

    def generate(self, prompt: str, max_new_tokens: int = 4000,
                 temperature: float = 0.1) -> str:
        if self.backend == "transformers":
            return self._generate_transformers(prompt, max_new_tokens, temperature)
        elif self.backend == "ollama":
            return self._generate_ollama(prompt, max_new_tokens)
        else:
            raise ValueError(f"未知后端: {self.backend}")

    def _generate_transformers(self, prompt, max_new_tokens, temperature):
        import torch
        self._load_transformers()
        inputs = self._tokenizer(prompt, return_tensors="pt")
        if torch.cuda.is_available():
            inputs = {k: v.cuda() for k, v in inputs.items()}
        with torch.no_grad():
            outputs = self._model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                temperature=temperature,
                do_sample=temperature > 0,
                pad_token_id=self._tokenizer.eos_token_id,
            )
        return self._tokenizer.decode(outputs[0], skip_special_tokens=True)

    def _generate_ollama(self, prompt, max_new_tokens):
        model = self.model_size
        if "/" not in model and model not in MODEL_REPOS:
            model = f"llm4decompile-{model}"
        cmd = ["ollama", "run", model, prompt]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            raise RuntimeError(f"Ollama 失败: {proc.stderr}")
        return proc.stdout.strip()


# ──────────────────────────────────────────────────
# 工具层：ReAct 可调用的原子动作
# ──────────────────────────────────────────────────

@dataclass
class DecompileState:
    target: str = ""
    mode: str = "end"          # end | ref
    stage: str = "decompile"   # decompile | understand | recreate
    engine: str = "llm4decompile"  # rea | llm4decompile | fallback
    rea_available: bool = False
    current_asm: str = ""
    ghidra_pseudo: str = ""
    candidate_c: str = ""
    # Understand 阶段产物
    call_graph: dict = field(default_factory=dict)
    xrefs: list = field(default_factory=list)
    strings_found: list = field(default_factory=list)
    candidate_callees: list = field(default_factory=list)
    # 验证
    compile_ok: bool = False
    exec_ok: bool = False
    iteration: int = 0
    history: list = field(default_factory=list)
    errors: list = field(default_factory=list)


def tool_asm_extract(binary_path: str, method: str = "objdump",
                     function_filter: Optional[str] = None) -> str:
    """从二进制提取 x86_64 汇编"""
    if method == "raw_text":
        return Path(binary_path).read_text()

    if method == "objdump":
        cmd = ["objdump", "-d", "-M", "intel", binary_path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"objdump 失败: {proc.stderr}")
        out = proc.stdout
        if function_filter:
            # 简单过滤：保留目标函数及其紧邻的 <...>: 标签
            lines = out.splitlines()
            in_func = False
            filtered = []
            for line in lines:
                if function_filter in line and "<" in line:
                    in_func = True
                elif in_func and line.strip().endswith(">:") and function_filter not in line:
                    # 遇到下一个函数标签，退出
                    break
                if in_func:
                    filtered.append(line)
            out = "\n".join(filtered)
        return out

    if method == "ghidra":
        # 预留：Ghidra headless analyzer
        raise NotImplementedError("ghidra 模式需要配置 Ghidra 路径")

    raise ValueError(f"未知 method: {method}")


def tool_llm4decompile_end(asm_code: str, backend: LLM4DecompileBackend,
                            max_new_tokens: int = 4000) -> str:
    """End 模式：直接汇编 → C"""
    prompt = (
        "// Decompile the following x86_64 assembly into a single C function.\n"
        "// Keep function signature accurate. Use reasonable variable names.\n"
        "// Output ONLY the C function, no extra commentary.\n\n"
        + asm_code
        + "\n\n// C code:\n"
    )
    raw = backend.generate(prompt, max_new_tokens=max_new_tokens)
    return _extract_c_function(raw)


def tool_llm4decompile_ref(ghidra_pseudo: str, backend: LLM4DecompileBackend,
                            original_asm: Optional[str] = None) -> str:
    """Ref 模式：Ghidra 伪代码 → 优化 C"""
    asm_block = f"\n// Original assembly:\n{original_asm}\n" if original_asm else ""
    prompt = (
        "// Refine the following Ghidra decompiled pseudocode.\n"
        "// Fix type errors, restore variable names, correct branch logic.\n"
        "// Output ONLY the refined C function.\n"
        + asm_block
        + f"\n// Ghidra pseudocode:\n{ghidra_pseudo}\n\n// Refined C:\n"
    )
    raw = backend.generate(prompt, max_new_tokens=2000)
    return _extract_c_function(raw)


def tool_verify(c_code: str, opt_level: str = "O0") -> dict:
    """编译 + 运行验证"""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        cpath = os.path.join(td, "decompiled.c")
        epath = os.path.join(td, "decompiled")
        Path(cpath).write_text(c_code)

        proc = subprocess.run(
            ["gcc", f"-{opt_level}", "-Wall", "-Wextra", cpath, "-o", epath],
            capture_output=True, text=True, timeout=30,
        )
        compile_ok = proc.returncode == 0
        errors = proc.stderr

        exec_ok = False
        exec_output = ""
        if compile_ok:
            run = subprocess.run([epath], capture_output=True, text=True, timeout=5)
            exec_ok = run.returncode == 0
            exec_output = run.stdout + run.stderr

    error_class = _classify_errors(errors) if not compile_ok else []
    return {
        "compile_ok": compile_ok,
        "exec_ok": exec_ok,
        "errors": errors,
        "error_class": error_class,
        "exec_output": exec_output,
    }


def _classify_errors(errors: str) -> list:
    """把 gcc 错误归类"""
    classes = []
    if not errors:
        return classes
    patterns = [
        ("type_mismatch", r"conflicting types|incompatible|assignment from.*incompatible"),
        ("stack_frame", r"frame|stack|rbp|rsp|uninitialized"),
        ("branch_logic", r"expected declaration|expected ';'|before.*token"),
        ("missing_symbol", r"implicit declaration|undeclared|unknown type name"),
        ("syntax", r"syntax error|parse error"),
    ]
    for name, pat in patterns:
        if re.search(pat, errors, re.IGNORECASE):
            classes.append(name)
    return classes or ["unknown"]


# ──────────────────────────────────────────────────
# REA Bridge（CLI 封装 + 引擎检测）
# ──────────────────────────────────────────────────

class REABridge:
    """REA CLI/MCP 的薄封装，提供与平台无关的调用接口"""

    def __init__(self, binary_path: Optional[str] = None):
        self.binary_path = binary_path
        self.available = self._check_available()

    @staticmethod
    def _check_available() -> bool:
        """检测 REA 是否可用：node + npx + macOS + Hopper"""
        import platform
        if platform.system() != "Darwin":
            return False
        # 检查 npx 能否拉起 REA
        try:
            proc = subprocess.run(
                ["npx", "-y", "@morluto/rea", "--help"],
                capture_output=True, text=True, timeout=30,
            )
            return proc.returncode == 0 and "REA" in (proc.stdout + proc.stderr)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def _cli(self, *args: str, timeout: int = 300) -> dict:
        """执行 REA CLI 子命令，返回 {ok, stdout, stderr, raw}"""
        cmd = ["npx", "-y", "@morluto/rea", *args]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return {
                "ok": proc.returncode == 0,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "code": proc.returncode,
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "stdout": "", "stderr": "timeout", "code": -1}
        except FileNotFoundError as e:
            return {"ok": False, "stdout": "", "stderr": str(e), "code": -2}

    # ── 42工具中最常用的高层封装 ──

    def binary_overview(self, path: Optional[str] = None) -> dict:
        """对应 REA MCP 的 binary_overview"""
        p = path or self.binary_path
        return self._cli("analyze", p) if p else {"ok": False, "stderr": "no target"}

    def decompile_at(self, address: str, path: Optional[str] = None) -> dict:
        """CLI: rea decompile <binary> <addr>"""
        p = path or self.binary_path
        return self._cli("decompile", p, address)

    def search_strings(self, keyword: str, path: Optional[str] = None) -> dict:
        """CLI 不直接暴露，用 grep 替代（REA MCP 的 search_strings）"""
        p = path or self.binary_path
        return self._cli("strings", p)  # REA CLI 可能支持

    def doctor(self, path: Optional[str] = None) -> dict:
        p = path or self.binary_path
        return self._cli("doctor", "--target", p)


# ──────────────────────────────────────────────────
# 引擎可用性检测 + 路由
# ──────────────────────────────────────────────────

def detect_engines(binary_path: Optional[str] = None) -> dict:
    """检测当前环境可用的引擎，返回 {rea, llm4decompile}"""
    rea = REABridge(binary_path)
    return {
        "rea": rea,
        "rea_available": rea.available,
        "llm4decompile_available": True,  # 至少 Ollama 或 transformers 之一
    }


def _extract_c_function(raw: str) -> str:
    """从模型输出中提取 C 函数（去掉 markdown 包装等）"""
    # 去掉 ```c ... ```
    m = re.search(r"```c?\s*(.*?)```", raw, re.DOTALL)
    if m:
        raw = m.group(1)
    # 如果找不到，尝试从头匹配到最后一个 }
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        return raw[start:end + 1].strip()
    return raw.strip()


# ──────────────────────────────────────────────────
# ReAct 主循环
# ──────────────────────────────────────────────────

class ReActDecompileAgent:
    """ReAct × REA × LLM4Decompile 五层驱动"""

    MAX_STEPS = 20              # 上限提到 20（三阶段更长）
    DEADLOOP_THRESHOLD = 3

    def __init__(self, backend: LLM4DecompileBackend,
                 rea_bridge: Optional[REABridge] = None):
        self.backend = backend
        self.rea = rea_bridge
        self.state = DecompileState()
        if rea_bridge:
            self.state.rea_available = rea_bridge.available

    def run(self, target: str, mode: str,
            stage: str = "decompile",
            keyword: Optional[str] = None,
            asm_text: Optional[str] = None,
            ghidra_text: Optional[str] = None,
            binary_path: Optional[str] = None) -> DecompileState:
        self.state.target = target
        self.state.mode = mode
        self.state.stage = stage

        # ── 路由：选引擎 ──
        self.state.engine = self._select_engine(binary_path, asm_text, ghidra_text)
        print(f"[路由] engine={self.state.engine} stage={stage} rea_ok={self.state.rea_available}",
              file=sys.stderr)

        # ── 初始输入 ──
        if asm_text:
            self.state.current_asm = asm_text
        elif ghidra_text:
            self.state.ghidra_pseudo = ghidra_text
        elif binary_path:
            if self.state.engine == "rea":
                pass  # REA 自己管理二进制 session
            else:
                self.state.current_asm = tool_asm_extract(binary_path)

        # Understand 阶段：关键词锚定
        if stage == "understand" and keyword:
            self.state.strings_found = [keyword]

        # ── ReAct 循环 ──
        last_observation_sig = None
        deadloop_count = 0

        while self.state.iteration < self.MAX_STEPS:
            self.state.iteration += 1
            step = self.state.iteration

            thought = self._reason()
            print(f"\n{'='*60}\n[Step {step}] Thought: {thought}", file=sys.stderr)

            action, args = self._decide_action()
            print(f"[Step {step}] Action: {action}", file=sys.stderr)

            observation = self._execute(action, args)
            print(f"[Step {step}] Observation: "
                  f"{str(observation)[:200]}", file=sys.stderr)

            self.state.history.append({
                "step": step,
                "thought": thought,
                "action": action,
                "args": args,
                "observation": observation,
            })

            sig = json.dumps(observation, sort_keys=True, default=str)
            if sig == last_observation_sig:
                deadloop_count += 1
                if deadloop_count >= self.DEADLOOP_THRESHOLD:
                    print("[Agent] 死循环，提前终止", file=sys.stderr)
                    break
            else:
                deadloop_count = 0
            last_observation_sig = sig

            if action == "finish":
                break

        return self.state

    def _select_engine(self, binary_path, asm_text, ghidra_text) -> str:
        """路由：根据输入和环境选引擎"""
        # 纯文本输入 → 直接 LLM4Decompile
        if asm_text or ghidra_text:
            return "llm4decompile"

        # 有 REA 且目标是二进制 → REA 主引擎
        if self.state.rea_available and binary_path:
            return "rea"

        # 兜底：LLM4Decompile End + objdump
        return "llm4decompile"

    # ── ReAct 三大核心方法 ──

    def _reason(self) -> str:
        """Thought：启发式推理，覆盖三阶段"""
        s = self.state

        # 终止条件
        if s.compile_ok and s.exec_ok:
            return "编译+运行通过，任务完成。"
        if s.stage == "understand" and s.call_graph and s.candidate_callees:
            return "已拿到调用关系和 callees，可以进入 recreate 阶段。"

        # Decompile 阶段
        if not s.candidate_c and not s.ghidra_pseudo:
            if s.engine == "rea":
                return "先用 REA analyze 概览二进制，定位目标函数。"
            return "尚无反编译结果，先用 llm4decompile 生成候选。"

        if s.engine == "rea" and not s.ghidra_pseudo:
            return "REA 已打开二进制，提取伪代码后用 LLM4Decompile Ref 润色。"

        # verify 反馈
        if s.errors and not s.compile_ok:
            errs = s.errors if isinstance(s.errors, str) else s.errors[-1]
            return f"编译错误 [{errs}] → 针对性修复后再 verify。"

        if s.candidate_c and not s.compile_ok:
            return "候选 C 已生成，必须跑 verify 验证才能交付。"

        return "继续迭代：当前阶段目标 + 当前 engine 组合。"

    def _decide_action(self) -> tuple:
        """Action：启发式动作选择，覆盖三阶段 × 双引擎"""
        s = self.state

        if s.compile_ok and s.exec_ok:
            return ("finish", {"reason": "success"})

        # ── REA 引擎分支 ──
        if s.engine == "rea":
            return self._decide_action_rea()

        # ── LLM4Decompile 引擎分支（原逻辑，加三阶段感知） ──
        return self._decide_action_llm4d()

    def _decide_action_rea(self) -> tuple:
        """REA 引擎的动作选择"""
        s = self.state
        if not self.rea or not self.rea.available:
            # REA 不可用，降级
            self.state.engine = "llm4decompile"
            if not s.current_asm:
                return ("asm_extract", {"binary_path": s.target})
            return ("llm4decompile_end", {"asm_code": s.current_asm})

        if s.stage == "decompile":
            if not s.ghidra_pseudo:
                return ("rea_binary_overview", {})
            if not s.candidate_c:
                # REA 伪代码 → LLM4Decompile Ref 润色
                return ("llm4decompile_ref", {
                    "ghidra_pseudo": s.ghidra_pseudo,
                    "original_asm": s.current_asm or None,
                })

        if s.stage == "understand":
            if not s.call_graph:
                return ("rea_binary_overview", {})
            return ("rea_decompile_key_funcs", {})

        # recreate
        if not s.candidate_c:
            return ("llm4decompile_ref", {
                "ghidra_pseudo": s.ghidra_pseudo or "",
                "original_asm": s.current_asm or None,
            })

        return ("verify", {"c_code": s.candidate_c})

    def _decide_action_llm4d(self) -> tuple:
        """LLM4Decompile 引擎的动作选择"""
        s = self.state
        if not s.candidate_c:
            if s.mode == "end" and s.current_asm:
                return ("llm4decompile_end", {"asm_code": s.current_asm})
            if s.mode == "ref" and s.ghidra_pseudo:
                return ("llm4decompile_ref", {
                    "ghidra_pseudo": s.ghidra_pseudo,
                    "original_asm": s.current_asm or None,
                })
            if s.current_asm:
                return ("llm4decompile_end", {"asm_code": s.current_asm})
            return ("finish", {"reason": "no_input"})

        if not s.compile_ok:
            return ("verify", {"c_code": s.candidate_c})

        # 编译过但逻辑存疑 → 切 Ref 润色
        return ("llm4decompile_ref", {
            "ghidra_pseudo": s.candidate_c,
            "original_asm": s.current_asm or None,
        })

    def _execute(self, action: str, args: dict) -> dict:
        """执行动作（覆盖 REA / LLM4Decompile / verify）"""
        # ── REA 动作 ──
        if action == "rea_binary_overview":
            if not self.rea:
                return {"ok": False, "reason": "REA not initialized"}
            r = self.rea.binary_overview()
            self.state.ghidra_pseudo = r.get("stdout", "")[:4000] if r.get("ok") else ""
            return {"rea_ok": r["ok"], "pseudo_len": len(self.state.ghidra_pseudo)}

        if action == "rea_decompile_key_funcs":
            # CLI 批量反编译不直接暴露，走 overview 输出
            return self._execute("rea_binary_overview", args)

        # ── asm_extract ──
        if action == "asm_extract":
            self.state.current_asm = tool_asm_extract(args["binary_path"])
            return {"asm_len": len(self.state.current_asm)}

        # ── LLM4Decompile 动作 ──
        if action == "llm4decompile_end":
            c = tool_llm4decompile_end(args["asm_code"], self.backend)
            self.state.candidate_c = c
            return {"generated": True, "c_len": len(c)}

        if action == "llm4decompile_ref":
            c = tool_llm4decompile_ref(
                args["ghidra_pseudo"], self.backend, args.get("original_asm")
            )
            self.state.candidate_c = c
            return {"refined": True, "c_len": len(c)}

        # ── verify ──
        if action == "verify":
            result = tool_verify(args["c_code"])
            self.state.compile_ok = result["compile_ok"]
            self.state.exec_ok = result["exec_ok"]
            if not result["compile_ok"]:
                self.state.errors = result.get("error_class", [])
            return result

        if action == "finish":
            return {"finish_reason": args.get("reason")}

        return {"error": f"unknown action: {action}"}


# ──────────────────────────────────────────────────
# CLI 入口
# ──────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(description="ReAct × REA × LLM4Decompile 五层逆向 Agent")
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    p.add_argument("--binary", help="目标二进制路径")
    p.add_argument("--asm", help="汇编文本文件")
    p.add_argument("--ghidra", help="Ghidra 伪代码文件")
    p.add_argument("--mode", choices=["end", "ref"], default="end")
    p.add_argument("--stage", choices=["decompile", "understand", "recreate"],
                   default="decompile", help="三阶段之一")
    p.add_argument("--keyword", help="Understand 阶段锚定关键词（如 'auth' / 'login'）")
    p.add_argument("--model-size", default="1.3b-v2",
                   help="模型别名(1.3b-v2/6.7b-v2/9b-v2/22b-v2/33b)、HF repo id 或本地目录")
    p.add_argument("--backend", choices=["transformers", "ollama"],
                   default="transformers")
    p.add_argument("--skip-rea", action="store_true", help="强制跳过 REA")
    p.add_argument("--output-dir", default="./react_decompile_out")
    # ── UI 逆向（路由到 Unlimited-SVG 胶水层）──
    p.add_argument("--ui", nargs="+", metavar="IMAGE",
                   help="UI 逆向：截图→可编辑 SVG→UI规格/基线（engine/unlimited_svg/ui_reverse.py）")
    p.add_argument("--ui-model", default=os.environ.get("UNLIMITED_SVG_MODEL", "baidu/Unlimited-SVG"),
                   help="Unlimited-SVG 权重：HF repo id 或本地离线目录")
    p.add_argument("--ui-backend", choices=["hf", "vllm"], default="hf")
    p.add_argument("--ui-server", default="http://127.0.0.1:10000/v1")
    p.add_argument("--ui-temperature", type=float, default=0.0)
    p.add_argument("--ui-from-svg-dir", help="跳过推理：复用该目录内 <stem>.svg")
    args = p.parse_args()

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    if args.ui:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "engine" / "unlimited_svg"))
        import ui_reverse
        argv = ["trace", *args.ui, "--out", str(out), "--backend", args.ui_backend,
                "--model", args.ui_model, "--server", args.ui_server,
                "--temperature", str(args.ui_temperature)]
        if args.ui_from_svg_dir:
            argv += ["--from-svg-dir", args.ui_from_svg_dir]
        sys.exit(ui_reverse.main(argv))

    # 引擎检测
    rea_bridge = None if args.skip_rea else REABridge(args.binary)
    engines = detect_engines(args.binary)
    if args.skip_rea:
        engines["rea_available"] = False

    print(f"[引擎] REA={'✅' if engines['rea_available'] else '❌'}  "
          f"LLM4Decompile=✅", file=sys.stderr)

    backend = LLM4DecompileBackend(backend=args.backend, model_size=args.model_size)
    agent = ReActDecompileAgent(backend, rea_bridge)

    result = agent.run(
        target=args.binary or args.asm or args.ghidra or "unknown",
        mode=args.mode,
        stage=args.stage,
        keyword=args.keyword,
        asm_text=Path(args.asm).read_text() if args.asm else None,
        ghidra_text=Path(args.ghidra).read_text() if args.ghidra else None,
        binary_path=args.binary,
    )

    # 交付物
    (out / "decompiled.c").write_text(result.candidate_c or "// (empty)")
    (out / "state.json").write_text(json.dumps(asdict(result), indent=2, ensure_ascii=False))

    print(f"\n{'='*60}")
    print(f"[完成] engine={result.engine} stage={result.stage} "
          f"compile={result.compile_ok} exec={result.exec_ok} "
          f"steps={result.iteration}")
    print(f"[输出] {out}/decompiled.c, {out}/state.json")


if __name__ == "__main__":
    main()
