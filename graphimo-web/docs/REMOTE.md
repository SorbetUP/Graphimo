# Remote storage and remote compute

Addons can contribute a place to keep experiments and a place to run a canvas. Graphimo ships one compute provider, Google Colab. The same contracts serve OneDrive, Google Drive, S3, Kaggle or a cluster.

## Google Colab

1. Install Google's [Colab CLI](https://github.com/googlecolab/google-colab-cli) (Linux and macOS): `uv tool install google-colab-cli`.
2. Sign in once from a terminal, for example with `colab sessions`. Graphimo cannot answer a sign-in prompt and stores no credential. Set `GRAPHIMO_COLAB_AUTH=adc` to use gcloud's application default credentials.
3. Start Graphimo, open **More actions → Google Colab**, pick an accelerator, list the data files the program reads and run.

A job sends the same sources as **Share Python project**, the data files you name and `graphimo_core`. It installs `requirements.txt` when the workspace has one, runs the program as `__main__` on a new runtime, downloads every file the program created or changed and stops the runtime. Outputs and the log are in `.graphimo/<program>/jobs/<id>/`. Canvas state and previews are not updated by a remote run.

Accelerator availability and compute units depend on your Colab plan. If Graphimo is killed during a job, run `colab sessions` and `colab stop -s graphimo-<id>`.

## Writing a provider

A local addon is a folder with `manifest.json` (`{"id": "drive", "entrypoint": "./addon.py"}`) and `addon.py`. Add it with `graphimo workspace --addon-dir /path/to/drive`. Define `id` and a `storage` object, a `compute` object, or both.

```python
import shutil
from pathlib import Path

id = "drive"


class Storage:
    """Keeps archives in a folder, for example one synced by a desktop client."""

    title = "Synced folder"
    folder = Path.home() / "Drive" / "Graphimo"

    def status(self):
        return {"ready": self.folder.is_dir(), "detail": str(self.folder)}

    def list(self):
        return [path.name for path in self.folder.glob("*.zip")]

    def put(self, path, name):
        shutil.copy(path, self.folder / name)

    def get(self, name, path):
        shutil.copy(self.folder / name, path)


storage = Storage()
```

`status()` is called often: it must be quick and must never open a sign-in prompt. Graphimo checks archive names, builds the archive and unpacks it into a new folder. The provider only moves files and manages its own credentials, outside the workspace.

An archive holds the program sources, run history, saved results and layout. It does not hold data files of the workspace. Treat it as private: results and code are in it.

A compute provider has `title`, `options` (`name`, `label`, optional `choices` and `default`), `status()` and `run(job)`:

- `job.bundle` is a ZIP with the program; `job.entry` is the file to run; `job.options` holds the chosen options.
- Write results into `job.outputs`. Use `graphimo_core.remote.safe_extract` for archives coming back.
- Report with `job.log(text)`. Run tools with `job.command([...])`, which stops them on cancel. Release remote machines in a `finally` block with `job.command([...], cancellable=False)`.
- Raise to fail the job.

`graphimo_core/addons/colab.py` is a complete example. Give a provider a button of its own with `action` and `web_dir`, as that addon does.

## API

All routes take the server token, like the rest of `/api`. The Python client wraps them.

| Route | Client | Result |
| --- | --- | --- |
| `GET /api/remote` | `remote()` | providers, readiness, recent jobs |
| `POST /api/remote/run` | `remote_run("colab", files=["data"], gpu="T4")` | job record |
| `GET /api/remote/job/{id}` | `remote_job(id)` | status, log tail, outputs |
| `POST /api/remote/cancel` | `remote_cancel(id)` | |
| `POST /api/remote/push` | `storage_push("drive")` | archive name |
| `GET /api/remote/files/{provider}` | `storage_list("drive")` | archive names |
| `POST /api/remote/pull` | `storage_pull("drive", name)` | new folder |
