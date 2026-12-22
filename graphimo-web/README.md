# Graphimo

Graphimo est un canvas local pour construire, exécuter et comparer des programmes et des expériences Python. La version actuelle est **1.0.0rc5**.

Le fichier `.py` reste la source de vérité : tu peux le lire, le versionner et l’exécuter hors de Graphimo avec ses dépendances habituelles. Le frontend ne nécessite ni Node.js ni build.

## Installation

### Sur macOS

Python 3.10 ou plus récent est requis. Depuis ce dossier :

```bash
chmod +x launch.command
./launch.command
```

Le lanceur crée `.venv`, installe Graphimo, ouvre `workspace/` et affiche [localhost:8765](http://127.0.0.1:8765). Garde le Terminal ouvert pendant l’utilisation ; Ctrl+C arrête le service.

Pour choisir un interpréteur ou ouvrir un projet :

```bash
PYTHON_BIN=python3.12 ./launch.command
./launch.command workspace/main.py
./launch.command workspace/main.py --port 8766
```

### Dans un environnement Python existant

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
graphimo workspace
```

Sur Windows, active l’environnement avec `.venv\Scripts\Activate.ps1`.

Les profiles optionnels s’installent depuis le même dossier :

| Commande | Usage |
| --- | --- |
| `python -m pip install -e ".[science]"` | Tableaux, graphiques et widgets scientifiques |
| `python -m pip install -e ".[full]"` | Outils scientifiques et MetaBlocks PyTorch |
| `python -m pip install -e ".[dvc]"` | Intégration DVC |
| `python -m pip install -e ".[test]"` | Tests Python et navigateur |

## Premier graphe

Installe la dépendance de démonstration puis ouvre l’exemple :

```bash
python -m pip install matplotlib
graphimo examples/demo.py
```

Le graphe montre comment un signal brut alimente une moyenne mobile, une comparaison graphique, un tableau de statistiques et un spectre de fréquences.

## Utiliser le canvas

- **Construire** : connecte les valeurs de retour aux entrées nommées. Les dépendances manquantes sont calculées avant l’exécution.
- **Inspecter** : ouvre le code, les tableaux, les figures et les contrôles à côté du bloc qui les a produits.
- **Comparer** : modifie un paramètre, consulte l’historique et reviens à une expérience antérieure sans confondre aperçu sauvegardé et objet Python vivant.
- **Réutiliser** : sélectionne plusieurs blocs avec **Library → Blocks → + Group** pour créer une fonction Python importable. Le bouton ↗ ouvre le sous-graphe.
- **Gérer les projets** : **More → Canvases** crée, duplique, importe ou déplace un canvas. Termine les calculs et enregistre le code avant de changer de projet.
- **Présenter** : **More → Presentation** compose des vues à partir des sorties locales et enregistre leurs références dans le projet.

Utilise **Fit graph** pour recentrer le graphe. Les artefacts sont accessibles depuis **More**, les journaux depuis **Logs** et le shell local depuis **Terminal**.

## MetaBlocks PyTorch

Installe le profil `full`, puis choisis **Library → Blocks → MetaBlocks → PyTorch · Sequential**. Relie la sortie `model` à une fonction Python :

```python
# graphimo:node
def infer(model):
    import torch
    model.eval()
    with torch.inference_mode():
        return model(torch.ones(1, 3)).tolist()
```

La fonction `build_model()` d’un MetaBlock doit renvoyer un `torch.nn.Module`. Graphimo reconstruit le diagramme après une source valide, utilise `torch.fx` lorsque c’est possible et replie sinon sur la hiérarchie des modules dans la limite de 500 éléments.

**PyTorch · ByHand** permet d’inspecter l’architecture, de déplier les modules et de modifier un `Sequential` sans relancer tout le graphe. Vérifie les dimensions et les dépendances externes des classes réutilisées.

## Contrat Python

```python
# graphimo:node
def scale(value: float, factor: float = 2.0) -> float:
    return value * factor

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 12345678
    g_scale_12345678 = scale(value=3.0)
    pass
    # graphimo:end
```

`# graphimo:node`, `#-Node` et `# %% tags=["graphimo-node"]` identifient les définitions. Les paramètres deviennent des entrées et les retours des sorties. Les instances réutilisent une définition sans la dupliquer. Les appels gérés sont des appels directs à arguments nommés ; le code hors section gérée est préservé.

Les fonctions peuvent contenir des boucles et conditions ordinaires. Les appels positionnels, signatures variadiques, fonctions async et programmes dynamiques arbitraires au niveau du graphe ne sont pas tous représentables. Les nœuds incomplets ou désactivés sont commentés sans effacer leurs connexions.

Un Group Block est également un module Python ordinaire, avec ses instances et ses frontières explicitement marquées. Les sous-graphes utilisent le même contrat que le graphe principal.

## Agents Python

Le client public est `graphimo_core.client.Canvas`. Commence par une lecture ciblée plutôt que par un dump complet :

```python
from graphimo_core.client import Canvas

canvas = Canvas(actor="workflow-agent", port=8765)
summary = canvas.brief("scale")
```

Recherche les composants existants avant d’en créer, utilise les identifiants retournés et respecte les révisions pour éviter d’écraser le travail d’un autre auteur. Le guide complet est dans [le skill Graphimo](../.agents/skills/graphimo/SKILL.md).

## Addons et sécurité

`graphimo workspace --no-addons` désactive les extensions. Répète `--disable-addon ID` pour exclure un module précis.

Graphimo exécute le code Python local avec tes droits utilisateur. Les iframes et les widgets ont des frontières de confiance, mais **ce n’est pas un bac à sable pour du code hostile**. N’ouvre que des projets, snapshots, wheels et addons de confiance. Le mode JavaScript avec HTTPS peut transmettre des données à des services externes et demande une confirmation.

## Développement et limites

Voir [CONTRIBUTING](../CONTRIBUTING.md) pour l’installation de développement et la CI, [l’architecture](docs/ARCHITECTURE.md) et les [notes de maintenance](docs/MAINTENANCE.md).

Graphimo est un candidat de release. La restauration d’un snapshot n’annule pas les effets externes et ne garantit pas tous les alias entre objets mutables. L’interruption individuelle de tout bloc arbitraire, les extensions AMD/JupyterLab avancées et certains widgets composés restent à valider. Une validation macOS et MPS est nécessaire avant un usage en production.
