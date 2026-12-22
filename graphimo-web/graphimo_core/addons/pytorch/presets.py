from textwrap import dedent

from ...presets import Preset
from .logit_lab import SOURCE as LOGIT_SOURCE

PRESETS = {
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
        named_controls=("epochs", "learning_rate"),
        source=LOGIT_SOURCE,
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
}
