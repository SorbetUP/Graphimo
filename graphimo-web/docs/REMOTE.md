# Remote storage and remote compute

Addons contribute places to keep experiments and places to run a canvas. Both are under **More actions → Cloud & remote**. A provider that is not set up says what it needs there. Graphimo stores no password or token: each provider uses the sign-in of its own tool.

| Provider | Kind | Needs |
| --- | --- | --- |
| Google Colab | compute | `colab` CLI |
| Kaggle | compute | `kaggle` CLI and an API token |
| Deepnote (experimental) | compute | `DEEPNOTE_TOKEN`, Team or Enterprise plan |
| Google Drive | storage | `rclone` with a `drive` remote |
| OneDrive | storage | `rclone` with a `onedrive` remote |

A compute job sends the same sources as **Share Python project**, the data files you name and `graphimo_core`, installs `requirements.txt` when the workspace has one, runs the program as `__main__` and brings back the files it created or changed. Outputs and the log are in `.graphimo/<program>/jobs/<id>/`. Canvas state and previews are not updated by a remote run. Running remotely sends your code and data to that service and can use your quota.

## Google Colab

1. Install Google's [Colab CLI](https://github.com/googlecolab/google-colab-cli) (Linux and macOS): `uv tool install google-colab-cli`.
2. Sign in once from a terminal, for example with `colab sessions`. Graphimo cannot answer a sign-in prompt. Set `GRAPHIMO_COLAB_AUTH=adc` to use gcloud's application default credentials.
3. Pick **Google Colab** and an accelerator.

Each job gets a new runtime, which is stopped afterwards. Availability and compute units depend on your Colab plan. If Graphimo is killed during a job, run `colab sessions` and `colab stop -s graphimo-<id>`.

## Kaggle

1. Install the CLI: `uv tool install kaggle`.
2. Create an API token in your Kaggle account settings and put it where the CLI expects it.
3. Pick **Kaggle**. GPU and internet access are off by default. Name datasets as `owner/name` to mount them under `/kaggle/input`.

The job is a private script kernel named `graphimo-<id>`. It stays in your account; cancelling a job deletes it. Kaggle accepts one source file, so the program and its data files must fit in 700 KiB zipped: keep larger data in a Kaggle dataset.

## Deepnote (experimental)

1. Create an API key in Deepnote and start Graphimo with `DEEPNOTE_TOKEN` set. The public API needs a Team or Enterprise plan.
2. Create an empty notebook and give its id to the job: Deepnote runs code only inside a session of a notebook.

This provider follows Deepnote's published API but has not been checked against a live account. Report what fails.

## Google Drive and OneDrive

1. Install [rclone](https://rclone.org).
2. Run `rclone config` and add a remote of type `drive` or `onedrive`. rclone keeps the tokens.
3. **Save** uploads an archive to the `Graphimo` folder of the drive, **Restore** unpacks one into a new folder of the workspace.

With several remotes of one type, name one with `GRAPHIMO_GDRIVE_REMOTE` or `GRAPHIMO_ONEDRIVE_REMOTE`.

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

`graphimo_core/addons/colab.py` and `graphimo_core/rclone_storage.py` are complete examples. The **Cloud & remote** dialog lists every provider, so a new one needs no web code.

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
