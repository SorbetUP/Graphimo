<p align="center">
  <img src="graphimo-web/graphimo_core/web/graphimo.svg" width="88" height="88" alt="">
</p>

<h1 align="center">Graphimo</h1>

<p align="center"><strong>A visual canvas for Python programs and experiments.</strong></p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="graphimo-web/examples">Examples</a> ·
  <a href="graphimo-web/README.md">User guide</a> ·
  <a href=".agents/skills/graphimo/SKILL.md">Agent skill</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="LICENSE">Apache 2.0</a>
</p>

Graphimo turns Python functions into blocks you can connect, run and inspect on a local canvas. Change an input, follow its effect through the graph and compare the result with an earlier run. The program stays in a readable `.py` file you can run outside Graphimo with its usual dependencies.

![Graphimo canvas showing a noisy signal, a moving average, summary statistics and a frequency spectrum](docs/images/graphimo-canvas.png)

*One signal, three ways to inspect it. The same filtered samples feed the comparison plot, the statistics table and the frequency spectrum.*

**[Try Graphimo in your browser](https://sorbetup.github.io/Graphimo/)**, nothing to install. The demo runs the whole application with [Pyodide](https://pyodide.org): your code never leaves the page and canvases are stored in the browser. The terminal, live widgets, stopping a run, addons that call other programs and most packages with native code need the installed application. To build it locally: `python graphimo-web/demo/build.py --base /`, then serve `graphimo-web/dist-demo`.

## Quickstart

Use Python 3.10 or later in a fresh virtual environment. Install the standalone application from `graphimo-web/`.

```bash
git clone https://github.com/SorbetUP/graphimo.git
cd graphimo/graphimo-web
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
mkdir -p workspace
graphimo workspace
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` and create the folder with `mkdir workspace`. The app opens at [localhost:8765](http://127.0.0.1:8765). Keep the terminal open while you work.

**Try a working graph.** Stop the server with Ctrl+C, install the plotting dependency and open the [example](graphimo-web/examples/demo.py). Run the first block to follow the data through normalization, summary statistics and a plot.

```bash
python -m pip install matplotlib
graphimo examples/demo.py
```

## From a function to an experiment

| Task | On the canvas |
| --- | --- |
| Build a workflow | Connect return values to named inputs. Combine related blocks into a reusable Python function. |
| Explore a result | Inspect tables, figures and controls beside the code that produced them. |
| Compare variants | Change parameters, inspect run history and branch from an earlier experiment. Saved previews remain distinct from live kernel objects. |
| Work with agents | Search existing components, read only the relevant blocks and use revision checks to catch conflicting edits. |

## Use it from Zeron

The [Zeron extension](integrations/zeron) opens the canvas as a page in [Zeron](https://zeron.sh) and gives agents tools to read, edit and run it with Graphimo's revision checks. Start `graphimo workspace`, install the extension from `integrations/zeron` and open **Graphimo** in the sidebar.

## Cloud compute and storage

**More actions → Cloud & remote** runs the program on Google Colab, Kaggle or Deepnote (experimental) and brings its output files back. It also saves and restores experiments on Google Drive or OneDrive. Each provider uses the sign-in of its own tool, and addons can add more. See [Remote storage and compute](graphimo-web/docs/REMOTE.md).

## Optional tools

Start with the core for scripting and automation. Add the dependencies your project uses from the same directory.

| Install | Use |
| --- | --- |
| `python -m pip install -e ".[science]"` | Data analysis, plots and interactive widgets |
| `python -m pip install -e ".[full]"` | Scientific tools and PyTorch architecture editing |
| `python -m pip install -e ".[dvc]"` | DVC integration for versioned data |

Run `graphimo workspace --no-addons` to work with the core alone. Graphimo executes local Python code. Open only projects and addons you trust.

## Project status

Graphimo is a release candidate. See the [user guide](graphimo-web/README.md) for installation and usage, the [architecture notes](graphimo-web/docs/ARCHITECTURE.md) for implementation details, and [CONTRIBUTING](CONTRIBUTING.md) for development setup and tests.

## License

Graphimo is licensed under the [Apache License 2.0](LICENSE). Third-party components retain their own licenses.
