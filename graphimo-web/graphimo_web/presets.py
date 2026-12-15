"""Small, source-first Graphimo example pipelines for the Web Library."""
from __future__ import annotations

from dataclasses import dataclass
from textwrap import dedent

from .source import GraphError
from .addons.pytorch.logit_lab import SOURCE as LOGIT_SOURCE


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    description: str
    requirements: str
    functions: tuple[str, ...]
    connections: tuple[tuple[int, int, int, str], ...]
    source: str
    model_template: tuple[str, str] | None = None
    positions: tuple[tuple[int,int], ...] = ()


_PRESETS = {
    "logit_lab": Preset(
        id="logit_lab",
        name="Logit lab · PyTorch",
        description="Fit a binary classifier on 640 synthetic examples. Adjust epochs and learning rate to compare loss and accuracy on 160 held-out examples.",
        requirements="PyTorch · Matplotlib · offline",
        functions=("logit_data", "epochs", "learning_rate", "train_model", "loss_curve", "predictions", "Classifier"),
        connections=((0,3,0,"train"), (6,3,0,"model"), (1,3,0,"epochs"), (2,3,0,"rate"),
                     (3,4,1,"losses"), (3,5,0,"trained"), (0,5,1,"test")),
        model_template=("byhand.pytorch", "sequential"),
        positions=((0,0), (0,175), (0,395), (375,255), (765,385), (765,0), (0,620)),
        source=LOGIT_SOURCE,
    ),
    "lfw_classifier": Preset(
        id="lfw_classifier",
        name="LFW face recognition · sklearn",
        description="Load LFW, project faces with PCA, train logistic regression, then evaluate accuracy.",
        requirements="scikit-learn · downloads LFW on first run",
        functions=("load_lfw", "reduce_pca", "train_classifier", "evaluate"),
        connections=((0, 1, 0, "X_train"), (0, 1, 1, "X_test"), (0, 2, 2, "y_train"),
                     (1, 2, 0, "X_train_pca"), (1, 3, 1, "X_test_pca"),
                     (0, 3, 3, "y_test"), (2, 3, 0, "clf")),
        source=dedent('''
            # graphimo:node
            def load_lfw(min_faces_per_person: int = 70, resize: float = 0.4):
                """Download LFW faces and return a stratified train/test split."""
                from sklearn.datasets import fetch_lfw_people
                from sklearn.model_selection import train_test_split

                lfw = fetch_lfw_people(min_faces_per_person=min_faces_per_person, resize=resize)
                X_train, X_test, y_train, y_test = train_test_split(
                    lfw.data, lfw.target, test_size=0.25, random_state=42, stratify=lfw.target
                )
                return X_train, X_test, y_train, y_test


            # graphimo:node
            def reduce_pca(X_train, X_test, n_components: int = 100):
                """Fit PCA on training faces and project both splits."""
                from sklearn.decomposition import PCA

                pca = PCA(n_components=n_components, whiten=True, random_state=42).fit(X_train)
                return pca.transform(X_train), pca.transform(X_test)


            # graphimo:node
            def train_classifier(X_train_pca, y_train, max_iter: int = 2000):
                """Train a logistic-regression face classifier."""
                from sklearn.linear_model import LogisticRegression

                return LogisticRegression(max_iter=max_iter).fit(X_train_pca, y_train)


            # graphimo:node
            def evaluate(clf, X_test_pca, y_test):
                """Return test accuracy and predictions."""
                from sklearn.metrics import accuracy_score

                predictions = clf.predict(X_test_pca)
                return accuracy_score(y_test, predictions), predictions
        '''),
    ),
    "digits_mlp": Preset(
        id="digits_mlp",
        name="Digits MLP · PyTorch",
        description="Train and evaluate a small MLP on sklearn's bundled handwritten-digits dataset.",
        requirements="scikit-learn · PyTorch · no dataset download",
        functions=("load_digits", "train_mlp", "evaluate_mlp"),
        connections=((0, 1, 0, "X"), (0, 1, 1, "y"), (1, 2, 0, "model"), (0, 2, 0, "X"), (0, 2, 1, "y")),
        source=dedent('''
            # graphimo:node
            def load_digits():
                """Load bundled sklearn digits as standardized torch tensors."""
                import torch
                from sklearn.datasets import load_digits as sklearn_load_digits

                digits = sklearn_load_digits()
                X = torch.tensor(digits.data, dtype=torch.float32)
                y = torch.tensor(digits.target, dtype=torch.long)
                X = (X - X.mean(dim=0)) / (X.std(dim=0) + 1e-8)
                return X, y


            # graphimo:node
            def train_mlp(X, y, hidden: int = 64, epochs: int = 40, lr: float = 0.01):
                """Train a compact MLP classifier and return model plus final loss."""
                import torch

                model = torch.nn.Sequential(torch.nn.Linear(X.shape[1], hidden), torch.nn.ReLU(),
                                            torch.nn.Linear(hidden, int(y.max()) + 1))
                loss_fn = torch.nn.CrossEntropyLoss()
                optimizer = torch.optim.Adam(model.parameters(), lr=lr)
                loss = None
                for _ in range(epochs):
                    optimizer.zero_grad()
                    loss = loss_fn(model(X), y)
                    loss.backward()
                    optimizer.step()
                return model, float(loss)


            # graphimo:node
            def evaluate_mlp(model, X, y):
                """Return classification accuracy."""
                import torch

                with torch.no_grad():
                    predictions = model(X).argmax(dim=1)
                return float((predictions == y).float().mean())
        '''),
    ),
    "text_stats": Preset(
        id="text_stats",
        name="Text stats · Python",
        description="Tokenize text, count unique words, and list the most frequent tokens.",
        requirements="Python standard library · no extra dependencies",
        functions=("tokenize", "top_tokens", "summary"),
        connections=((0, 1, 0, "tokens"),),
        source=dedent('''
            from collections import Counter

            # graphimo:node
            def tokenize(text: str = "Graphimo makes Python graphs"):
                """Split text into lowercase whitespace tokens and count them."""
                tokens = text.lower().split()
                return tokens, len(tokens), len(set(tokens))


            # graphimo:node
            def top_tokens(tokens, k: int = 5):
                """Return the most frequent tokens."""
                return Counter(tokens).most_common(k)


            # graphimo:node
            def summary(text: str = "Graphimo makes Python graphs"):
                """Return total words, unique words, and the five most frequent tokens."""
                tokens = text.lower().split()
                return len(tokens), len(set(tokens)), Counter(tokens).most_common(5)
        '''),
    ),
}


