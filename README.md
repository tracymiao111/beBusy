beBusy
=====

Make your terminal look extremely busy without doing anything. It prints realistic-looking logs for things like
`git clone`, `conda create`, `pip install`, downloads, model training, inference, tests, Docker pulls, etc. Nothing is
actually executed — it only prints.

Install (editable)
------------------

- With uv: `uv pip install -e .`
- With pip: `pip install -e .`

Usage
-----

- Run: `bebusy` or `beBusy`
- Examples:
  - `bebusy --scenario ml --duration 90`
  - `bebusy --scenario devops --speed 2.0`
  - `bebusy --scenario random --loop`
  - `bebusy --play custom.yml --density noisy --persona oncall`
  - `bebusy --scenario eda_asic --technode 7nm --corner func_ss_0p72v_125c`
  - `bebusy --scenario eda_openroad --technode sky130`
  - `bebusy --scenario eda_fpga`
  - `bebusy --scenario eda_formal --formal-depth 80 --solver z3`
  - `bebusy --scenario computer_arch`
  - `bebusy --scenario computer_arch --tui`  # requires a TTY
  - `bebusy --scenario ml --record demo.jsonl`  # record
  - `bebusy --replay demo.jsonl --replay-speed 2.0`  # replay faster
  - `bebusy --boss`  # quick green snapshot

Options
-------

- `--scenario {ml,devops,python,research,random}`: Choose a themed script.
- `--duration SECONDS`: Total run time; loops scenarios until elapsed.
- `--speed FLOAT`: Printing speed multiplier (default 1.0; higher is faster).
- `--seed INT`: Random seed for deterministic output.
- `--loop`: Keep running scenarios until interrupted.
- `--no-color`: Disable ANSI colors.
- `--density {quiet,normal,noisy}`: Adjusts durations and log cadence.
- `--persona {oncall,researcher,student,mlops,formal}`: Flavors side chatter.
- `--play FILE.(yml|yaml|json)`: Run a custom scenario file.
- `--technode TEXT`: EDA technode label (e.g., `sky130`, `7nm`).
- `--corner TEXT`: EDA timing corner label (e.g., `func_ss_0p72v_125c`).
- `--formal-depth INT`: Formal bound/k-depth for FV-themed steps (cosmetic).
- `--solver {z3,yices,boolector,cvc5}`: SMT solver name to display (cosmetic).
- `--tui`: Simple TUI (computer_arch) with timeline + occupancy meters. Press `q` to quit.
- `--record FILE.jsonl`: Record a transcript of all output and timing to JSONL.
- `--replay FILE.jsonl`: Replay a recorded transcript; combine with `--replay-speed`.
- `--replay-speed FLOAT`: Speed multiplier during replay (default 1.0).
- `--boss`: Print a boss-friendly green snapshot and exit.

Notes
-----

- Output is purely cosmetic and safe.
- Press Ctrl-C to stop; it exits cleanly.

Custom Scenarios (YAML)
-----------------------

Create `custom.yml`:

```
name: my-demo
density: noisy          # optional; overrides CLI
persona: oncall         # optional; overrides CLI
steps:
  - type: log
    text: "$ git clone https://github.com/example/project.git"
  - type: spinner
    label: "Solving environment"
    duration: 1.2
  - type: progress
    label: "Downloading weights"
    duration: 2.5
  - type: task
    name: pip_install
  - type: task
    name: nvidia_smi
  - type: sleep
    seconds: 0.5
  - type: log
    text: "All green. Proceeding to training."

EDA YAML Example
----------------

```
name: asic-signoff
steps:
  - type: task
    name: eda_rtl_lint
  - type: task
    name: eda_synth_asic
  - type: task
    name: eda_pr_asic
  - type: task
    name: eda_sta
  - type: task
    name: eda_pex
  - type: task
    name: eda_sta   # back-annotated
  - type: task
    name: eda_drc_lvs
  - type: task
    name: eda_lec

Formal Verification YAML Example
--------------------------------

```
name: formal-prove
steps:
  - type: task
    name: aiger_stats
  - type: task
    name: coi_reduce
  - type: task
    name: yosys_smtbmc
  - type: task
    name: sby_prove
  - type: task
    name: abc_prove
  - type: task
    name: ic3ref
  - type: task
    name: pono_prove
```
```
```

Run it: `bebusy --play custom.yml`
