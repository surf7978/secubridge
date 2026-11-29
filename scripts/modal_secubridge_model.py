"""Prepare and verify the private SecuBridge generation model on Modal."""

import json
import os
from pathlib import Path
import subprocess
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

import modal


ROOT = Path(__file__).resolve().parents[1]
MODEL = "Qwen/Qwen3-8B"
REVISION = "b968826d9c46dd6066d109eabc6255188de91218"
MODEL_PATH = "/model-cache/qwen3-8b"
PORT = 8000
app = modal.App("secubridge-model")
weights = modal.Volume.from_name("secubridge-model-weights", create_if_missing=True)
kernel_cache = modal.Volume.from_name("secubridge-inference-kernels", create_if_missing=True)
KERNEL_CACHE_MOUNT = "/inference-kernels"
KERNEL_CACHE_ROOT = KERNEL_CACHE_MOUNT + "/qwen3-8b-vllm-0.21-cuda-12.9"
NATIVE_SAMPLER = {"VLLM_USE_FLASHINFER_SAMPLER": "0"}
source = ROOT / "scripts/modal_secubridge_model.py"

download_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("huggingface-hub>=1,<2")
    .workdir("/app")
    .env({"PYTHONPATH": "/app"})
    .add_local_file(source, "/app/scripts/modal_secubridge_model.py")
)
gpu_runtime = (
    modal.Image.from_registry("nvidia/cuda:12.9.0-devel-ubuntu22.04", add_python="3.12")
    .entrypoint([])
    .uv_pip_install("vllm==0.21.0", "transformers==5.8.1")
    .workdir("/app")
    .env({"PYTHONPATH": "/app", "HF_HUB_OFFLINE": "1"})
)
gpu_image = gpu_runtime.add_local_file(source, "/app/scripts/modal_secubridge_model.py")


@app.function(image=download_image, cpu=2, memory=3072, timeout=600,
              volumes={"/model-cache": weights}, include_source=False)
def download_weights() -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id=MODEL,
        revision=REVISION,
        local_dir=MODEL_PATH,
        allow_patterns=["*.json", "*.jinja", "*.safetensors", "merges.txt"],
    )
    weights.commit()


def start_server(host: str, *, cache_root: Path | None = None):
    env = None
    if cache_root is not None:
        cache_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        env = {
            **os.environ,
            "VLLM_CACHE_ROOT": str(cache_root / "vllm"),
            "TRITON_CACHE_DIR": str(cache_root / "triton"),
            "FLASHINFER_WORKSPACE_BASE": str(cache_root),
        }
    return subprocess.Popen([
        "vllm", "serve", MODEL_PATH, "--served-model-name", MODEL,
        "--host", host, "--port", str(PORT), "--dtype", "bfloat16",
        "--max-model-len", "8192", "--max-num-seqs", "1", "--enforce-eager",
        "--no-enable-flashinfer-autotune",
        "--enable-auto-tool-choice", "--tool-call-parser", "hermes",
        "--uvicorn-log-level", "warning",
    ], env=env)


def probe_model(*, cache_root: Path | None = None) -> dict:
    started = time.monotonic()
    server = start_server("127.0.0.1", cache_root=cache_root)
    base = f"http://127.0.0.1:{PORT}"
    try:
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline and server.poll() is None:
            try:
                with urlopen(f"{base}/health", timeout=5):
                    break
            except URLError:
                time.sleep(2)
        else:
            raise RuntimeError("QWEN_SERVER_START_FAILED")

        ready = time.monotonic()
        payload = {
            "model": MODEL,
            "messages": [{"role": "user", "content": (
                "제공된 근거가 없으면 status는 no_result, "
                "reason은 근거가 부족하다는 한국어 문장으로 응답하세요. 제공된 근거: 없음."
            )}],
            "temperature": 0,
            "max_tokens": 96,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "review_status",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "status": {"enum": ["no_result", "draft"]},
                            "reason": {"type": "string"},
                        },
                        "required": ["status", "reason"],
                        "additionalProperties": False,
                    },
                },
            },
        }
        request = Request(f"{base}/v1/chat/completions", json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=45) as response:
            result = json.load(response)
        answer = json.loads(result["choices"][0]["message"]["content"])
        if answer["status"] != "no_result" or not answer["reason"].strip():
            raise RuntimeError("QWEN_STRUCTURED_RESULT_INVALID")
        return {
            "model": result["model"], "status": answer["status"], "reason": answer["reason"],
            "server_ready_seconds": round(ready - started, 2),
            "structured_call_seconds": round(time.monotonic() - ready, 2),
        }
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


@app.function(image=gpu_image, gpu="L4", cpu=2, memory=8192, timeout=420,
              min_containers=0, max_containers=1, scaledown_window=5,
              volumes={"/model-cache": weights}, include_source=False)
def check_model() -> dict:
    result = probe_model()
    print("MODEL_SMOKE_RESULT", json.dumps(result, ensure_ascii=False), flush=True)
    return result


@app.function(image=gpu_image, gpu="A10", cpu=2, memory=8192, timeout=420,
              max_containers=2, single_use_containers=True,
              volumes={"/model-cache": weights, KERNEL_CACHE_MOUNT: kernel_cache},
              include_source=False)
def check_cold_boot(cache_namespace: str | None = None) -> dict:
    cache_root = Path(KERNEL_CACHE_ROOT) / cache_namespace if cache_namespace else None
    before = sum(path.is_file() for path in cache_root.rglob("*")) if cache_root else 0
    result = probe_model(cache_root=cache_root)
    after = sum(path.is_file() for path in cache_root.rglob("*")) if cache_root else 0
    if cache_root:
        kernel_cache.commit()
    return {**result, "cache_before": before, "cache_after": after}


@app.local_entrypoint()
def compare_kernel_cache(namespace: str, gpu: str = "A10", repeats: int = 2):
    case = check_cold_boot.with_options(gpu=gpu)
    baseline = case.spawn()
    seeded = case.remote(namespace)
    print("COLD_BOOT_BASELINE", gpu, baseline.get(), flush=True)
    print("COLD_BOOT_SEED", gpu, seeded, flush=True)
    for _ in range(repeats):
        print("COLD_BOOT_REUSE", gpu, case.remote(namespace), flush=True)


@app.local_entrypoint()
def check_native_sampler():
    l4 = check_cold_boot.with_options(gpu="L4", env=NATIVE_SAMPLER).spawn()
    a10 = check_cold_boot.with_options(gpu="A10", env=NATIVE_SAMPLER).spawn()
    print("COLD_BOOT_NATIVE", "A10", a10.get(), flush=True)
    print("COLD_BOOT_NATIVE", "L4", l4.get(), flush=True)


@app.local_entrypoint()
def smoke():
    download_weights.remote()
    print(check_model.remote())


@app.function(image=gpu_image, gpu=["L4", "A10"], cpu=2, memory=8192, timeout=420,
              min_containers=0, max_containers=1, scaledown_window=90,
              volumes={"/model-cache": weights}, env=NATIVE_SAMPLER, include_source=False)
@modal.web_server(PORT, label="secubridge-qwen", requires_proxy_auth=True, startup_timeout=300)
def inference():
    start_server("0.0.0.0")
