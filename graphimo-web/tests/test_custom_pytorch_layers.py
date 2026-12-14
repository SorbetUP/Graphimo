"""Unit and Playwright tests for custom PyTorch layers and custom nonlinearities."""

import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from graphimo_web.addons.pytorch.compiler import PyTorchCompilationError, _generate_source, compile_model
from graphimo_web.addons.pytorch.schema import (
    EdgeRecord,
    ElementRecord,
    Endpoint,
    MethodGraph,
    MethodInput,
    MethodOutput,
    PyTorchMetaBlockState,
)
from graphimo_web.addons.pytorch.shapes import infer_model_shapes
from graphimo_web.addons.pytorch.workbench_projection import project_model
from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project


ROOT = Path(__file__).parents[1]


def _make_state(elements, edges, output_element_id, output_shape=(2, 32)):
    return PyTorchMetaBlockState(
        schema_version=1,
        metablock_id="custom-test",
        name="CustomModel",
        external_parameters=(),
        groups=(),
        entrypoints=(
            MethodGraph(
                name="forward",
                inputs=(MethodInput("x", output_shape, "float32"),),
                outputs=(MethodOutput("output", Endpoint(output_element_id, "output")),),
                elements=tuple(elements),
                edges=tuple(edges),
                group_instances=(),
            ),
        ),
        metadata={},
    )


def test_custom_activation_shape_compile_and_runtime():
    elements = [
        ElementRecord("in1", "input", "x", {"name": "x", "shape": [2, 32], "dtype": "float32"}, {}, {}),
        ElementRecord(
            "act1",
            "custom_activation",
            "act1",
            {"label": "SquaredReLU", "expression": "F.relu(x).pow(2)"},
            {},
            {},
        ),
    ]
    edges = [
        EdgeRecord("e1", Endpoint("in1", "output"), Endpoint("act1", "input")),
    ]
    state = _make_state(elements, edges, "act1", output_shape=(2, 32))

    shapes = infer_model_shapes(state)
    assert shapes.valid
    assert [dim.value for dim in shapes.port_shapes["forward/act1/output"].shape] == [2, 32]

    source, _ = _generate_source(state, {}, "rev1", "rev1")
    assert "F.relu(" in source
    assert ").pow(2)" in source

    if importlib.util.find_spec("torch") is not None:
        import torch

        compiled = compile_model(state)
        model = compiled.factory()
        x = torch.tensor([[-2.0, 3.0]])
        out = model(x)
        assert torch.allclose(out, torch.tensor([[0.0, 9.0]]))


def test_custom_layer_shape_compile_and_runtime():
    elements = [
        ElementRecord("in1", "input", "x", {"name": "x", "shape": [2, 32], "dtype": "float32"}, {}, {}),
        ElementRecord(
            "layer1",
            "custom_layer",
            "proj",
            {"label": "Proj64", "init_code": "nn.Linear(32, 64)", "out_dim": 64},
            {},
            {},
        ),
    ]
    edges = [
        EdgeRecord("e1", Endpoint("in1", "output"), Endpoint("layer1", "input")),
    ]
    state = _make_state(elements, edges, "layer1", output_shape=(2, 32))

    shapes = infer_model_shapes(state)
    assert shapes.valid
    assert [dim.value for dim in shapes.port_shapes["forward/layer1/output"].shape] == [2, 64]

    source, _ = _generate_source(state, {}, "rev1", "rev1")
    assert "nn.Linear(32, 64)" in source
    assert "self.layers['forward__proj']" in source or 'self.layers["forward__proj"]' in source

    if importlib.util.find_spec("torch") is not None:
        import torch

        compiled = compile_model(state)
        model = compiled.factory()
        out = model(torch.randn(2, 32))
        assert tuple(out.shape) == (2, 64)


def test_custom_layer_preserves_shape_when_out_dim_zero():
    elements = [
        ElementRecord("in1", "input", "x", {"name": "x", "shape": [2, 16], "dtype": "float32"}, {}, {}),
        ElementRecord(
            "layer1",
            "custom_layer",
            "ident",
            {"label": "Identity", "init_code": "nn.Identity()", "out_dim": 0},
            {},
            {},
        ),
    ]
    edges = [
        EdgeRecord("e1", Endpoint("in1", "output"), Endpoint("layer1", "input")),
    ]
    state = _make_state(elements, edges, "layer1", output_shape=(2, 16))
    shapes = infer_model_shapes(state)
    assert shapes.valid
    assert [dim.value for dim in shapes.port_shapes["forward/layer1/output"].shape] == [2, 16]


def test_invalid_custom_expression_produces_clean_diagnostic():
    elements = [
        ElementRecord("in1", "input", "x", {"name": "x", "shape": [2, 8], "dtype": "float32"}, {}, {}),
        ElementRecord(
            "act1",
            "custom_activation",
            "bad_act",
            {"label": "Bad", "expression": "F.relu(x"},
            {},
            {},
        ),
    ]
    edges = [
        EdgeRecord("e1", Endpoint("in1", "output"), Endpoint("act1", "input")),
    ]
    state = _make_state(elements, edges, "act1", output_shape=(2, 8))

    with pytest.raises(PyTorchCompilationError) as exc_info:
        _generate_source(state, {}, "rev1", "rev1")
    assert exc_info.value.diagnostics[0].code == "pytorch_param_invalid"

    projection = project_model(state, "forward")
    assert projection["generated_source"] is None
    assert any(d["code"] == "pytorch_param_invalid" for d in projection["diagnostics"])

    palette_by_kind = {item["kind"]: item for item in projection["palette"]}
    assert palette_by_kind["custom_activation"]["category"] == "Activations and transforms"
    assert palette_by_kind["custom_layer"]["category"] == "Layers"