def catalog():
    pipelines = []
    for p in _PRESETS.values():
        # Parallel branches belong to the same stage, independent of canvas positions.
        pending = set(range(len(p.functions)))
        stages = []
        while pending:
            ready = pending - {target for src, target, _, _ in p.connections if src in pending}
            if not ready:
                raise GraphError(f"Cyclic pipeline: {p.id}")
            stages.append([p.functions[i] for i in sorted(ready)])
            pending -= ready
        pipelines.append(dict(id=p.id, name=p.name, description=p.description,
                              requirements=p.requirements, stages=stages))
    return pipelines


def install(project, preset_id: str, *, minimum_y=100):
    """Install a complete pipeline with one undoable source/layout transaction."""
    preset = _PRESETS.get(preset_id)
    if preset is None:
        raise GraphError("Unknown Graphimo preset")
    project.check_idle()
    project.check_disk()
    before = project.graph_snapshot()
    model = project.parse(project.model.source)
    names = []
    for base in preset.functions:
        name, suffix = base, 2
        while name in model.definitions:
            name, suffix = f"{base}_{suffix}", suffix + 1
        names.append(name)
    added_source = preset.source
    for base, name in zip(preset.functions, names):
        if base != name:
            added_source = added_source.replace(f"def {base}(", f"def {name}(")
    if preset.model_template:
        from .extensions import ExtensionManager
        dialect, template = preset.model_template
        _, fn = ExtensionManager(project).create_module(dialect, names[-1], {"template": template})
        names[-1] = fn
        added_source += f"\n# graphimo:node\nfrom graphimo_models.{fn} import {fn}\n"
        for slider in ("epochs", "learning_rate"):
            unique = names[preset.functions.index(slider)]
            added_source = added_source.replace(f'name="{slider}"', f'name="{unique}"')
    lines = model.source.splitlines(keepends=True)
    lines[model.guard.lineno - 1:model.guard.lineno - 1] = ["\n", added_source.strip() + "\n\n"]
    model = project.parse("".join(lines))
    ids = [model.add(name) for name in names]
    for source_index, target_index, output_index, input_name in preset.connections:
        model.connect(ids[source_index], ids[target_index], input_name, output_index)
    candidate = project.parse(model.render())
    project.commit(candidate)
    # Reserve a separate band below existing rows, including auto-positioned cards.
    existing = [project.layout.get(key, {}) for key in before["layout"]]
    top = max([100.0, minimum_y, *(pos.get("y", 0) + max(420, pos.get("height") or 0) + 60 for pos in existing)])
    if len(model.instances) > len(ids):
        top = max(top, 580.0)
    for index, ident in enumerate(ids):
        x, y = preset.positions[index] if preset.positions else (index * 360, 0)
        project.layout[ident] = {"x": 120.0 + x, "y": top + y}
    project.persist("layout.json", project.layout)
    project.record_edit(before)
    project.clear_kernel()
    project.invalidate(project.state)
    return {"ids": ids, "functions": names, "preset": preset_id}
