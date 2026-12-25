---
name: graphimo
description: Work on a running Graphimo canvas with the Python client. Find and reuse components, create and connect blocks, inspect runs, edit groups and optional PyTorch MetaBlocks, and coordinate changes with other writers.
---

# Graphimo

Use the Python environment that imports `graphimo_core.client` from the matching Graphimo release. In a checkout, run from `graphimo-web/`. Pass the actual server port explicitly. The CLI defaults to 8765. Keep application control code outside user functions so the resulting program runs in ordinary Python.

## Read only what you need

```python
import os
from graphimo_core.client import Canvas

port = int(os.getenv("GRAPHIMO_PORT", "8765"))
c = Canvas(actor="workflow-agent", port=port)
summary = c.brief()
```

- Use a distinct actor name. Check the target canvas before writing. For collections use `c.open_canvas(path)` or `c.create_canvas(path)` and inspect the new summary.
- Start with `c.brief("scale")` for name matches in `functions`, `blocks` and scoped `library` results. For a known block use `c.brief(block_id, source=True)`. Bindings are Python expressions or pairs of upstream ID and zero-based output index. Long expressions are abbreviated unless source is requested.
- Print only relevant fields. Reserve `c.read()` for full source, layout, addon catalog or complete runtime state. Both read methods adopt the observed revision. After HTTP 409, inspect the conflicting changes and reconcile intent before writing. After a timeout check whether the edit landed before retrying.

## Reuse before creating

Use `c.reuse(name)` for a new instance of an existing definition. For a library component pass the exact returned `scope`. Choose `linked=True` for a shared ancestor-project import or omit it for an independent copy. Use `c.publish(name, scope)` only when sharing is requested. Check dependencies when moving functions. Graphimo extracts referenced helpers and imports where possible.

For a new instance choose a visual role from `source`, `function`, `table`, `chart`, `sink`. Roles belong to the canvas layout. Use returned IDs. Never invent them.

## Example on an empty canvas

Run only when creating this example is appropriate. Continue from the connection above.

```python
a = c.create("def sample(): return 21", role="source", x=80, y=80)
b = c.create("def scale(value): return value * 2", role="function", x=420, y=80)
c.connect(a, b, "value")
c.apply("run", id=b, cascade=False)
result = c.wait(timeout=120, compact=True)["blocks"][b]
print(result["status"], result.get("reason", ""))
```

- Creation refuses duplicate names. Connections protect occupied inputs. Use `replace=True` only after inspecting the current binding. To intentionally edit a local definition use `c.apply("edit/function", name=name, source=marked_python, expected_source=old_source)` with the original source and the `# graphimo:node` marker. Check other instances first.
- Use `c.layout(id=b, x=420, y=80, role="function")` for a single change or `c.layout(positions)` for a batch keyed by ID. Use `c.auto_layout()` only when rearrangement is wanted.
- Runs normally cascade downstream. Avoid forcing recomputation by default. Check each relevant status and the historical flag. Saved previews do not prove live validity. Inspect `c.outputs(b)` or `c.errors()` on demand. These can fetch full state. Avoid dumping images, tensors or entire histories.
- Inspect `c.lineage()` before branching. Use `c.checkout(run_id, restore_results=True)` only for an intentional restore. Verify which results are available afterward.

## Groups and optional addons

- Use `c.apply("group/from-selection", name="transform", ids=ids)` for selected instances and `c.group(scope)` to inspect a group.
- Check `c.read()["addons"]` before using an addon. For PyTorch use `m = c.apply("meta/create", dialect="byhand.pytorch", name="Encoder", options={"template": "sequential"})`. Use `m["instance"]` on the canvas and `view = c.model(m["id"])` for the editor. Call `c.save_model(view, source)` with a Python module defining `build_model()` returning an nn.Module. Preserve generated imports and managed calls. Inspect the result after editing.
- For collection listing, duplication, moves and detailed experiment queries use the public `GraphimoClient` on the same server. After a separate client changes canvas, explicitly open the intended canvas on the versioned client before further edits.

## From inside Zeron

When the Graphimo extension for Zeron is installed (`integrations/zeron`), use its tools instead of the Python client. They talk to the same server with the same revision checks.

- `status` tells whether a server answers; `start` launches one in the background (`graphimo-canvas <folder> --create --detach` does the same from a shell). `brief` returns the compact canvas with `session` and `revision`; pass `query` to filter by name and `source: true` for code. `apply` takes `action`, `payload`, `session` and `revision`, with the same actions as `c.apply`, and returns the new `revision`. `wait` blocks until runs finish.
- Always call `brief` first and pass its `session` and `revision` to `apply`. After a conflict (409) call `brief` again and reconcile before retrying. A refused `apply` has changed nothing.
- If `status` says no server is running, call `start`. If the `graphimo-canvas` command is not installed, ask the person to install it.

## Remote compute and storage

Addons provide them; `graphimo-web/docs/REMOTE.md` has the contracts. Use the public `GraphimoClient` on the same server.

- `client.remote()` lists providers with `ready` and `detail`, and recent jobs. Do not work around a provider that is not ready: report its `detail`. Never ask for or handle cloud credentials.
- A remote run costs the person compute quota and sends code and data to a third party. Start one only when asked: `job = client.remote_run("colab", files=["data"], gpu="")`. Compute providers are `colab`, `kaggle` and `deepnote`, each with its own options listed by `client.remote()`; storage providers are `gdrive` and `onedrive`. Poll `client.remote_job(job["id"])` until `status` leaves `running`, then read `log`, `outputs` and `outputs_folder`. `client.remote_cancel(id)` stops it.
- `client.storage_push(provider)` uploads sources, run history and saved results; it can contain private results. `client.storage_pull(provider, name)` restores into a new folder and never overwrites.

