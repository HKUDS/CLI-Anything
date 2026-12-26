# cli-anything-comfyui

CLI harness for **ComfyUI** — manage AI image generation workflows, queue prompts, inspect models, and download outputs from the command line via the ComfyUI REST API.

## Installation

```bash
pip install cli-anything-comfyui
# or from source:
cd comfyui/agent-harness && pip install -e .
```

## Prerequisites

Workflow file commands run offline. To submit a generation job, you need
the following prerequisites.

1. [ComfyUI](https://github.com/comfyanonymous/ComfyUI) installed and running
2. ComfyUI server accessible at `http://localhost:8188` (default)
3. At least one checkpoint model installed in ComfyUI's `models/checkpoints/` directory

## Quick Start

```bash
# Check server status
cli-anything-comfyui system stats

# List available models
cli-anything-comfyui models checkpoints

# List workflows
cli-anything-comfyui workflow list

# Check the graph offline and inspect the valid field before queueing
cli-anything-comfyui --json workflow validate my_workflow.json

# Queue a workflow from a JSON file
cli-anything-comfyui queue prompt --workflow my_workflow.json

# Check queue status
cli-anything-comfyui queue status

# List output images
cli-anything-comfyui images list --prompt-id <prompt_id>

# Download an output image
cli-anything-comfyui images download --filename ComfyUI_00001_.png --output ./output.png

# Interactive mode
cli-anything-comfyui repl
```

## Commands

| Group | Commands |
|---|---|
| `workflow` | `list`, `load`, `validate` |
| `queue` | `prompt`, `status`, `clear`, `history`, `interrupt` |
| `models` | `checkpoints`, `loras`, `vaes`, `controlnets`, `node-info`, `list-nodes` |
| `images` | `list`, `download`, `download-all` |
| `system` | `stats`, `info` |

## Agent Usage (JSON mode)

All commands support `--json` for machine-readable output:

```bash
cli-anything-comfyui --json models checkpoints
cli-anything-comfyui --json queue status
cli-anything-comfyui --json queue history
```

## Custom Server URL

```bash
cli-anything-comfyui --url http://192.168.1.100:8188 system stats
```

## Workflow JSON Format

Export a graph from ComfyUI with **Save (API Format)**. This two-node
example connects the first output of `EmptyImage` to `SaveImage`.

```json
{
  "1": {
    "class_type": "EmptyImage",
    "inputs": {"width": 512, "height": 512, "batch_size": 1, "color": 0}
  },
  "2": {
    "class_type": "SaveImage",
    "inputs": {"images": ["1", 0], "filename_prefix": "example"}
  }
}
```

`workflow list` and `workflow validate` check the whole graph offline. They
flag malformed links, missing source nodes and dependency cycles. Use
`workflow validate` for details. Exit code 0 means the check ran successfully.
Read `valid`, `errors` and `warnings` before submitting a job. Only the server
can verify installed nodes, input types and available output slots.
