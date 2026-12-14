"""Read-only architecture reference supplied by the local ByHand clone."""


class ByHand:
    id = 'byhand.pytorch'
    title = 'PyTorch'
    templates = ['qwen4-35b-a3b']

    def create(self, ident, name, options):
        return {'id': ident, 'model': self.templates[0], 'backend': 'pytorch'}

    def project(self, state, scope):
        return {'viewer': self.id, 'model': state['model'], 'readonly': True}

    def materialize(self, state, function):
        return (f"# graphimo:meta {state['id']}\ndef {function}() -> dict:\n"
                '    """Architecture reference only, without model weights."""\n'
                f"    return {{'model': {state['model']!r}, 'backend': 'pytorch'}}\n")


addon = ByHand()
