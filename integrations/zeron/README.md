# Graphimo for Zeron

A native [Zeron](https://zeron.sh) extension for the standalone Graphimo canvas.

- **A Graphimo page in the sidebar** shows the canvas of your local Graphimo server inside Zeron.
- **Tools for agents** read and edit the same canvas, with the revision checks Graphimo uses for every writer: `status`, `start`, `brief`, `apply` and `wait`.

## Use it

1. Install Graphimo so that the `graphimo-canvas` command is on your PATH (`pipx install ./graphimo-web`; `graphimo-canvas` avoids a clash with older `graphimo` tools).
2. Install the extension: from Zeron, Settings → Plugins → Install, with this repository's `integrations/zeron` folder. Allow its permissions.
3. Open **Graphimo** in the sidebar. If no server answers, the extension starts one in the background with `graphimo-canvas <workspace> --create --detach` (workspace and port are in Settings → Plugins → Graphimo; turn off *Start Graphimo when the page opens* to disable this). It keeps running until you stop it, for example with Ctrl+C in a terminal where you started it yourself, or by ending its process.

Agents call `brief` first (it returns `session` and `revision`), then `apply` with those values. A 409 means the canvas changed: read it again and reconcile before retrying. See [the Graphimo agent skill](../../.agents/skills/graphimo/SKILL.md) for the actions `apply` accepts.

## Permissions

| Permission | Why |
| --- | --- |
| `pages.add`, `web` | the sidebar page and its web view |
| `tools`, `service` | the agent tools, answered with no window open |
| `network` (`127.0.0.1` only) | requests to the local Graphimo server |
| `links.open` | "Open in browser" |
| `commands` (`graphimo-canvas` only) | start the local server in the background |

If a Graphimo server already runs on a port from 8765 to 8799, the extension uses it. It only starts Graphimo (never stops it) and never reaches a host other than `127.0.0.1`. `zeron.luau` is Zeron's plugin SDK, under the MIT license in `ZERON-LICENSE`; the rest is Apache-2.0 like Graphimo.
