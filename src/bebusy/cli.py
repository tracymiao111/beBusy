from __future__ import annotations

import argparse
import random
import shutil
import signal
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Iterable, Optional
import json

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None  # lazy optional


# Simple ANSI color helpers (can be disabled)
class Color:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def wrap(self, code: str, s: str) -> str:
        if not self.enabled:
            return s
        return f"\x1b[{code}m{s}\x1b[0m"

    def dim(self, s: str) -> str:
        return self.wrap("2", s)

    def green(self, s: str) -> str:
        return self.wrap("32", s)

    def yellow(self, s: str) -> str:
        return self.wrap("33", s)

    def blue(self, s: str) -> str:
        return self.wrap("34", s)

    def magenta(self, s: str) -> str:
        return self.wrap("35", s)

    def cyan(self, s: str) -> str:
        return self.wrap("36", s)

    def red(self, s: str) -> str:
        return self.wrap("31", s)


def term_width(default: int = 80) -> int:
    try:
        return shutil.get_terminal_size((default, 20)).columns
    except Exception:
        return default


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


class Printer:
    def __init__(self, *, speed: float, color: Color, density: str = "normal", technode: str = "sky130", corner: str = "func_ss_0p72v_125c", formal_depth: int = 50, solver: str = "z3") -> None:
        self.speed = max(0.05, speed)
        self.color = color
        self.density = density
        # density influences perceived duration of spinners/progress
        self._dur_scale = {"quiet": 0.7, "normal": 1.0, "noisy": 1.5}.get(density, 1.0)
        # EDA context hints
        self.technode = technode
        self.corner = corner
        # Formal knobs (cosmetic)
        self.formal_depth = formal_depth
        self.solver = solver
        # Generic per-run state (for IPC, rolling metrics, etc.)
        self.state: dict[str, object] = {}
        # Optional transcript recorder
        self.recorder: Optional[TranscriptRecorder] = None

    def pause(self, seconds: float) -> None:
        sleep_time = max(0.0, seconds) / self.speed
        if self.recorder:
            self.recorder.record("sleep", {"seconds": sleep_time})
        time.sleep(sleep_time)

    def log(self, text: str) -> None:
        if self.recorder:
            self.recorder.record("line", {"level": "log", "text": text})
        print(f"[{now_hms()}] {text}", flush=True)

    def info(self, text: str) -> None:
        if self.recorder:
            self.recorder.record("line", {"level": "info", "text": text})
        print(f"[{now_hms()}] {self.color.cyan(text)}", flush=True)

    def warn(self, text: str) -> None:
        if self.recorder:
            self.recorder.record("line", {"level": "warn", "text": text})
        print(f"[{now_hms()}] {self.color.yellow(text)}", flush=True)

    def ok(self, text: str) -> None:
        if self.recorder:
            self.recorder.record("line", {"level": "ok", "text": text})
        print(f"[{now_hms()}] {self.color.green(text)}", flush=True)

    def err(self, text: str) -> None:
        if self.recorder:
            self.recorder.record("line", {"level": "err", "text": text})
        print(f"[{now_hms()}] {self.color.red(text)}", flush=True)

    def transient(self, text: str) -> None:
        width = term_width()
        pad = max(0, width - len(text) - 1)
        if self.recorder:
            self.recorder.record("transient", {"text": text})
        sys.stdout.write("\r" + text + (" " * pad))
        sys.stdout.flush()

    def newline(self) -> None:
        if self.recorder:
            self.recorder.record("newline", {})
        sys.stdout.write("\n")
        sys.stdout.flush()

    def spinner(self, label: str, duration: float, *, frames: Optional[Iterable[str]] = None) -> None:
        frames = list(frames or "|/-\\")
        t_end = time.time() + max(0.05, duration * self._dur_scale) / self.speed
        i = 0
        while time.time() < t_end:
            frame = frames[i % len(frames)]
            self.transient(f"{self.color.dim(frame)} {label}")
            self.pause(0.08)
            i += 1
        self.transient(f"{self.color.green('✔')} {label}")
        self.newline()

    def progress(self, label: str, duration: float, *, width: int = 28) -> None:
        start = time.time()
        end = start + max(0.2, duration * self._dur_scale) / self.speed
        while True:
            now = time.time()
            if now >= end:
                pct = 1.0
            else:
                pct = (now - start) / max(0.001, (end - start))
            filled = int(pct * width)
            bar = "#" * filled + "-" * (width - filled)
            self.transient(f"{label} [{bar}] {int(pct * 100):3d}%")
            if pct >= 1.0:
                break
            self.pause(0.06)
        self.newline()


class TranscriptRecorder:
    def __init__(self, path: str) -> None:
        self.path = path
        self.start = time.time()
        # open file
        self._fh = open(self.path, "w", encoding="utf-8")

    def record(self, etype: str, data: dict) -> None:
        rec = {"t": time.time() - self.start, "type": etype}
        rec.update(data)
        try:
            self._fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._fh.flush()
        except Exception:
            pass

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass


