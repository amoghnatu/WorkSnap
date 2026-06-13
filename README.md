# WorkSnap

**Fully local, private, automatic multi-monitor screenshot capture + intelligent daily work analysis.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

- Captures screenshots of **all your monitors** on a configurable interval (default: every 2 minutes).
- Filenames: `monitor-N_YYYY-MM-DD_HH-MM-SS.png` (N = 1 for primary, etc.).
- Every day around 6 PM local time (and on-demand), it analyzes the day's screenshots locally and produces a **thorough, intelligent Markdown report** in `reports/`.
- **Zero data leaves your machine** — everything (capture, OCR, LLM analysis) runs locally via EasyOCR + Ollama.
- Simple CLI to enable/disable, start/stop the background capturer, run tests, and generate reports manually.
- Built for Windows (pwsh friendly).

## Quick Start (One-Time Setup)

The recommended way to install WorkSnap is to run the single idempotent setup script. It works whether this is your first time or you are re-installing/repairing.

### PowerShell (Primary)

```pwsh
git clone https://github.com/yourusername/worksnap.git
cd worksnap
.\setup.ps1
```

### Batch Fallback (double-click friendly)

```cmd
git clone https://github.com/yourusername/worksnap.git
cd worksnap
setup.bat
```

`setup.ps1` (and `setup.bat`) will:
- Create a local `.venv` if one doesn't exist
- Install the package in editable mode
- Download EasyOCR models (one-time ~100-300 MB download)
- Optionally create Windows Scheduled Tasks so the tool only runs during work hours (starts at 9:00 AM, stops ~6:05 PM) with **no visible windows**

The script is fully **idempotent** — run it again anytime and it will only do what is necessary.

After the script finishes, activate the environment in new terminals:

```pwsh
.\.venv\Scripts\Activate.ps1

worksnap status
worksnap enable
```

If you chose to create scheduled tasks during setup, the background capturer will start and stop automatically. Everything runs silently.

**Internet is only required the very first time** (for model downloads). After that the tool works 100% offline.

**Size note:** Analysis features require EasyOCR + PyTorch (~1 GB+). Pure capture is much lighter.

## (Optional) Better Reports with Ollama

