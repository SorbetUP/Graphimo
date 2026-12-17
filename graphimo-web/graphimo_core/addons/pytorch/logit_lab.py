"""An editable, offline binary classification lab."""
SOURCE = '''
# graphimo:node
def logit_data():
    """Sample a nonlinear binary logit model. Last 160 rows are held out."""
    import torch
    rng = torch.Generator().manual_seed(42)
    points = 4 * torch.rand(800, 2, generator=rng) - 2
    x, y = points.T
    features = torch.column_stack((x, y, x * y))
    probability = torch.sigmoid(4 * x * y + x - 0.4 * y)
    labels = torch.bernoulli(probability, generator=rng).long()
    train = features[:640], labels[:640]
    test = features[640:], labels[640:]
    return train, test


# graphimo:node
def epochs():
    from types import SimpleNamespace
    try:
        from graphimo_core.controls import slider
    except ImportError:
        return SimpleNamespace(value=40)
    return slider("Epochs", 1, 150, 40, step=1, name="epochs")


# graphimo:node
def learning_rate():
    from types import SimpleNamespace
    try:
        from graphimo_core.controls import slider
    except ImportError:
        return SimpleNamespace(value=0.025)
    return slider("Learning rate", 0.001, 0.1, 0.025, step=0.001, name="learning_rate")


# graphimo:node
def train_model(train, epochs, rate, model):
    """Start from identical weights when comparing slider settings."""
    import copy
    import torch
    features, labels = train
    trained = copy.deepcopy(model).train()
    with torch.random.fork_rng(devices=[]):
        torch.random.default_generator.manual_seed(7)
        for layer in trained.modules():
            if isinstance(layer, torch.nn.Linear):
                layer.reset_parameters()
        optimizer = torch.optim.Adam(trained.parameters(), lr=rate.value)
        losses = []
        for step in range(int(epochs.value)):
            optimizer.zero_grad()
            loss = torch.nn.functional.cross_entropy(trained(features), labels)
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
    print(f"{len(losses)} epochs · lr {rate.value:.3f} · loss {losses[-1]:.4f}")
    trained.eval()
    return trained, losses


# graphimo:node
def loss_curve(losses):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(4.6, 2.6), layout="constrained")
    ax.plot(range(1, len(losses)+1), losses, color="#7357d6", lw=2.5)
    ax.scatter(len(losses), losses[-1], color="#7357d6")
    ax.set(title=f"Training loss   {losses[-1]:.3f}", xlabel="Epoch", ylabel="Cross entropy", ylim=(0, max(losses)*1.1))
    ax.spines[["top", "right"]].set_visible(False)
    plt.close(fig)
    return fig


# graphimo:node
def predictions(trained, test):
    import torch
    import matplotlib.pyplot as plt
    features, labels = test
    with torch.inference_mode():
        logits = trained(features)
        probabilities = logits.softmax(dim=1)[:, 1]
        accuracy = (logits.argmax(1) == labels).float().mean().item()
    a, b = logits[0].tolist()
    print(f"Logits {a:.2f}, {b:.2f} → {probabilities[0]:.1%}")
    fig, ax = plt.subplots(figsize=(5, 2.85), layout="constrained")
    points = ax.scatter(features[:,0], features[:,1], c=probabilities, cmap="coolwarm", vmin=0, vmax=1, s=22)
    wrong = logits.argmax(1) != labels
    ax.scatter(features[wrong,0], features[wrong,1], facecolors="none", edgecolors="#242433", s=52, label="Error")
    ax.legend(loc="upper left", fontsize=8)
    ax.scatter(*features[0, :2], marker="*", color="gold", edgecolors="#242433", s=110)
    ax.set(title=f"Test accuracy   {accuracy:.1%}", xlabel="x", ylabel="y")
    fig.colorbar(points, ax=ax, label="P(class 1)")
    plt.close(fig)
    return fig
'''