def _start_server(notebook: Path) -> tuple[subprocess.Popen, str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "graphimo_web", str(notebook), "--port", str(port), "--no-browser"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url, timeout=0.5).close()
            return process, url
        except OSError:
            time.sleep(0.1)
    process.terminate()
    process.wait(timeout=5)
    pytest.fail("Graphimo Web server did not start")


def test_custom_nonlinearity_and_layer_workbench_playwright(tmp_path):
    notebook = tmp_path / "custom-pytorch.py"
    shutil.copy(ROOT / "examples" / "demo.py", notebook)
    project = Project(notebook)
    try:
        ext = ExtensionManager(project)
        created = ext.create(
            "pytorch.model",
            "CustomBench",
            {"template": "self_attention"},
        )
        node_id = created["id"]
        view = ext.view(node_id, "forward")
        in_el = next(item for item in view["elements"] if item["kind"] == "input")
        for intent_payload in (
            {"type": "add_element", "scope": "forward", "kind": "custom_activation", "id": "cact1", "name": "cact1"},
            {"type": "add_element", "scope": "forward", "kind": "custom_layer", "id": "clay1", "name": "clay1"},
            {
                "type": "connect",
                "scope": "forward",
                "source": {"element_id": in_el["id"], "port": "output"},
                "target": {"element_id": "cact1", "port": "input"},
            },
            {
                "type": "connect",
                "scope": "forward",
                "source": {"element_id": "cact1", "port": "output"},
                "target": {"element_id": "clay1", "port": "input"},
            },
            {"type": "set_output", "scope": "forward", "name": "output", "element_id": "clay1", "port": "output"},
        ):
            view = ext.edit(
                node_id,
                "apply",
                {"scope": "forward", "revision": view["revision"], "intent": intent_payload},
            )
    finally:
        project.close()

    process, url = _start_server(notebook)
    try:
        with sync_playwright() as playwright:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                    pytest.skip("Browser environment policy blocks localhost navigation; run on desktop.")
                raise

            meta = page.locator('.node[data-kind="meta"]').first
            expect(meta).to_be_visible()
            meta.hover()
            meta.locator(".node-open").click()
            expect(page.locator("#meta-dialog")).to_be_visible()
            expect(page.locator("#meta-shape-status")).to_have_text("shapes OK")

            # Verify #meta-breadcrumbs does not overlap top-left io node after fit.
            crumbs_box = page.locator("#meta-breadcrumbs").bounding_box()
            io_box = page.locator('.meta-layer[data-node-type="io"]').first.bounding_box()
            assert crumbs_box is not None and io_box is not None
            assert io_box["y"] >= crumbs_box["y"] + crumbs_box["height"] - 1

            # Verify #meta-left is hidden by default, then open via #meta-library for quick-add buttons.
            expect(page.locator("#meta-left")).to_be_hidden()
            page.locator("#meta-library").click()
            expect(page.locator("#meta-left")).to_be_visible()
            expect(page.locator("#meta-left button", has_text="+ Custom nonlinearity")).to_be_visible()
            expect(page.locator("#meta-left button", has_text="+ Custom layer")).to_be_visible()

            # Click the connected custom_activation node to edit it in Inspector.
            act_card = page.locator('.meta-layer[data-kind="custom_activation"]').first
            expect(act_card).to_be_visible()
            expect(act_card).to_contain_text("Swish")
            act_card.click()
            page.locator("#meta-inspector").click()
            expect(page.locator("#meta-right")).to_be_visible()

            # Edit label and expression in Inspector.
            label_input = page.locator('#meta-right label', has_text='label').locator('input')
            expr_input = page.locator('#meta-right label', has_text='expression').locator('input')
            label_input.fill("SquaredReLU")
            label_input.press("Enter")
            expect(act_card).to_contain_text("SquaredReLU")
            expect(act_card.locator(".byhand-node text.label")).to_have_text("SquaredReLU")

            expr_input.fill("F.relu(x).pow(2)")
            expr_input.press("Enter")
            expect(act_card).to_contain_text("F.relu(x).pow(2)")
            expect(page.locator("#meta-shape-status")).to_have_text("shapes OK")

            # Edit custom_layer init_code and out_dim in Inspector.
            layer_card = page.locator('.meta-layer[data-kind="custom_layer"]').first
            layer_card.click()
            init_input = page.locator('#meta-right label', has_text='init_code').locator('input')
            out_dim_input = page.locator('#meta-right label', has_text='out_dim').locator('input')
            init_input.fill("nn.Linear(32, 64)")
            init_input.press("Enter")
            out_dim_input.fill("64")
            out_dim_input.press("Enter")
            expect(layer_card).to_contain_text("nn.Linear(32, 64)")
            expect(page.locator("#meta-shape-status")).to_have_text("shapes OK")

            # Close Inspector to view #meta-code-pane and verify live PyTorch codegen.
            page.locator("#meta-inspector").click()
            code_pane = page.locator("#meta-code-pane")
            expect(code_pane).to_be_visible()
            code_text = code_pane.inner_text()
            assert "F.relu(" in code_text
            assert ").pow(2)" in code_text
            assert "nn.Linear(32, 64)" in code_text

            # Also verify quick-add "+ Custom nonlinearity" creates a new node and opens Inspector.
            page.locator("#meta-left button", has_text="+ Custom nonlinearity").click()
            expect(page.locator('.meta-layer[data-kind="custom_activation"]')).to_have_count(2)
            expect(page.locator("#meta-right")).to_be_visible()

            assert errors == []
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=5)