For significantly smarter analysis, install [Ollama](https://ollama.com) and pull a model:

```pwsh
ollama pull llama3.2
```

For vision understanding of actual screenshots (highly recommended for design, UI, charts, slides, etc.):

```pwsh
ollama pull llava          # or moondream / llava-phi3 for lighter models
worksnap config set use_vision true
```

See the Configuration section for `use_gpu` (defaults to on) and `use_vision`.

Screenshots will appear under `screenshots/YYYY-MM-DD/`.

Reports will appear under `reports/YYYY-MM-DD.md` (or named after the folder when using `--folder`).

## CLI Commands

| Command                              | Description |
|--------------------------------------|-------------|
| `worksnap enable`                    | Enable capturing & scheduled analysis. |
| `worksnap disable`                   | Disable (stops future captures/analysis). |
| `worksnap start`                     | Launch the background capturer (if enabled). |
| `worksnap stop`                      | Stop the background runner. |
| `worksnap status`                    | Show state, runner health, config, monitors, etc. |
| `worksnap test`                      | Capture every 30s for 10 min + (by default) generate a report for the test data. Use `--no-report` for pure capture. |
| `worksnap report`                    | Generate report for today (or `--date`). |
| `worksnap report --folder PATH`      | Generate report from any pre-existing folder of screenshots. Strict format validation — fails fast if naming is wrong. |
| `worksnap config`                    | List all settings. |
| `worksnap config get KEY`            | Show one setting (e.g. `ollama_model`). |
| `worksnap config set KEY VALUE`      | Change a setting. |
| `worksnap setup`                     | Idempotent setup / repair command (install + models). Usually not needed after initial `setup.ps1`. |
| `worksnap download-models`           | Download (or repair) EasyOCR models only. |

All commands are local and safe to re-run.

## Exhaustive Usage Examples

### Basic Daily Workflow

```pwsh
# One-time (or repair) setup
.\setup.ps1

# In every new terminal
.\.venv\Scripts\Activate.ps1

worksnap enable
worksnap start
worksnap status

# ... do your work ...

worksnap stop
```

### Configuration Examples

```pwsh
worksnap config                              # show everything
worksnap config get ollama_model
worksnap config set ollama_model llama3.2
worksnap config set use_vision true
worksnap config set use_gpu true             # default - uses GPU for OCR when available
worksnap config set screenshot_interval_minutes 3
worksnap config set retention_days 14
worksnap config set analysis_hour 17         # run analysis at 5 PM instead of 6 PM
```

### Report Generation Examples

```pwsh
# Today's report (normally triggered automatically ~6 PM)
worksnap report

# Specific past day
worksnap report --date 2026-06-10

# From a test capture folder (very useful for validation)
worksnap report --folder .\screenshots\test-2026-06-11_11-56-50

# Force overwrite an existing report
worksnap report --folder .\screenshots\2026-06-11 --force

# Faster (coarser sampling) report
worksnap report --fast
```

### Test Capture Examples

```pwsh
# Default 10-minute test with automatic report
worksnap test

# Pure capture, no analysis
worksnap test --no-report

# Custom test (5 minutes, every 15 seconds)
worksnap test --duration 300 --interval 15 --no-report
```

### Work-Hour Automation

During `setup.ps1` you can choose to create two daily tasks:

- `WorkSnap-Capture-Start` — 9:00 AM (launches background runner)
- `WorkSnap-Capture-Stop`  — 6:05 PM (stops the runner)

You can also create them manually (see the "Work-Hour Only Operation" section).

### GPU & Vision

```pwsh
# Check current behavior
worksnap config get use_gpu
worksnap config get use_vision

# Enable vision (you must also have a vision model pulled in Ollama)
worksnap config set use_vision true

# Force CPU-only mode (e.g. to save GPU memory)
worksnap config set use_gpu false
```

When `use_vision=true`, selected screenshots are sent as local file paths to your local Ollama vision model. This gives dramatically better understanding of visual content.

## How the Daily Analysis Works (Thorough & Intelligent)

The analysis runs at ~6 PM (inside the background runner) or on-demand via `worksnap report` / `worksnap report --folder`.

Process:
1. Loads screenshots for the target day (or the folder you specified).
2. **Strict validation** for `--folder`: Files must follow the exact naming `monitor-N_YYYY-MM-DD_HH-MM-SS.png`. Bad format → immediate error, no OCR performed.
3. **Deduplication** using perceptual hashing — long periods of identical screens are collapsed.
4. Runs **EasyOCR** (local) on the remaining representative images.
5. Builds a timestamped activity log.
6. **LLM phase** (if Ollama is available):
   - Sends condensed OCR text + (if `use_vision=true`) a handful of actual screenshots to your local Ollama model.
   - Produces a high-quality narrative report.
7. Graceful fallback to rich heuristics if Ollama is not reachable.
8. Writes the report and (optionally) cleans old raw screenshots according to `retention_days`.

**Vision mode (`use_vision=true`)**: When enabled (and you have a vision model like `llava` pulled), actual screenshots are passed to Ollama. This gives the model direct visual understanding of layouts, diagrams, UI state, etc. **Nothing leaves your device** — images are read locally by your running Ollama process on `localhost`.

See Configuration below for `use_gpu` (defaults to true — offloads OCR from CPU when a compatible GPU + CUDA torch is present) and `use_vision`.

## Configuration

Settings live in `config.json` (created on first run).

Edit via CLI (recommended) or by hand:

```pwsh
worksnap config get ollama_model
worksnap config set use_vision true
worksnap config set use_gpu true          # default; set false to force CPU-only OCR
worksnap config set screenshot_interval_minutes 3
```

Important settings:
- `ollama_model`: Model to use for intelligent reports (default: `llama3.2`)
- `use_vision`: Send a few actual screenshots to a vision-capable Ollama model (e.g. `llava`). Dramatically improves understanding of visual content. Requires compatible model + more VRAM.
- `use_gpu`: Automatically use GPU for EasyOCR when `torch.cuda.is_available()` is true (greatly reduces CPU usage and speeds up OCR). Set to `false` to force CPU.
- `analysis_hour`, `retention_days`, `ocr_languages`, sampling settings, etc.

The runner and report commands re-read the config.

## Work-Hour Only Operation (Recommended)

By default the background capturer can run whenever you start it. For privacy and to avoid 24/7 operation, we strongly recommend running it only during work hours (e.g. 9 AM – 6 PM).

### Easiest Method
Let `setup.ps1` create the tasks for you (it will ask during the one-time setup).

### Manual Creation Example

```pwsh
$pythonw = ".\.venv\Scripts\pythonw.exe"
$workDir = (Get-Location).Path

# Start at 9:00 AM
$actionStart = New-ScheduledTaskAction -Execute $pythonw `
    -Argument "-m worksnap.cli start" -WorkingDirectory $workDir

$triggerStart = New-ScheduledTaskTrigger -Daily -At 9:00am
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -RunLevel Highest -LogonType Interactive

Register-ScheduledTask -TaskName "WorkSnap-Capture-Start" `
    -Action $actionStart -Trigger $triggerStart -Principal $principal `
    -Description "Start WorkSnap background capture at 9:00 AM (no window)."

# Stop at 6:05 PM (slight buffer for the 6 PM analysis)
$actionStop = New-ScheduledTaskAction -Execute $pythonw `
    -Argument "-m worksnap.cli stop" -WorkingDirectory $workDir

$triggerStop = New-ScheduledTaskTrigger -Daily -At 6:05pm

Register-ScheduledTask -TaskName "WorkSnap-Capture-Stop" `
    -Action $actionStop -Trigger $triggerStop -Principal $principal `
    -Description "Stop WorkSnap background capture after 6 PM."
```

**Important**:
- Always use `pythonw.exe` (not `python.exe`) so no console window appears.
- The tasks are configured to run **only when you are logged on** (required to capture your actual desktop).
- The runner will respect your `enabled` state from `worksnap enable` / `disable`.

You can manually trigger the tasks from Task Scheduler for testing.

## Privacy & Local-Only Guarantee

- **Everything stays on your device.** After the one-time model download there are zero network calls except to your local Ollama instance (`127.0.0.1:11434`) when you opt into LLM analysis.
- Screenshots are written only to the local `screenshots/` folder.
- OCR (EasyOCR) runs locally.
- When `use_vision=true`, selected screenshots are passed as local file paths to your local Ollama vision model. The images are read from disk by the Ollama process running on your machine — they are never uploaded or sent off-device.
- Reports are plain text Markdown written locally.
- EasyOCR and Ollama models are downloaded once and cached locally forever.

You can safely run the tool with Wi-Fi disabled after the initial setup.

## Test Mode

```pwsh
worksnap test
```

Captures every 30 seconds for 10 minutes across all monitors and (by default) immediately generates a full analysis report for the captured data. Use `--no-report` if you only want the raw images.

You can also feed any existing folder of correctly named screenshots to the analyzer:

```pwsh
worksnap report --folder .\screenshots\some-test-folder
```

## Directory Layout

```
worksnap/
├── setup.ps1                 # Recommended one-time idempotent installer
├── .gitignore
├── pyproject.toml
├── README.md
├── worksnap/                 # The package
│   ├── cli.py
│   ├── runner.py
│   └── ...
├── .venv/                    # Created by setup.ps1
├── screenshots/              # (gitignored)
├── reports/                  # (gitignored)
├── logs/                     # (gitignored)
├── config.json               # (gitignored)
└── state.json                # (gitignored)
```

## Troubleshooting

- **CPU at 100% + loud fans during analysis**: This is expected when using the CPU-only version of PyTorch. Install the CUDA version of torch (see `nvidia-smi` output + the cu121 / cu118 install command) or temporarily set `use_gpu=false`.
- **"Ollama not reachable" in reports**: Start the Ollama server (`ollama serve` or the desktop app) and make sure you have pulled the model listed in `worksnap config get ollama_model`.
- **Vision not working**: You must set `use_vision=true` **and** have pulled a vision model (`ollama pull llava`, `moondream`, etc.).
- **High disk usage**: Increase `screenshot_interval_minutes` or decrease `retention_days`.
- **Multiple runners or won't stop**: Use `worksnap stop`. As a last resort, look at the PID shown by `worksnap status` and kill that process.

## GitHub / Development

This repository is designed so that a new user (or someone re-installing) can get a fully working environment with one command:

```pwsh
.\setup.ps1
```

All personal data (`screenshots/`, `reports/`, `logs/`, `config.json`, `state.json`) is excluded via `.gitignore`.

Contributions and forks are welcome. The code is intentionally straightforward.

## License

This project is released under the **MIT License**.

See the [LICENSE](LICENSE) file for the full text.

### What this means (simple version)

- You are free to use, copy, modify, and even sell this software (for personal or commercial purposes).
- You **must** keep the original copyright notice and the MIT license text when you distribute copies or modified versions.
- The software is provided "**as is**" — no warranties or guarantees. The authors are not responsible for any problems it might cause.

MIT is one of the most popular and permissive open source licenses. It gives maximum freedom to others while requiring only minimal attribution.

Enjoy knowing exactly what you got done, privately and automatically.

— Built to your spec (local-only, simple CLI, test mode, thorough reports, multi-monitor, retention).