def human_bytes(mb: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = mb * 1024 * 1024
    i = 0
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    if size >= 100:
        return f"{size:.0f} {units[i]}"
    return f"{size:.1f} {units[i]}"


def fake_git_clone(p: Printer, rnd: random.Random) -> None:
    repo = rnd.choice([
        "https://github.com/openai/whisper.git",
        "https://github.com/pytorch/vision.git",
        "https://github.com/huggingface/transformers.git",
        "https://github.com/tensorflow/models.git",
    ])
    name = repo.rsplit("/", 1)[-1].removesuffix(".git")
    p.log(f"Cloning into '{name}'...")
    p.pause(rnd.uniform(0.15, 0.5))
    objs = rnd.randint(500, 24000)
    p.log(f"remote: Enumerating objects: {objs}, done.")
    p.pause(rnd.uniform(0.2, 0.6))
    p.log("remote: Counting objects: 100% ({} / {}), done.".format(objs, objs))
    recv = 0
    total = rnd.randint(30, 500)
    for pct in range(0, 101, rnd.choice([1, 2, 5])):
        recv = int(total * pct / 100)
        size_mib = f"{rnd.randint(1, 6)}.{rnd.randint(0, 9)}"
        rate_mib = f"{rnd.randint(1, 20)}.{rnd.randint(0, 99):02d}"
        p.transient(
            f"Receiving objects: {pct:3d}% ({recv}/{total}), {size_mib} MiB | {rate_mib} MiB/s"
        )
        p.pause(rnd.uniform(0.01, 0.05))
    p.newline()
    p.log("Resolving deltas: 100% ({} / {}), done.".format(rnd.randint(100, 4000), rnd.randint(100, 4000)))


def fake_conda_create(p: Printer, rnd: random.Random) -> None:
    env = rnd.choice(["research", "ml", "dev", "prod"])
    p.log(f"conda create -y -n {env} python={rnd.choice(['3.10','3.11','3.12'])}")
    p.log("Collecting package metadata (current_repodata.json): done")
    p.spinner("Solving environment", rnd.uniform(0.8, 2.0))
    p.log("==> Package Plan <==")
    p.log("  environment location: /opt/miniconda3/envs/{}".format(env))
    p.progress("Preparing transaction", rnd.uniform(0.5, 1.2))
    p.ok("Executing transaction: done")
    p.ok(f"Activate: conda activate {env}")


def fake_pip_install(p: Printer, rnd: random.Random) -> None:
    pkgs = rnd.sample([
        "torch", "torchvision", "torchaudio", "transformers", "datasets", "scikit-learn", "opencv-python",
        "numpy", "pandas", "matplotlib", "rich", "tqdm", "Jinja2", "PyYAML",
    ], k=rnd.randint(5, 9))
    p.log("pip install " + " ".join(pkgs))
    for pkg in pkgs:
        ver = f"{rnd.randint(0, 2)}.{rnd.randint(0, 12)}.{rnd.randint(0, 9)}"
        size = rnd.uniform(0.3, 12.5)
        speed = rnd.uniform(2.0, 45.0)
        p.log(f"Collecting {pkg}")
        p.log(f"  Downloading {pkg}-{ver}.whl ({size:.1f} MB)")
        p.progress(f"  Downloading {pkg}", max(0.2, size / max(1.0, speed)))
    p.log("Installing collected packages: " + ", ".join(pkgs))
    p.spinner("Building wheels", rnd.uniform(0.5, 1.5))
    p.ok("Successfully installed " + " ".join(f"{x}-{rnd.randint(0,2)}.{rnd.randint(0,12)}.{rnd.randint(0,9)}" for x in pkgs))


def fake_download(p: Printer, rnd: random.Random) -> None:
    size_mb = rnd.uniform(50, 1200)
    url = rnd.choice([
        "https://dl.pytorch.org/models/resnet50-0676ba61.pth",
        "https://huggingface.co/t5-small/resolve/main/pytorch_model.bin",
        "https://storage.googleapis.com/imagenet/val-0001.tgz",
    ])
    p.log(f"curl -LO {url}")
    chunks = rnd.randint(30, 120)
    total = size_mb
    done = 0.0
    for i in range(chunks + 1):
        pct = int(i / chunks * 100)
        # Simulate vary speeds
        inc = total / chunks * rnd.uniform(0.8, 1.2)
        done = min(total, done + inc)
        eta = max(0.0, (total - done) / max(1e-3, rnd.uniform(5.0, 60.0)))
        barw = max(20, min(40, term_width() - 40))
        filled = int(pct / 100 * barw)
        bar = "=" * filled + " " * (barw - filled)
        self_rate = rnd.uniform(3.0, 120.0)
        p.transient(
            f"{pct:3d}% [{bar}] {done:6.1f}/{total:6.1f} MB {self_rate:5.1f} MB/s ETA {eta:4.0f}s"
        )
        p.pause(rnd.uniform(0.02, 0.08))
    p.newline()
    p.ok(f"Saved: {url.split('/')[-1]} ({size_mb:.1f} MB)")


def fake_train(p: Printer, rnd: random.Random) -> None:
    epochs = rnd.randint(5, 18)
    batch = rnd.choice([32, 64, 128, 256])
    p.log(f"python train.py --epochs {epochs} --batch-size {batch} --lr {rnd.choice([1e-3,5e-4,3e-4])}")
    for e in range(1, epochs + 1):
        steps = rnd.randint(40, 120)
        for s in range(steps + 1):
            pct = int(s / steps * 100)
            loss = rnd.uniform(0.4, 2.5) * (1.0 - s / max(1, steps))
            acc = rnd.uniform(60.0, 98.0) * (s / max(1, steps))
            barw = 20
            filled = int(pct / 100 * barw)
            bar = "█" * filled + "·" * (barw - filled)
            ips = rnd.uniform(250.0, 2400.0)
            self_line = (
                f"Epoch {e:02d}/{epochs:02d} [{bar}] {pct:3d}% loss={loss:.3f} acc={acc:5.2f}% {ips:6.1f} it/s"
            )
            p.transient(self_line)
            p.pause(rnd.uniform(0.01, 0.03))
        p.newline()
        p.log(
            f"val: epoch={e:02d} loss={rnd.uniform(0.02,0.3):.3f} acc={rnd.uniform(80,99.5):.2f}% f1={rnd.uniform(0.7,0.99):.3f}"
        )
    p.ok("Training complete. Checkpoints: runs/exp/latest.ckpt")


def fake_infer(p: Printer, rnd: random.Random) -> None:
    n = rnd.randint(200, 2000)
    p.log(f"python infer.py --input data/val --num-samples {n}")
    total = n
    for i in range(0, total + 1, max(1, total // 50)):
        pct = int(i / total * 100)
        barw = 30
        filled = int(pct / 100 * barw)
        bar = "#" * filled + "-" * (barw - filled)
        tps = rnd.uniform(80.0, 1200.0)
        p.transient(f"Inference [{bar}] {pct:3d}% throughput={tps:6.1f} samples/s")
        p.pause(rnd.uniform(0.01, 0.05))
    p.newline()
    p.ok("Wrote predictions: outputs/preds.jsonl")


def fake_pytest(p: Printer, rnd: random.Random) -> None:
    collected = rnd.randint(42, 512)
    p.log(f"pytest -q")
    p.log(f"collected {collected} items")
    line = ""
    for i in range(collected):
        line += rnd.choice([".", ".", ".", ".", "s", "s", "x"])  # mostly passes
        if len(line) >= 64:
            p.log(line)
            line = ""
        p.pause(rnd.uniform(0.002, 0.006))
    if line:
        p.log(line)
    p.ok(f"{collected - 2} passed, 2 skipped in {rnd.uniform(0.8, 12.5):.2f}s")


def fake_docker_pull(p: Printer, rnd: random.Random) -> None:
    image = rnd.choice([
        "python:3.11-slim", "pytorch/pytorch:2.3.0-cuda11.8-cudnn8-runtime", "nginx:1.27-alpine", "node:20-alpine",
    ])
    p.log(f"docker pull {image}")
    layers = rnd.randint(4, 12)
    for i in range(layers):
        hashid = "sha256:" + ''.join(rnd.choice("0123456789abcdef") for _ in range(12))
        size = rnd.uniform(1.2, 120.0)
        p.log(f"{hashid}: Pulling from {image}")
        p.progress("Downloading", rnd.uniform(0.2, 1.2))
        p.ok(f"{hashid}: Extracting {size:.1f}MB/ {size:.1f}MB")
    p.ok(f"Status: Downloaded newer image for {image}")


def fake_k8s_apply(p: Printer, rnd: random.Random) -> None:
    p.log("kubectl apply -f deploy.yaml")
    p.ok("namespace/prod configured")
    p.ok("deployment/web updated")
    p.ok("service/web unchanged")
    p.spinner("Waiting for rollout", rnd.uniform(0.8, 2.0))
    p.ok("deployment " + 'web' + " successfully rolled out")


def fake_latex_build(p: Printer, rnd: random.Random) -> None:
    p.log("latexmk -pdf paper.tex")
    for step in ["Running pdflatex", "Running bibtex", "Running pdflatex", "Running pdflatex"]:
        p.spinner(step, rnd.uniform(0.2, 0.8))
    p.ok("Output written on paper.pdf (12 pages)")


def fake_mypy(p: Printer, rnd: random.Random) -> None:
    p.log("mypy src/")
    p.ok("Success: no issues found in 37 source files")


def fake_ruff(p: Printer, rnd: random.Random) -> None:
    p.log("ruff check .")
    p.ok("All checks passed!")


def fake_nvidia_smi(p: Printer, rnd: random.Random) -> None:
    # Render a plausible nvidia-smi snapshot
    gpus = rnd.randint(1, 4)
    names = [
        "A100-SXM4-40GB",
        "A100-PCIE-80GB",
        "RTX 4090",
        "V100-SXM2-32GB",
        "L40",
    ]
    driver = f"{rnd.randint(520, 550)}.{rnd.randint(10, 99)}.{rnd.randint(1, 99)}"
    cuda = rnd.choice(["11.8", "12.0", "12.2", "12.4"])
    def line(s: str) -> None:
        p.log(p.color.dim(s))
    line("+-----------------------------------------------------------------------------+")


# ---------------- ML generators ----------------

def _choose_ml_mode(p: Printer, rnd: random.Random) -> str:
    mode = p.state.get("ml_mode")
    if isinstance(mode, str):
        return mode
    chosen = rnd.choice(["cv", "nlp", "asr"])  # default variety
    p.state["ml_mode"] = chosen
    return chosen


def fake_ml_dataset_summary(p: Printer, rnd: random.Random) -> None:
    mode = _choose_ml_mode(p, rnd)
    if mode == "cv":
        name = rnd.choice(["ImageNet-1k", "CIFAR-10", "COCO2017"])
        classes = {"ImageNet-1k": 1000, "CIFAR-10": 10, "COCO2017": 80}.get(name, rnd.randint(10, 1000))
        train = rnd.randint(5_000, 1_280_000)
        val = int(train * rnd.uniform(0.1, 0.2))
        size_gb = rnd.uniform(2.0, 180.0)
        shards = rnd.randint(4, 64)
        p.log(f"Dataset: {name} | classes={classes} train={train:,} val={val:,} shards={shards} size={size_gb:.1f}GB")
        p.spinner("Verifying checksums", rnd.uniform(0.3, 0.7))
        p.ok("Checksums: OK")
        p.log("Augmentations: randcrop, flip, color-jitter, mixup=0.2, cutmix=0.1")
    elif mode == "nlp":
        name = rnd.choice(["WMT14 en-de", "WikiText-103", "GLUE-MNLI"]) 
        tokens = rnd.uniform(1.0, 30.0)
        shards = rnd.randint(2, 32)
        p.log(f"Dataset: {name} | tokens={tokens:.1f}B shards={shards}")
        p.spinner("Building vocab and tokenizing", rnd.uniform(0.4, 0.9))
        p.ok("Cache: warmed")
    else:  # asr
        name = rnd.choice(["LibriSpeech", "TED-LIUM3", "AISHELL-1"])
        hours = rnd.uniform(100.0, 1200.0)
        p.log(f"Dataset: {name} | audio-hours={hours:.1f} cache=on wav2vec2-feature-cache")
        p.spinner("Extracting MFCC/FBANKs", rnd.uniform(0.4, 0.8))
        p.ok("Cache: warmed")
    p.log(f"DataLoader: workers={rnd.randint(4,16)} prefetch_factor={rnd.randint(2,6)} pinned_memory=True shuffle=True")


def fake_ml_model_summary(p: Printer, rnd: random.Random) -> None:
    mode = _choose_ml_mode(p, rnd)
    model = {"cv": ["ResNet50", "ViT-B/16", "ConvNeXt-T"], "nlp": ["BERT-base", "T5-small", "LLaMA-7B"], "asr": ["Conformer-S", "QuartzNet-15x5", "Wav2Vec2-base"]}[mode]
    m = rnd.choice(model)
    params_m = rnd.uniform(20, 8000) if "7B" in m else rnd.uniform(5, 600)
    flops_g = rnd.uniform(3.0, 650.0)
    frozen = rnd.randint(0, int(params_m * 1e6 * 0.1))
    p.log(f"Model: {m} | params={params_m:.1f}M FLOPs={flops_g:.1f}G/fwd frozen={frozen/1e6:.1f}M")
    p.log("Trainable modules: encoder, head | Frozen: batchnorm (eval), embeddings")


def fake_ml_torch_compile(p: Printer, rnd: random.Random) -> None:
    p.log("torch.compile(model, mode='max-autotune')")
    p.spinner("AOTAutograd partitioning", rnd.uniform(0.4, 0.8))
    p.log("captured graphs: fwd=3 bwd=2 | cudagraphs=on")
    p.warn("graph break: view-as-complex → fallback to eager")
    p.ok("compile: done")


def fake_ml_distributed_init(p: Printer, rnd: random.Random) -> None:
    world = rnd.choice([1, 2, 4, 8])
    nodes = max(1, world // rnd.choice([1, 2, 4]))
    backend = rnd.choice(["ddp", "fsdp", "deepspeed"]) if world > 1 else "single"
    if backend == "single":
        p.log("Single-GPU training | backend=none")
        return
    p.log(f"init_process_group backend=nccl world_size={world} nodes={nodes}")
    topo = rnd.choice(["ring", "tree", "nvls"]) 
    p.log(f"NCCL: all-reduce algo={topo} | mixed-NIC=False GDRCopy=True")
    if backend == "ddp":
        p.ok("DDP initialized | broadcast_buffers=False gradient_as_bucket_view=True find_unused_parameters=False")
    elif backend == "fsdp":
        stage = rnd.choice(["FULL_SHARD", "HYBRID_SHARD"]) 
        p.ok(f"FSDP initialized | sharding={stage} param_dtype=bf16 state_dict=LOCAL_STATE_DICT")
    else:
        stage = rnd.choice([1, 2, 3])
        ga = rnd.choice([1, 2, 4])
        p.ok(f"DeepSpeed initialized | ZeRO stage {stage} grad_accumulation={ga} offload={'cpu' if rnd.random()<0.3 else 'none'}")
    for r in range(world):
        used = rnd.uniform(3.5, 22.0)
        total = rnd.choice([24.0, 40.0, 80.0])
        p.log(f"rank {r}: GPU mem {used:.1f}/{total:.1f} GB | dataloader workers={rnd.randint(2,8)}")


def fake_ml_wandb(p: Printer, rnd: random.Random) -> None:
    runid = ''.join(rnd.choice('0123456789abcdef') for _ in range(8))
    url = f"https://wandb.ai/user/proj/runs/{runid}"
    p.log(f"wandb: init run={runid} mode=online url={url}")
    p.log("wandb: watching model gradients, log_freq=50 steps")


def fake_ml_checkpointing(p: Printer, rnd: random.Random) -> None:
    if rnd.random() < 0.4:
        ep = rnd.randint(1, 10)
        p.warn(f"Resumed from checkpoint: epoch {ep}, steps={rnd.randint(1000,10000)} optimizer/lr states restored")
    else:
        p.log("Starting fresh run (no checkpoint)")


def fake_ml_training(p: Printer, rnd: random.Random) -> None:
    mode = _choose_ml_mode(p, rnd)
    epochs = rnd.randint(6, 12)
    warmup = max(1, int(epochs * 0.15))
    base_lr = rnd.choice([1e-3, 5e-4, 3e-4])
    batch = rnd.choice([64, 128, 256])
    precision = rnd.choice(["fp16", "bf16", "fp32"]) 
    best = {"epoch": 0, "score": -1e9}
    p.log(f"Training: epochs={epochs} batch={batch} precision={precision} schedule=warmup+cosine base_lr={base_lr}")
    scaler = 1024.0
    for e in range(1, epochs + 1):
        # Learning rate (warmup → cosine)
        if e <= warmup:
            lr = base_lr * (e / warmup)
        else:
            import math
            t = (e - warmup) / max(1, epochs - warmup)
            lr = base_lr * (0.5 * (1 + math.cos(math.pi * t)))
        p.log(f"Epoch {e:02d}/{epochs:02d} lr={lr:.6f}")

        # Random resilience/drama events
        if rnd.random() < 0.1 and precision != "fp32":
            p.warn("GradScaler: found inf/nan! backing off and skipping step")
            scaler = max(1.0, scaler / 2)
            p.log(f"GradScaler: new scale={scaler:.1f}")
        if rnd.random() < 0.08:
            old = batch
            batch = max(16, batch // 2)
            p.err("CUDA OOM: reducing batch-size and enabling gradient checkpointing")
            p.ok(f"Resumed with batch {batch} (was {old}) | grad-checkpointing=on")
        if rnd.random() < 0.07:
            p.warn("DataLoader: worker died; restarting with pinned_memory=True readahead=8")

        # Per-epoch training progress
        steps = rnd.randint(80, 160)
        for s in range(steps + 1):
            pct = int(s / steps * 100)
            loss = 2.0 * (1.0 - s / max(1, steps)) + rnd.uniform(0.0, 0.2)
            acc = rnd.uniform(60.0, 98.0) * (s / max(1, steps)) if mode == "cv" else rnd.uniform(0.0, 100.0)
            ips = rnd.uniform(400.0, 2200.0)
            p.transient(
                f"Train [{pct:3d}%] loss={loss:.3f} acc={acc:5.2f}% lr={lr:.6f} {ips:6.1f} it/s"
            )
            p.pause(rnd.uniform(0.01, 0.03))
        p.newline()

        # Gradient stats
        if rnd.random() < 0.6:
            gnorm = rnd.uniform(0.5, 8.0)
            clip = rnd.choice([None, rnd.uniform(0.1, 1.0)])
            if clip and gnorm > clip:
                p.warn(f"grad_norm={gnorm:.2f} > clip={clip:.2f} → clipping applied")
            else:
                p.log(f"grad_norm={gnorm:.2f} (no clip)")

        # Validation snapshot
        if mode == "cv":
            top1 = rnd.uniform(70.0, 90.0) * (e / epochs) + rnd.uniform(0, 3)
            top5 = min(100.0, top1 + rnd.uniform(5, 20))
            p.log(f"val: top1={top1:.2f}% top5={top5:.2f}% mAP={rnd.uniform(0.30,0.85):.3f}")
            score = top1
        elif mode == "nlp":
            bleu = rnd.uniform(10.0, 35.0) * (e / epochs) + rnd.uniform(0, 2)
            ppl = rnd.uniform(15.0, 80.0) * (1 - e / epochs) + rnd.uniform(0, 3)
            p.log(f"val: BLEU={bleu:.2f} ROUGE-L={rnd.uniform(20.0,70.0):.2f} ppl={ppl:.2f}")
            score = bleu
        else:  # asr
            wer = rnd.uniform(20.0, 40.0) * (1 - e / epochs) + rnd.uniform(0, 2)
            cer = rnd.uniform(10.0, 30.0) * (1 - e / epochs) + rnd.uniform(0, 2)
            p.log(f"val: WER={wer:.2f}% CER={cer:.2f}%")
            score = -wer

        # Best checkpoint tagging
        if score > best["score"]:
            best.update({"epoch": e, "score": score})
            p.ok(f"New best at epoch {e}: score={score:.3f} → saved checkpoint best.ckpt")

        # W&B step metrics
        if rnd.random() < 0.7:
            p.log("wandb: step={} train/loss={:.3f} val/score={:.3f}".format(rnd.randint(100, 10000), score if mode != "asr" else -score))

    p.ok("Training complete.")


def fake_ml_profiler(p: Printer, rnd: random.Random) -> None:
    p.log("Profiler summary (CUDA):")
    p.log("  - matmul: 36% | batch_gemm: 18% | layernorm: 12% | softmax: 7% | dataloader (H2D): 9%")
    p.log("  - kernel launches: p95=1.2ms; occupancy=78% | SM efficiency=82%")


def fake_ml_confusion_pr(p: Printer, rnd: random.Random) -> None:
    mode = _choose_ml_mode(p, rnd)
    if mode == "cv":
        p.log("Confusion (top-5 classes):")
        classes = ["cat", "dog", "car", "plane", "bird"]
        for c in classes:
            p.log(f"  {c:<6} | TP={rnd.randint(300,1200):4d} FP={rnd.randint(10,120):3d} FN={rnd.randint(10,120):3d}")
        p.log("PR@{0.5,0.75,0.9}: 0.81 | 0.73 | 0.58")
    elif mode == "nlp":
        p.log("BLEU breakdown: 1-gram=0.76 2-gram=0.61 3-gram=0.48 4-gram=0.36")
        p.log("Length penalty=0.97 | distinct-n: d1=0.12 d2=0.35")
    else:
        p.log("ASR PR: recall@0.5=0.82 precision@0.5=0.80 | recall@0.9=0.61 precision@0.9=0.65")


def fake_ml_final_metrics(p: Printer, rnd: random.Random) -> None:
    mode = _choose_ml_mode(p, rnd)
    if mode == "cv":
        p.ok("Best checkpoint: epoch={} top1={:.2f}% top5={:.2f}%".format(rnd.randint(3,12), rnd.uniform(78.0, 92.0), rnd.uniform(86.0, 99.0)))
    elif mode == "nlp":
        p.ok("Best checkpoint: epoch={} BLEU={:.2f} ROUGE-L={:.2f}".format(rnd.randint(3,12), rnd.uniform(22.0, 38.0), rnd.uniform(40.0, 70.0)))
    else:
        p.ok("Best checkpoint: epoch={} WER={:.2f}% CER={:.2f}%".format(rnd.randint(3,12), rnd.uniform(9.0, 19.0), rnd.uniform(4.0, 12.0)))
    line(f"| NVIDIA-SMI {driver}    Driver Version: {driver}    CUDA Version: {cuda:<5}          |")
    line("|-------------------------------+----------------------+----------------------|")
    line("| GPU  Name        Persistence-M| Bus-Id        Disp.A | Volatile Uncorr. ECC |")
    line("| Fan  Temp  Perf  Pwr:Usage/Cap|         Memory-Usage | GPU-Util  Compute M. |")
    line("|                               |                      |               MIG M. |")
    line("|===============================+======================+======================|")
    for i in range(gpus):
        name = rnd.choice(names)
        bus = f"00000000:{rnd.randint(1, 98):02d}:{rnd.randint(0, 7)}0.0"
        fan = f"{rnd.randint(10, 45):>3d}%"
        temp = f"{rnd.randint(35, 78):>3d}C"
        perf = rnd.choice(["P0", "P2", "P3", "P5"]).ljust(3)
        pwr = f"{rnd.randint(70, 300):>3d}W / {rnd.choice([300, 350, 400])}W"
        used = rnd.randint(2000, 35000)
        total = rnd.choice([16384, 24576, 32768, 40960, 81920])
        util = f"{rnd.randint(5, 98):>3d}%"
        line(f"| {i:>3d}  {name:<16}      On   | {bus} Off |                    0 |")
        line(f"| {fan}  {temp}  {perf}  {pwr:<15}|  {used:>5}MiB / {total:>6}MiB |    {util}      Default |")
        line("|                               |                      |                  N/A |")
        if i != gpus - 1:
            line("+-------------------------------+----------------------+----------------------+")
    line("+-------------------------------+----------------------+----------------------+")
    line("| Processes:                                                                  |")
    line("|  GPU   GI   CI        PID   Type   Process name                  GPU Memory |")
    line("|        ID   ID                                                   Usage      |")
    line("|=============================================================================|")
    procs = rnd.randint(2, 6)
    for _ in range(procs):
        gpu = rnd.randint(0, max(0, gpus - 1))
        pid = rnd.randint(1000, 99999)
        name = rnd.choice(["python train.py", "python", "python infer.py", "ray::worker", "jupyter-notebook"])[:28]
        mem = rnd.randint(500, 18000)
        line(f"|   {gpu:>2d}   N/A  N/A    {pid:>6d}      C   {name:<28}  {mem:>6d}MiB |")
    line("+-----------------------------------------------------------------------------+")


TaskFunc = Callable[[Printer, random.Random], None]


@dataclass
class Scenario:
    name: str
    steps: list[TaskFunc]


def scenarios() -> dict[str, Scenario]:
    return {
        "ml": Scenario(
            name="ml",
            steps=[
                fake_git_clone,
                fake_conda_create,
                fake_pip_install,
                fake_download,
                fake_nvidia_smi,
                fake_ml_dataset_summary,
                fake_ml_model_summary,
                fake_ml_torch_compile,
                fake_ml_distributed_init,
                fake_ml_wandb,
                fake_ml_checkpointing,
                fake_ml_training,
                fake_ml_profiler,
                fake_ml_confusion_pr,
                fake_ml_final_metrics,
            ],
        ),
        "devops": Scenario(
            name="devops",
            steps=[fake_docker_pull, fake_k8s_apply, fake_git_clone, fake_pytest],
        ),
        "python": Scenario(
            name="python",
            steps=[fake_git_clone, fake_pip_install, fake_pytest, fake_mypy, fake_ruff],
        ),
        "research": Scenario(
            name="research",
            steps=[fake_git_clone, fake_latex_build, fake_download, fake_pytest],
        ),
        "eda_asic": Scenario(
            name="eda_asic",
            steps=[
                fake_eda_rtl_lint,
                fake_eda_synth_asic,
                fake_eda_pr_asic,
                fake_eda_sta,
                fake_eda_pex,
                fake_eda_sta,  # back-annotated
                fake_eda_drc_lvs,
                fake_eda_lec,
            ],
        ),
        "eda_fpga": Scenario(
            name="eda_fpga",
            steps=[fake_eda_fpga_flow],
        ),
        "eda_openroad": Scenario(
            name="eda_openroad",
            steps=[fake_eda_synth_open, fake_eda_pr_open, fake_eda_sta, fake_eda_drc_lvs],
        ),
        "eda_formal": Scenario(
            name="eda_formal",
            steps=[
                fake_aiger_stats,
                fake_coi_reduce,
                fake_yosys_smtbmc,
                fake_sby_prove,
                fake_abc_prove,
                fake_ic3ref,
                fake_pono_prove,
                fake_cex_sim,
            ],
        ),
        "eda_formal_open": Scenario(
            name="eda_formal_open",
            steps=[fake_aiger_stats, fake_yosys_smtbmc, fake_sby_prove, fake_pono_prove],
        ),
        "computer_arch": Scenario(
            name="computer_arch",
            steps=[
                fake_arch_riscv_trace,
                fake_arch_ooo_snapshot,
                fake_arch_vector_burst,
                fake_arch_cache_stats,
                fake_arch_bp_stats,
                fake_arch_perf_summary,
            ],
        ),
    }


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bebusy", description="Make your terminal look very busy.")
    parser.add_argument("--scenario", choices=["ml", "devops", "python", "research", "eda_asic", "eda_fpga", "eda_openroad", "eda_formal", "eda_formal_open", "computer_arch", "random"], default="random")
    parser.add_argument("--duration", type=int, default=0, help="Total duration (seconds). 0 = run once")
    parser.add_argument("--speed", type=float, default=1.0, help="Printing speed multiplier (>1 is faster)")
    parser.add_argument("--seed", type=int, default=None, help="Random seed for reproducibility")
    parser.add_argument("--loop", action="store_true", help="Loop scenarios until interrupted")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    parser.add_argument("--density", choices=["quiet", "normal", "noisy"], default="normal", help="Adjust durations/log cadence")
    parser.add_argument("--persona", choices=["oncall", "researcher", "student", "mlops", "formal"], default=None, help="Flavor the chatter")
    parser.add_argument("--play", type=str, default=None, help="Play a custom scenario file (yml|yaml|json)")
    parser.add_argument("--technode", type=str, default="sky130", help="EDA technode label (e.g., sky130, 7nm)")
    parser.add_argument("--corner", type=str, default="func_ss_0p72v_125c", help="Timing corner label (e.g., func_ss_0p72v_125c)")
    parser.add_argument("--formal-depth", type=int, default=50, help="Formal bound/k-depth (cosmetic)")
    parser.add_argument("--solver", choices=["z3", "yices", "boolector", "cvc5"], default="z3", help="SMT solver label (cosmetic)")
    parser.add_argument("--tui", action="store_true", help="Run a simple TUI (computer_arch only)")
    parser.add_argument("--record", type=str, default=None, help="Record a transcript (JSONL) of the session")
    parser.add_argument("--replay", type=str, default=None, help="Replay a recorded transcript (JSONL)")
    parser.add_argument("--replay-speed", type=float, default=1.0, help="Speed multiplier during replay")
    parser.add_argument("--boss", action="store_true", help="Show a quick boss-friendly snapshot and exit")
    return parser.parse_args(argv)


def run_scenario(name: str, p: Printer, rnd: random.Random, persona: Optional[str] = None) -> None:
    sc = scenarios()[name]
    p.info(f"==> Scenario: {sc.name}")
    persona_preamble(p, rnd, persona)
    for step in sc.steps:
        try:
            step(p, rnd)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # cosmetic: pretend intermittent non-fatal errors
            p.warn(f"Recovered from transient issue: {e}")
            p.spinner("Retrying", rnd.uniform(0.2, 0.6))


def persona_preamble(p: Printer, rnd: random.Random, persona: Optional[str]) -> None:
    if not persona:
        return
    if persona == "oncall":
        p.warn("PagerDuty: elevated error rates in api-gateway")
        p.spinner("Mitigating", rnd.uniform(0.4, 1.0))
    elif persona == "researcher":
        p.info("Setting up experiment tracker (wandb)...")
        p.spinner("Syncing metrics", rnd.uniform(0.3, 0.8))
    elif persona == "student":
        p.info("Opening notebook and compiling report...")
        p.spinner("nbconvert", rnd.uniform(0.3, 0.6))
    elif persona == "mlops":
        p.info("Validating data contracts against latest schema...")
        p.spinner("Checking feature store", rnd.uniform(0.4, 0.9))
    elif persona == "formal":
        p.info("Loading properties and building miter...")
        p.spinner("Enabling PDR and k-induction", rnd.uniform(0.4, 0.9))


# ---------------- EDA generators ----------------

def fake_eda_rtl_lint(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["SpyGlass", "Verilator", "AscentLint"])  # cosmetic only
    p.log(f"$ {tool.lower()} lint -top top.sv")
    p.spinner("Parsing RTL", rnd.uniform(0.2, 0.6))
    p.spinner("Analyzing coding style", rnd.uniform(0.3, 0.7))
    errs = 0
    warns = rnd.randint(5, 48)
    p.ok(f"{tool} Lint summary: errors={errs}, warnings={warns}")


def fake_eda_synth_asic(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["Design Compiler", "Genus", "Yosys"])  # presentation only
    p.log(f"$ synth -tool {tool} -top top -lib {p.technode}")
    p.spinner("Reading libraries", rnd.uniform(0.3, 0.8))
    p.spinner("Elaborating design", rnd.uniform(0.4, 1.0))
    p.spinner("Mapping & optimize", rnd.uniform(0.6, 1.3))
    cells = rnd.randint(50_000, 2_000_000)
    nets = int(cells * rnd.uniform(1.2, 2.5))
    area = rnd.uniform(0.8, 25.0)
    freq = rnd.uniform(400, 1200)
    p.ok(f"Synth complete: cells={cells:,} nets={nets:,} area={area:.3f} mm^2 Fmax~{freq:.0f} MHz")


def fake_eda_pr_asic(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["Innovus", "ICC2", "OpenROAD"])  # name only
    p.log(f"$ place_route -tool {tool} -top top -node {p.technode}")
    p.spinner("Floorplan & power planning", rnd.uniform(0.5, 1.2))
    p.progress("Global placement", rnd.uniform(0.6, 1.3))
    hpwl = rnd.uniform(12.0, 180.0)
    p.log(f"hpwl={hpwl:.1f}e6 um")
    p.progress("Clock tree synthesis", rnd.uniform(0.6, 1.2))
    skew = rnd.uniform(18, 120)
    p.log(f"clk skew p95={skew:.1f} ps")
    p.progress("Detail route", rnd.uniform(0.8, 1.8))
    of = rnd.uniform(0.0, 12.0)
    shorts = rnd.randint(0, 42)
    spacing = rnd.randint(3, 180)
    p.log(f"route overflow={of:.1f}% drc: shorts={shorts} spacing={spacing}")
    p.ok("Route_opt complete; fixing antenna and vias")


def fake_eda_sta(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["PrimeTime", "Tempus", "OpenSTA"])  # for display
    view = p.corner
    wns = rnd.uniform(-0.25, 0.12)
    tns = wns * rnd.uniform(20, 200)
    whs = rnd.uniform(-0.10, 0.10)
    p.log(f"$ report_timing -tool {tool} -view {view}")
    p.log(f"WNS={wns:+.3f}ns TNS={tns:+.3f}ns WHS={whs:+.3f}ns paths={rnd.randint(12,64)}")
    # Print a couple of worst paths
    for i in range(2):
        delay = rnd.uniform(0.4, 1.8)
        slack = rnd.uniform(-0.18, 0.10)
        levels = rnd.randint(8, 26)
        p.log(f"  path[{i}] group=clk0 delay={delay:.3f}ns levels={levels} slack={slack:+.3f}ns")
    if wns < 0:
        p.warn("Violation detected; try repair_timing and buffer insertion")


def fake_eda_pex(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["StarRC", "Quantus", "OpenRCX"])  # just a label
    p.log(f"$ extract_parasitics -tool {tool} -top top")
    p.spinner("Coupling & RC solve", rnd.uniform(0.8, 1.6))
    spef_mb = rnd.uniform(25.0, 480.0)
    p.ok(f"SPEF: out/top.spef ({spef_mb:.1f} MB)")
    sdf_mb = rnd.uniform(1.8, 30.0)
    p.ok(f"SDF: out/top.sdf ({sdf_mb:.1f} MB)")


def fake_eda_drc_lvs(p: Printer, rnd: random.Random) -> None:
    drc_tool = rnd.choice(["Calibre", "ICV", "Magic"])  # presentation
    lvs_tool = rnd.choice(["Calibre", "Netgen", "Pegasus"])  # cosmetic
    p.log(f"$ drc -tool {drc_tool} -gds out/top.gds -rule {p.technode}")
    p.spinner("Checking widths/spacings", rnd.uniform(0.6, 1.0))
    min_w = rnd.randint(0, 15)
    spacing = rnd.randint(0, 20)
    density = rnd.randint(0, 8)
    antenna = rnd.randint(0, 4)
    total = min_w + spacing + density + antenna
    p.log(f"DRC: MIN_WIDTH={min_w} SPACING={spacing} DENSITY={density} ANTENNA={antenna} total={total}")
    if total == 0:
        p.ok("DRC clean")
    else:
        p.warn("Auto-fix applied; remaining 0")
    p.log(f"$ lvs -tool {lvs_tool} -layout out/top.gds -schematic netlist.v")
    p.spinner("Net/device compare", rnd.uniform(0.6, 1.0))
    p.ok("LVS matched: devices=1,203,442 nets=980,113 mismatches=0")


def fake_eda_lec(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["Formality", "Conformal"])  # label
    points = rnd.randint(100_000, 1_500_000)
    unmapped = rnd.randint(0, 20)
    p.log(f"$ lec -tool {tool} -golden rtl.v -revised netlist.v")
    p.spinner("Equivalence checking", rnd.uniform(0.8, 1.6))
    p.ok(f"LEC: points={points:,} non-equivalent=0 unmapped={unmapped} PASS")


def fake_eda_fpga_flow(p: Printer, rnd: random.Random) -> None:
    tool = rnd.choice(["Vivado", "Quartus"])  # display only
    p.log(f"$ {tool.lower()} -mode batch -source impl.tcl")
    p.spinner("Synthesis", rnd.uniform(0.6, 1.2))
    p.spinner("Implementation", rnd.uniform(0.8, 1.6))
    seeds = rnd.randint(3, 6)
    p.info(f"Timing across {seeds} seeds")
    best_wns = -1.0
    for s in range(seeds):
        wns = rnd.uniform(-0.20, 0.10)
        tns = wns * rnd.uniform(5, 120)
        p.log(f"  seed={s:02d} WNS={wns:+.3f}ns TNS={tns:+.3f}ns")
        best_wns = max(best_wns, wns)
    lut = rnd.randint(20_000, 300_000)
    ff = rnd.randint(25_000, 600_000)
    bram = rnd.randint(20, 800)
    dsp = rnd.randint(10, 1200)
    p.log(f"Utilization: LUT={lut:,} FF={ff:,} BRAM={bram} DSP={dsp}")
    if best_wns < 0:
        p.warn("Failed timing; adding pipeline registers and re-run")
    p.ok("Bitstream: build/top.bit")


def fake_eda_synth_open(p: Printer, rnd: random.Random) -> None:
    p.log("$ yosys -p 'read_verilog *.v; synth -top top; stat'")
    p.spinner("Running ABC mapping", rnd.uniform(0.5, 1.0))
    cells = rnd.randint(40_000, 500_000)
    p.ok(f"Yosys stat: {cells:,} cells mapped")


def fake_eda_pr_open(p: Printer, rnd: random.Random) -> None:
    p.log("$ openroad -exit flow.tcl")
    p.progress("Global placement", rnd.uniform(0.6, 1.2))
    p.progress("CTS", rnd.uniform(0.5, 1.0))
    p.progress("Global routing", rnd.uniform(0.4, 0.9))
    p.progress("Detail routing", rnd.uniform(0.8, 1.6))
    p.log(f"GRT overflow={rnd.uniform(0.0, 9.5):.1f}% DRC route={rnd.randint(0, 120)}")
    p.ok("Write DEF/GDS to out/")


# ---------------- Formal generators ----------------

def fake_aiger_stats(p: Printer, rnd: random.Random) -> None:
    fname = rnd.choice(["top.aig", "miter.aig", "design.aag"])
    p.log(f"$ aiger-stats {fname}")
    inputs = rnd.randint(50, 5000)
    latches = rnd.randint(0, 15000)
    ands = rnd.randint(1000, 120000)
    outputs = rnd.randint(1, 64)
    p.ok(f"AIG: inputs={inputs} latches={latches} ands={ands} outputs={outputs}")


def fake_coi_reduce(p: Printer, rnd: random.Random) -> None:
    before = rnd.randint(5_000, 120_000)
    after = int(before * rnd.uniform(0.15, 0.75))
    p.log("$ abc -c 'read miter.aig; strash; cone -R; write miter_coi.aig'")
    p.ok(f"COI: nodes {before} -> {after} (-{100*(1 - after/max(1,before)):.1f}%)")


def fake_yosys_smtbmc(p: Printer, rnd: random.Random) -> None:
    depth = p.formal_depth
    solver = p.solver
    p.log(f"$ yosys-smtbmc -t 60 -i -s {solver} -depth {depth} top.sv")
    p.spinner("Elaborating with Yosys", rnd.uniform(0.4, 0.9))
    p.progress("Base case (BMC)", rnd.uniform(0.8, 1.6))
    p.progress("Induction step", rnd.uniform(0.6, 1.2))
    res = rnd.choice(["PASSED", "FAILED", "UNKNOWN", "PASSED"])  # bias to pass
    if res == "FAILED":
        p.err("ASSERTION FAIL at depth {}".format(rnd.randint(2, depth)))
        p.log("Counterexample trace dumped: engine_0/trace.vcd")
    elif res == "PASSED":
        p.ok("All asserted properties hold")
    else:
        p.warn("Bound reached without proof")


def fake_sby_prove(p: Printer, rnd: random.Random) -> None:
    solver = p.solver
    p.log("$ sby -f prove.sby")
    p.log("engine_0: smtbmc {}".format(solver))
    p.spinner("SBY: basecase", rnd.uniform(0.5, 1.0))
    p.spinner("SBY: induction", rnd.uniform(0.5, 1.0))
    res = rnd.choice(["PASS", "FAIL", "UNKNOWN", "PASS"])  # bias to pass
    if res == "FAIL":
        p.err("SBY: FAIL (see engine_0/logfile.txt)")
        p.log("CEX written to engine_0/trace.vcd")
    elif res == "PASS":
        p.ok("SBY: PASS")
    else:
        p.warn("SBY: UNKNOWN (timeout)")


def fake_abc_prove(p: Printer, rnd: random.Random) -> None:
    p.log("$ abc -c 'read miter_coi.aig; pdr; dprove'")
    frames = rnd.randint(5, 40)
    for k in range(frames):
        p.transient(f"PDR: pushing frame {k}")
        p.pause(rnd.uniform(0.02, 0.06))
    p.newline()
    outcome = rnd.choice(["SAFE", "UNSAFE", "INCONCLUSIVE", "SAFE"])  # bias to safe
    if outcome == "UNSAFE":
        p.err("ABC: property violated; cex size {}".format(rnd.randint(10, 120)))
    elif outcome == "SAFE":
        p.ok("ABC: proved safe (inductive)!")
    else:
        p.warn("ABC: inconclusive; try more frames")


def fake_ic3ref(p: Printer, rnd: random.Random) -> None:
    kmax = p.formal_depth
    p.log(f"$ ic3ref -aig miter_coi.aig -max_frames {kmax}")
    k = rnd.randint(int(kmax*0.3), kmax)
    for i in range(0, k, max(1, k // 20)):
        p.transient(f"IC3: frame {i} blocking clauses {rnd.randint(1,40)}")
        p.pause(rnd.uniform(0.02, 0.05))
    p.newline()
    res = rnd.choice(["SAFE", "UNSAFE", "INCOMPLETE", "SAFE"])  # bias to safe
    if res == "UNSAFE":
        p.err("IC3: counterexample found at depth {}".format(rnd.randint(2, k)))
    elif res == "SAFE":
        p.ok("IC3: invariant found; property holds")
    else:
        p.warn("IC3: search incomplete; increase max_frames")


def fake_pono_prove(p: Printer, rnd: random.Random) -> None:
    engine = rnd.choice(["bmc", "ic3ia", "pdr", "kind"])  # display only
    p.log(f"$ pono --engine {engine} --prop 0 -k {p.formal_depth} model.smt2")
    p.progress(f"Pono[{engine}]", rnd.uniform(0.6, 1.4))
    res = rnd.choice(["SAFE", "UNSAFE", "UNKNOWN", "SAFE"])  # bias to safe
    if res == "UNSAFE":
        p.err("Pono: property violated; cex dumped to pono_cex.vcd")
    elif res == "SAFE":
        p.ok("Pono: proved safe")
    else:
        p.warn("Pono: unknown; try switching engine")


def fake_cex_sim(p: Printer, rnd: random.Random) -> None:
    # Only run sometimes to avoid always showing failures
    if rnd.random() < 0.4:
        steps = rnd.randint(8, 40)
        p.log(f"$ sim_cex --vcd pono_cex.vcd --steps {steps}")
        for t in range(steps):
            p.transient(f"Sim t={t:03d} input=0x{rnd.randint(0,255):02x} state=0x{rnd.randint(0,65535):04x}")
            p.pause(rnd.uniform(0.01, 0.03))
        p.newline()
        p.err("Mismatch: assert p0 failed at t={} (see wave dump)".format(rnd.randint(1, steps)))


# ---------------- Computer Architecture generators ----------------

_RV_REGS = [f"x{i}" for i in range(32)]
_RV_OPS = [
    "add", "sub", "and", "or", "xor", "sll", "srl", "sra",
    "addi", "andi", "ori", "xori",
    "mul", "mulh", "mulhu", "mulhsu", "div", "divu", "rem", "remu",
    "lb", "lh", "lw", "ld", "sb", "sh", "sw", "sd",
    "beq", "bne", "blt", "bge", "bltu", "bgeu",
    "jal", "jalr",
]


def _rv_insn(rnd: random.Random) -> str:
    op = rnd.choice(_RV_OPS)
    r = lambda: rnd.choice(_RV_REGS)
    imm = lambda bits=12: rnd.randint(-2 ** (bits - 1), 2 ** (bits - 1) - 1)
    off = lambda: rnd.choice([4, 8, 12, 16, 32, 64])
    if op in {"add", "sub", "and", "or", "xor", "sll", "srl", "sra", "mul", "mulh", "mulhu", "mulhsu", "div", "divu", "rem", "remu"}:
        return f"{op} {r()},{r()},{r()}"
    if op in {"addi", "andi", "ori", "xori"}:
        return f"{op} {r()},{r()},{imm()}"
    if op in {"lb", "lh", "lw", "ld"}:
        return f"{op} {r()},{off()}({r()})"
    if op in {"sb", "sh", "sw", "sd"}:
        return f"{op} {r()},{off()}({r()})"
    if op in {"beq", "bne", "blt", "bge", "bltu", "bgeu"}:
        return f"{op} {r()},{r()},{imm(13)}"
    if op == "jal":
        return f"jal {r()},{imm(20)}"
    if op == "jalr":
        return f"jalr {r()},{imm()},{r()}"
    return "nop"


def fake_arch_riscv_trace(p: Printer, rnd: random.Random) -> None:
    p.log("$ arch: rv64gc, pipeline=inorder5")
    cycles = rnd.randint(40, 90)
    p.info(f"Simulating {cycles} cycles (readable pacing)")
    pc = 0x80000000 + rnd.randint(0, 0x1000)
    for i in range(cycles):
        # make up five stage contents
        if_insn = _rv_insn(rnd)
        id_insn = _rv_insn(rnd)
        ex_insn = _rv_insn(rnd)
        mem_insn = _rv_insn(rnd)
        wb_insn = _rv_insn(rnd)
        p.log(
            f"Cycle {i:05d} | IF: {if_insn:<24} | ID: {id_insn:<24} | EX: {ex_insn:<24} | MEM: {mem_insn:<24} | WB: {wb_insn:<24}"
        )
        # occasional events
        r = rnd.random()
        if r < 0.06:
            reg = rnd.randint(0, 31)
            p.warn(f"Stall: RAW hazard (x{reg}) — inserted bubble")
        elif r < 0.09:
            flush = rnd.randint(4, 16)
            p.warn(f"Branch mispred @0x{pc:08x}: flush {flush} insns; BTB update")
        elif r < 0.11:
            p.info("DTLB miss: 4K page walk; resumed")
        pc += 4
        # Slow the per-cycle printing; scale with density
        base = rnd.uniform(0.06, 0.12) * getattr(p, "_dur_scale", 1.0)
        p.pause(base)


def fake_arch_cache_stats(p: Printer, rnd: random.Random) -> None:
    l1i = rnd.uniform(0.1, 1.5)
    l1d = rnd.uniform(1.0, 6.0)
    l2 = rnd.uniform(0.2, 1.2)
    llc = rnd.uniform(0.05, 0.6)
    mlp = rnd.uniform(1.2, 3.2)
    mshr_used = rnd.randint(2, 10)
    mshr_total = rnd.choice([12, 16, 24])
    bw = rnd.uniform(8.0, 45.0)
    p.log(
        f"Caches: L1I {l1i:.1f}% L1D {l1d:.1f}% L2 {l2:.1f}% LLC {llc:.1f}% | MLP={mlp:.1f} | MSHR={mshr_used}/{mshr_total} | BW={bw:.1f} GB/s"
    )


def fake_arch_bp_stats(p: Printer, rnd: random.Random) -> None:
    mpki = rnd.uniform(0.5, 3.5)
    mis = rnd.uniform(0.5, 2.0)
    btb = rnd.uniform(94.0, 99.5)
    ras = rnd.uniform(96.0, 99.9)
    pf_cov = rnd.uniform(50.0, 85.0)
    pf_acc = rnd.uniform(60.0, 95.0)
    pf_late = rnd.uniform(2.0, 12.0)
    p.log(
        f"Branch: TAGE MPKI={mpki:.1f} mispred={mis:.1f}% | BTB hit={btb:.1f}% RAS hit={ras:.1f}% | Prefetch cov={pf_cov:.0f}% acc={pf_acc:.0f}% late={pf_late:.0f}%"
    )


def fake_arch_perf_summary(p: Printer, rnd: random.Random) -> None:
    cycles = rnd.uniform(0.8, 3.2) * 1e9
    insns = cycles * rnd.uniform(1.0, 3.8)
    ipc = insns / cycles
    branches = insns * rnd.uniform(0.08, 0.18)
    br_miss = branches * rnd.uniform(0.005, 0.02)
    p.ok(
        f"perf stat: cycles={cycles/1e9:.2f}e9, insns={insns/1e9:.2f}e9, IPC={ipc:.2f}, branches={branches/1e9:.2f}e9, br-misses={(br_miss/branches)*100:.2f}%"
    )


def fake_arch_ooo_snapshot(p: Printer, rnd: random.Random) -> None:
    # Print a small stream of OOO core occupancy snapshots with rolling IPC
    ipc_avg = float(p.state.get("arch_ipc_avg", rnd.uniform(1.5, 3.5)))  # seed
    rob_cap = rnd.choice([160, 192, 224, 256])
    iq_cap = rnd.choice([48, 64, 72])
    rs_int_cap, rs_fp_cap = rnd.choice([(32, 24), (36, 24), (40, 28)])
    lq_cap, sq_cap = rnd.choice([(16, 16), (20, 16), (24, 24)])
    snaps = rnd.randint(6, 12)
    for _ in range(snaps):
        rob_occ = rnd.randint(int(rob_cap * 0.3), rob_cap)
        iq_occ = rnd.randint(int(iq_cap * 0.3), iq_cap)
        rs_i_occ = rnd.randint(int(rs_int_cap * 0.3), rs_int_cap)
        rs_f_occ = rnd.randint(int(rs_fp_cap * 0.2), rs_fp_cap)
        lq = rnd.randint(int(lq_cap * 0.1), lq_cap)
        sq = rnd.randint(int(sq_cap * 0.1), sq_cap)
        commit = rnd.randint(0, 6)
        # Smooth IPC toward new observation (exponential smoothing)
        obs = commit + rnd.uniform(-0.3, 0.5)
        ipc_avg = max(0.1, 0.8 * ipc_avg + 0.2 * obs)
        p.log(
            f"ROB {rob_occ}/{rob_cap} | RS int {rs_i_occ}/{rs_int_cap} fp {rs_f_occ}/{rs_fp_cap} | IQ {iq_occ}/{iq_cap} | LSQ L{lq}/S{sq} | commit={commit} | IPC={ipc_avg:.2f}"
        )
        p.pause(rnd.uniform(0.08, 0.18) * getattr(p, "_dur_scale", 1.0))
    p.state["arch_ipc_avg"] = ipc_avg


def fake_arch_vector_burst(p: Printer, rnd: random.Random) -> None:
    # Emit a burst of vector config and operations
    sew = rnd.choice([8, 16, 32, 64])
    lmul = rnd.choice(["mf8", "mf4", "mf2", "m1", "m2", "m4", "m8"])
    ta = rnd.choice(["ta", "tu"])  # tail agnostic/undisturbed
    ma = rnd.choice(["ma", "mu"])  # mask agnostic/undisturbed
    p.log(f"vsetvli x0,x0,e{sew},{lmul},{ta},{ma}")
    burst = rnd.randint(10, 24)
    vops = [
        "vadd.vv", "vsub.vv", "vmul.vv", "vwmul.vx", "vfmacc.vf", "vfmadd.vv",
        "vand.vv", "vor.vv", "vxor.vv", "vslide1up.vx", "vmerge.vvm",
        "vle.v", "vse.v", "vlse.v", "vsse.v",
    ]
    for _ in range(burst):
        op = rnd.choice(vops)
        if op.endswith(".vv"):
            p.log(f"{op} v{rnd.randint(1,31)},v{rnd.randint(1,31)},v{rnd.randint(1,31)}")
        elif op.endswith(".vx"):
            p.log(f"{op} v{rnd.randint(1,31)},v{rnd.randint(1,31)},x{rnd.randint(1,31)}")
        elif op.endswith(".vf"):
            p.log(f"{op} v{rnd.randint(1,31)},f{rnd.randint(0,31)}")
        elif op.startswith("vl") or op.startswith("vs"):
            p.log(f"{op} v{rnd.randint(1,31)},(x{rnd.randint(1,31)})")
        else:
            p.log(f"{op} v{rnd.randint(1,31)},v{rnd.randint(1,31)},v{rnd.randint(1,31)}")
        p.pause(rnd.uniform(0.02, 0.06) * getattr(p, "_dur_scale", 1.0))



def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    rnd = random.Random(args.seed)
    color = Color(enabled=not args.no_color and sys.stdout.isatty())
    p = Printer(speed=args.speed, color=color, density=args.density, technode=args.technode, corner=args.corner, formal_depth=args.formal_depth, solver=args.solver)

    def on_sigint(_sig, _frm) -> None:
        p.newline()
        p.warn("Interrupted. beBusy exiting.")
        sys.exit(130)

    signal.signal(signal.SIGINT, on_sigint)

    names = list(scenarios().keys())
    start = datetime.now()
    deadline: Optional[datetime] = None
    if args.duration and args.duration > 0:
        deadline = start + timedelta(seconds=args.duration)

    def pick_scenario() -> str:
        if args.scenario == "random":
            return rnd.choice(names)
        return args.scenario

    # Optional transcript recorder
    if args.record:
        p.recorder = TranscriptRecorder(args.record)

    try:
        if args.replay:
            run_replay(args.replay, p, speed=args.replay_speed)
        elif args.boss:
            show_boss_snapshot(p)
        elif args.play:
            if not run_yaml_script(args.play, p, rnd, default_persona=args.persona, default_density=args.density, deadline=deadline, loop=args.loop):
                return 2
        elif args.tui and args.scenario == "computer_arch":
            if not sys.stdout.isatty():
                p.warn("TUI requires a TTY; falling back to non-TUI")
                run_scenario("computer_arch", p, rnd, persona=args.persona)
            else:
                run_arch_tui(p, rnd, deadline=deadline)
        else:
            while True:
                run_scenario(pick_scenario(), p, rnd, persona=args.persona)
                if not args.loop and not deadline:
                    break
                if deadline and datetime.now() >= deadline:
                    break
    except KeyboardInterrupt:
        p.warn("Interrupted. beBusy exiting.")
        return 130
    finally:
        if p.recorder:
            p.recorder.close()

    p.ok("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# -------- YAML-driven scenarios --------

def run_yaml_script(
    path: str,
    p: Printer,
    rnd: random.Random,
    *,
    default_persona: Optional[str],
    default_density: str,
    deadline: Optional[datetime],
    loop: bool,
) -> bool:
    data: Optional[dict]
    if path.lower().endswith((".yaml", ".yml")):
        if yaml is None:
            p.err("PyYAML not installed. Install with: pip install PyYAML")
            return False
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    elif path.lower().endswith(".json"):
        import json

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        p.err("Unsupported file type; use .yml, .yaml, or .json")
        return False

    if not isinstance(data, dict):
        p.err("Invalid scenario file: expected mapping at top-level")
        return False

    name = data.get("name", "custom")
    density = data.get("density", default_density)
    persona = data.get("persona", default_persona)

    # update printer density scaling on the fly
    p.density = density
    p._dur_scale = {"quiet": 0.7, "normal": 1.0, "noisy": 1.5}.get(density, 1.0)

    steps = data.get("steps", [])
    if not isinstance(steps, list):
        p.err("Invalid scenario file: 'steps' must be a list")
        return False

    def run_once() -> None:
        p.info(f"==> Scenario: {name}")
        persona_preamble(p, rnd, persona)
        for i, spec in enumerate(steps):
            try:
                run_yaml_step(spec, p, rnd)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                p.warn(f"Step {i} recovered from transient issue: {e}")
                p.spinner("Retrying", rnd.uniform(0.2, 0.6))

    if deadline or loop:
        while True:
            run_once()
            if not loop and not deadline:
                break
            if deadline and datetime.now() >= deadline:
                break
    else:
        run_once()

    return True


def run_yaml_step(spec: dict, p: Printer, rnd: random.Random) -> None:
    if not isinstance(spec, dict):
        raise ValueError("step must be a mapping")
    t = spec.get("type")
    if t == "log":
        text = spec.get("text", "")
        p.log(text)
    elif t == "spinner":
        label = spec.get("label", "Working")
        duration = float(spec.get("duration", 1.0))
        p.spinner(label, duration)
    elif t == "progress":
        label = spec.get("label", "Progress")
        duration = float(spec.get("duration", 1.0))
        p.progress(label, duration)
    elif t == "sleep":
        seconds = float(spec.get("seconds", 0.2))
        p.pause(seconds)
    elif t == "task":
        name = spec.get("name", "")
        task = BUILTIN_TASKS.get(name)
        if not task:
            raise ValueError(f"unknown task: {name}")
        task(p, rnd)
    elif t == "nvidia_smi":
        fake_nvidia_smi(p, rnd)
    else:
        raise ValueError(f"unknown step type: {t}")


BUILTIN_TASKS: dict[str, TaskFunc] = {
    "git_clone": fake_git_clone,
    "conda_create": fake_conda_create,
    "pip_install": fake_pip_install,
    "download": fake_download,
    "train": fake_train,
    "infer": fake_infer,
    "pytest": fake_pytest,
    "docker_pull": fake_docker_pull,
    "k8s_apply": fake_k8s_apply,
    "latex_build": fake_latex_build,
    "mypy": fake_mypy,
    "ruff": fake_ruff,
    "nvidia_smi": fake_nvidia_smi,
    # ML tasks
    "ml_dataset_summary": fake_ml_dataset_summary,
    "ml_model_summary": fake_ml_model_summary,
    "ml_torch_compile": fake_ml_torch_compile,
    "ml_distributed_init": fake_ml_distributed_init,
    "ml_wandb": fake_ml_wandb,
    "ml_checkpointing": fake_ml_checkpointing,
    "ml_training": fake_ml_training,
    "ml_profiler": fake_ml_profiler,
    "ml_confusion_pr": fake_ml_confusion_pr,
    "ml_final_metrics": fake_ml_final_metrics,
    # EDA tasks
    "eda_rtl_lint": fake_eda_rtl_lint,
    "eda_synth_asic": fake_eda_synth_asic,
    "eda_pr_asic": fake_eda_pr_asic,
    "eda_sta": fake_eda_sta,
    "eda_pex": fake_eda_pex,
    "eda_drc_lvs": fake_eda_drc_lvs,
    "eda_lec": fake_eda_lec,
    "eda_fpga_flow": fake_eda_fpga_flow,
    "eda_synth_open": fake_eda_synth_open,
    "eda_pr_open": fake_eda_pr_open,
    # Formal FV tasks
    "aiger_stats": fake_aiger_stats,
    "coi_reduce": fake_coi_reduce,
    "yosys_smtbmc": fake_yosys_smtbmc,
    "sby_prove": fake_sby_prove,
    "abc_prove": fake_abc_prove,
    "ic3ref": fake_ic3ref,
    "pono_prove": fake_pono_prove,
    "cex_sim": fake_cex_sim,
    # Computer Architecture tasks
    "arch_riscv_trace": fake_arch_riscv_trace,
    "arch_cache_stats": fake_arch_cache_stats,
    "arch_bp_stats": fake_arch_bp_stats,
    "arch_perf_summary": fake_arch_perf_summary,
    "arch_ooo_snapshot": fake_arch_ooo_snapshot,
    "arch_vector_burst": fake_arch_vector_burst,
}


def run_replay(path: str, p: Printer, *, speed: float = 1.0) -> None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    evt = json.loads(line)
                except Exception:
                    continue
                et = evt.get("type")
                if et == "sleep":
                    sec = float(evt.get("seconds", 0.0))
                    time.sleep(max(0.0, sec) / max(0.1, speed))
                elif et == "line":
                    level = evt.get("level", "log")
                    text = evt.get("text", "")
                    if level == "info":
                        p.info(text)
                    elif level == "warn":
                        p.warn(text)
                    elif level == "ok":
                        p.ok(text)
                    elif level == "err":
                        p.err(text)
                    else:
                        p.log(text)
                elif et == "transient":
                    p.transient(evt.get("text", ""))
                elif et == "newline":
                    p.newline()
                else:
                    # ignore unknown events
                    pass
    except FileNotFoundError:
        p.err(f"Transcript not found: {path}")


def show_boss_snapshot(p: Printer) -> None:
    p.info("== Boss Snapshot ==")
    p.ok("Build: 98% • Tests: 512/512 passing • Coverage: 96.3%")
    p.ok("CI: pipeline green • Lint/Mypy: clean • Docs: up-to-date")
    p.ok("GPU: util 82% • mem 12.3/24.0 GB • temps 69C • NCCL healthy")
    p.ok("ML: epoch=12/12 • val metric best=+92.1% • checkpoint saved")
    p.ok("EDA: WNS=+0.022ns TNS=+6.31ns • DRC/LVS: clean • LEC: PASS")
    p.ok("Formal: properties SAFE (k=64) • no CEX • proofs cached")
    p.ok("Arch: IPC=3.42 • ROB 171/192 • MLP=2.1 • BW=24.7 GB/s")


# -------- TUI for computer_arch --------

def run_arch_tui(p: Printer, rnd: random.Random, *, deadline: Optional[datetime]) -> None:
    try:
        import curses  # stdlib
    except Exception as e:  # pragma: no cover
        p.err(f"curses not available: {e}")
        run_scenario("computer_arch", p, rnd)
        return

    # Shared state inside curses closure
    lines: list[str] = []
    ipc_avg = float(p.state.get("arch_ipc_avg", rnd.uniform(1.5, 3.0)))

    def draw(stdscr):
        nonlocal ipc_avg
        curses.curs_set(0)
        stdscr.nodelay(True)
        start_time = time.time()
        boss = False

        def until_reached() -> bool:
            if deadline is None:
                return False
            return datetime.now() >= deadline

        cycle = 0
        while True:
            ch = stdscr.getch()
            if ch in (ord('q'), ord('Q')):
                break
            if ch in (ord('b'), ord('B')):
                boss = not boss

            # Recompute size each loop to handle resizes
            height, width = stdscr.getmaxyx()

            if boss:
                stdscr.erase()
                stdscr.addstr(0, 0, "beBusy TUI — Boss View (q=quit, b=back)"[: max(0, width - 1)])
                stdscr.hline(1, 0, ord('-'), max(1, width))
                lines_boss = [
                    "Build: 98% | Tests: 512/512 passing | Coverage: 96.3%",
                    "CI: pipeline green | Lint/Mypy: clean | Docs: up-to-date",
                    "GPU: util 82% | mem 12.3/24.0 GB | temps 69C | NCCL healthy",
                    "ML: epoch=12/12 | best=+92.1% | checkpoint saved",
                    "EDA: WNS=+0.022ns | TNS=+6.31ns | DRC/LVS clean | LEC PASS",
                    "Formal: SAFE (k=64) | no CEX | proofs cached",
                    "Arch: IPC 3.42 | ROB 171/192 | MLP 2.1 | BW 24.7 GB/s",
                ]
                for i, ln in enumerate(lines_boss):
                    if 3 + i < height:
                        stdscr.addstr(3 + i, 0, ln[: max(0, width - 1)])
                stdscr.refresh()
                time.sleep(0.05)
                if until_reached():
                    break
                continue

            # Generate one pipeline line
            if_insn, id_insn, ex_insn, mem_insn, wb_insn = (_rv_insn(rnd) for _ in range(5))
            line = f"Cyc {cycle:05d} | IF:{if_insn:<18} ID:{id_insn:<18} EX:{ex_insn:<18} MEM:{mem_insn:<18} WB:{wb_insn:<18}"
            lines.append(line[: max(0, width - 1)])
            max_lines = max(1, height - 10)
            lines[:] = lines[-max_lines:]
            cycle += 1

            # Update OOO-ish snapshot numbers
            rob_cap = 192
            rob_occ = rnd.randint(rob_cap // 3, rob_cap)
            iq_occ, iq_cap = rnd.randint(18, 48), 48
            rs_i_occ, rs_i_cap = rnd.randint(12, 32), 32
            rs_f_occ, rs_f_cap = rnd.randint(8, 24), 24
            lq, sq = rnd.randint(4, 16), rnd.randint(4, 16)
            commit = rnd.randint(0, 6)
            obs = commit + rnd.uniform(-0.2, 0.4)
            ipc_avg = max(0.1, 0.85 * ipc_avg + 0.15 * obs)

            # Clear and render
            stdscr.erase()
            stdscr.addstr(0, 0, "beBusy TUI — computer_arch (q=quit)"[: max(0, width - 1)])
            stdscr.hline(1, 0, ord('-'), max(1, width))

            # Timeline pane
            stdscr.addstr(2, 0, "Timeline (in-order 5-stage):"[: max(0, width - 1)])
            for i, l in enumerate(lines):
                row = 3 + i
                if row >= height:
                    break
                stdscr.addstr(row, 0, l[: max(0, width - 1)])

            # Occupancy pane
            base = 3 + len(lines) + 1
            if base < height:
                stdscr.hline(base, 0, ord('-'), max(1, width))
            if base + 1 < height:
                stdscr.addstr(base + 1, 0, "OOO snapshot: ROB/RS/IQ/LSQ and IPC"[: max(0, width - 1)])

            def bar(label: str, occ: int, cap: int, row: int):
                if row >= height:
                    return
                bw = max(10, min(40, width - 28))
                filled = int(bw * min(1.0, occ / max(1, cap)))
                stdscr.addstr(row, 0, f"{label:<14} {occ:>3}/{cap:<3}"[: max(0, width - 1)])
                if 20 < width:
                    stdscr.addstr(row, 20, ("[" + ("#" * filled) + ("-" * (bw - filled)) + "]")[: max(0, width - 21)])

            bar("ROB", rob_occ, rob_cap, base + 2)
            bar("RS(int)", rs_i_occ, rs_i_cap, base + 3)
            bar("RS(fp)", rs_f_occ, rs_f_cap, base + 4)
            bar("IQ", iq_occ, iq_cap, base + 5)
            if base + 6 < height:
                stdscr.addstr(base + 6, 0, f"LSQ: L={lq} S={sq}  commit={commit}/cycle  IPC(avg)={ipc_avg:.2f}"[: max(0, width - 1)])

            stdscr.refresh()

            if until_reached():
                break

            # Pace
            time.sleep(max(0.02, 0.08 * getattr(p, "_dur_scale", 1.0)) / max(0.2, p.speed))

    curses.wrapper(draw)
    p.state["arch_ipc_avg"] = ipc_avg
