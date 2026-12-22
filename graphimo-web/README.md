# Graphimo — 1.0.0-rc.5

RC5 : reprise du portage visuel 0.3.35 (palette bleue, verre dépoli, tiroirs bord à bord, aperçus des ports connectés). Aucun changement du moteur Python. Voir [le portage visuel](docs/APPEARANCE.md).

RC4 : portage de l’apparence de Graphimo natif 0.3.35 vers le frontend web. Le backend RC3 reste identique (sauf numéro de version). Voir [le portage visuel](docs/APPEARANCE.md). RC3 : refactorisation de maintenance, sans nouveau framework ni changement du format projet. Voir [le guide de maintenance](docs/MAINTENANCE.md).

Candidat V1 indépendant de marimo. Version de test, non certifiée production. Le fichier Python est la source de vérité ; IPykernel conserve les objets vivants ; les Group Blocks sont des fonctions importables. Le frontend web ne nécessite pas Node.js.

## Démarrer sur ton Mac

Python 3.10+ (3.12 recommandé), accès Internet au premier lancement. Décompresser le ZIP, ouvrir Terminal dans le dossier, puis :

```bash
chmod +x launch.command
./launch.command
```

Le lanceur crée `.venv`, installe Graphimo sans dépendances scientifiques, ouvre la collection `workspace/` (premier canvas dans `Untitled/main.py`) et ouvre `http://127.0.0.1:8765`. Ne ferme pas le Terminal pendant l'utilisation ; Ctrl+C arrête le service. Pour le showcase scientifique avec PyTorch, utiliser `GRAPHIMO_PROFILE=full ./launch.command`. La distribution `graphimo-core` fournit `graphimo` et `python -m graphimo_core`. Utiliser un environnement distinct du prototype marimo. Aucun serveur distant, Electron, marimo, Zeron ou npm n'est requis.

```bash
# Choisir l'interpréteur ou ouvrir un projet
PYTHON_BIN=python3.12 ./launch.command
./launch.command /chemin/vers/experiment.py
./launch.command /chemin/vers/experiment.py --port 8766 --snapshot-mib 256
# Installer manuellement dans un environnement ML existant
python -m pip install -e '.[full]'
graphimo-canvas /chemin/vers/experiment.py
```

## Canvas et extensions

Par défaut, `./launch.command` ouvre la collection dans `workspace/`. Pour retrouver un ancien fichier indépendant, utiliser `./launch.command workspace/main.py`. Le serveur ne déplace aucun ancien fichier. On peut aussi passer un dossier dédié à `graphimo-canvas`.

Dans **More → Canvases**, utiliser `projet/dossier/nom` pour créer, dupliquer ou déplacer un canvas. Ouvrir un autre canvas avant de déplacer le canvas actif. Terminer les calculs, enregistrer le code et fermer le terminal avant de changer. Le changement libère le kernel précédent et invalide ses anciens onglets. Les positions et historiques suivent le dossier, la caméra reste locale au navigateur.

- **Import project** adopte sur place un sous-dossier de la collection. Y placer le dossier complet, avec son répertoire caché `.graphimo` et ses modules, puis indiquer par exemple `Lab/analyse.py`. Un seul point d’entrée par dossier. **Import .py** copie uniquement un fichier autonome avec section Graphimo, sous son nom d’origine.
- **Compare runs → Add experiments to canvas** fige les séries et références. Au-delà de 32 Kio, partager aussi le JSON dans `resources/experiments/`. **Add local history query** lit les manifestes terminés lors de l’exécution du bloc. Ce lecteur nécessite `.graphimo/<nom>/runs/`. Les fichiers binaires restent séparés.
- **Use file in canvas** matérialise les pièces jointes dans `resources/<sha256>/`. Les magasins locaux partagent les contenus immuables par liens physiques si disponibles. Pour transférer un projet, copier son dossier complet. Ne pas modifier les fichiers internes des magasins.
- **More → Dvc** utilise le CLI DVC et PyYAML dans un dépôt déjà initialisé. Indiquer un fichier de données pour le suivre ou son pointeur `.dvc` pour récupérer, pousser ou restaurer. Le dépôt distant par défaut doit être configuré. La restauration refuse d’écraser un fichier existant.
- **More → Presentation** importe les vues locales et permet d’en composer de nouvelles. Déplacer les cartes par leur poignée, choisir la version des sorties et enregistrer avec **Save to project**. Le fichier `presentations/<entrée>.json` contient les références et les images ajoutées. Partager aussi les historiques nécessaires. Markdown et formules sur une ligne entre `$$` utilisent les rendus facultatifs de Graphimo.
- **More → Addons** enregistre les préférences du canvas pour la prochaine ouverture. L’installation et la mise à jour acceptent des wheels locales de confiance dans un environnement virtuel avec uv ou pip. Vérifier le paquet et son empreinte avant confirmation. Les changements de paquets concernent tout l’environnement, nécessitent un redémarrage et n’installent aucune dépendance supplémentaire. Les addons partagent les permissions du serveur. L’interception d’erreurs Python ne constitue pas un bac à sable.
- `--no-addons` désactive les extensions. Répéter `--disable-addon ID` pour exclure certains modules (`presentation`, `monitor`, `byhand.pytorch`, `dvc`). Le point d’entrée `graphimo.addons` expose un objet avec `id`, éventuellement `version`, `requires_addons`, `requires_versions` (identifiant vers contrainte PEP 440) et `extend(parents)` renvoyant une extension de même identifiant. Une action avec `web_dir` et `action` peut appeler `project_action(root, data)` via POST `/api/addon-action/<id>` sur un projet au repos.

Pour installer les bibliothèques scientifiques sans PyTorch : `GRAPHIMO_LIGHT=1 ./launch.command`. Le code est local et exécute tes fonctions avec tes droits utilisateur. Ne lance que des projets et des snapshots fiables.

## Parcours de test V1

1. Le triangle calcule les dépendances manquantes, exécute le bloc, puis ses descendants connectés. Les branches bloquées ou désactivées sont ignorées. Utilise **Fit graph** pour recentrer les blocs.
2. Sélectionne un bloc et ouvre **Code** pour modifier ses fonctions ou ses paramètres, puis relance le graphe. Les snapshots sont accessibles dans l’inspecteur.
3. **Library → Blocks → + Group** crée un module Python importable. Le bouton ↗ ouvre le sous-graphe ; connecte les ports aux blocs de frontière et modifie les fonctions ou les groupes imbriqués.
4. **More actions → Python source** montre les définitions et les appels en Python ordinaire. Les dépendances métier restent nécessaires aux fonctions qui les utilisent.

Un clic droit sur plusieurs blocs sélectionnés propose **Create Group Block** à la racine du projet. Les artefacts sont accessibles dans **More**. Le panneau de sortie s’ouvre sur **Logs**. Passe à **Terminal** pour utiliser le shell dans le même panneau.

### Entraîner un classifieur

Dans **Library → Pipelines**, choisis **Logit lab** et ajoute les sept blocs. Lance **logit_data**. Les données synthétiques suivent une loi logistique avec interaction entre les deux variables. Le modèle apprend sur 640 observations et les prédictions utilisent 160 observations réservées au test. Modifie **Epochs** ou **Learning rate** pour comparer les courbes à initialisation constante. Les cercles signalent les erreurs et l’étoile indique le point dont les logits sont affichés.

### Utiliser un modèle dans le graphe

Dans **Library → Blocks → MetaBlocks**, choisis **PyTorch · Sequential** pour obtenir un modèle CPU initialisé avec trois entrées et deux sorties. Relie son port à l’entrée `model` d’une fonction Python comme celle-ci, puis lance le bloc modèle.

```python
# graphimo:node
def infer(model):
    import torch
    model.eval()
    with torch.inference_mode():
        return model(torch.ones(1, 3)).tolist()
```

**PyTorch · ByHand** ouvre la référence Qwen4-35B-A3B sur le périphérique `meta`, sans poids pour l’inférence. Double-clique sur une couche pour la déplier. La flèche en haut à gauche revient au graphe.

Dans l’éditeur, **+** affiche les modules `torch.nn` disponibles. Dans un Sequential explicite, survole une liaison et clique sur **+** pour ajouter une couche à cet endroit. Tu peux aussi sélectionner une couche puis utiliser le **+** de la barre d’outils. Pour les appels à `self.couche(...)`, choisis avant le premier argument ou après la sortie. Vérifie les dimensions proposées avant de valider. Pour les opérations à plusieurs entrées, place le curseur dans le code puis complète les connexions manuellement. Graphimo conserve dans le projet les classes locales dérivées de `nn.Module` et les configurations numériques simples. Vérifie les dépendances externes des classes réutilisées.

Après une seconde sans saisie, Graphimo enregistre la source Python valide et reconstruit uniquement le modèle. La fonction `build_model()` doit renvoyer un `torch.nn.Module`. Le diagramme utilise `torch.fx` ou, si le traçage échoue, la hiérarchie des modules dans la limite de 500 éléments. Le lancement manuel propage ensuite les résultats dans le pipeline.

Le bouton **Terminal** ouvre un shell local dans le dossier du projet sous macOS ou Linux. Les commandes ont les droits de ton compte. Masquer le panneau conserve la session. Recharger la page ou redémarrer le shell termine la session.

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

`# graphimo:node`, `#-Node` et `# %% tags=["graphimo-node"]` identifient les définitions. Les paramètres deviennent des entrées, les retours deviennent des sorties. Les instances sont distinctes et réutilisent une définition. Les appels gérés sont des appels directs à arguments nommés. Le code hors section gérée est conservé. Les fonctions Python peuvent contenir des boucles et conditions ordinaires. Les appels positionnels, signatures variadiques, fonctions async et programmes dynamiques arbitraires au niveau du graphe ne sont pas encore représentables. Les nœuds incomplets ou désactivés sont commentés sans effacer leurs connexions.

Un Group Block est un module Python ordinaire :

```python
# graphimo:node
def double(value):
    return value * 2

# graphimo:group
def preprocess(value):
    # graphimo:run
    # graphimo:instance aabbccdd
    doubled = double(value=value)
    pass
    # graphimo:end
    return doubled
```

Le fichier parent peut importer `preprocess` en marquant son import. Les sous-graphes réutilisent les mêmes contrats que le graphe principal. Les nœuds frontière de l'interface ne correspondent pas à des opérations supplémentaires.

## Autres exemples, export et tests

```bash
./launch.command examples/demo.py
./launch.command examples/table_demo.py
.venv/bin/python -m graphimo_core.new workspace/my_experiment.py
.venv/bin/python -m graphimo_core.export workspace/showcase.py workspace/showcase.ipynb
.venv/bin/python -m pip install -e '.[full,test]'
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

## Ce qui est présent / ce qui reste à valider

- Core Python : exécution sélective, cache vivant, graphe, ports, instances, états, parallélisme opt-in via subshells IPykernel, historique et restauration des résultats via ArtifactStore. La restauration n'annule pas les effets externes et ne garantit pas la préservation des alias entre objets mutables.
- Group Blocks : édition des scopes et frontières, imbrication, réutilisation et exécution dans le même noyau. Historique par instance externe ; exécution/snapshot indépendant de chaque sous-bloc non terminé. Une modification de groupe recharge le noyau, plutôt que de conserver des références incohérentes.
- Rendus notebook : MIME PNG/JPEG/GIF/SVG, HTML filtré, Markdown, LaTeX simple via MathText, texte, JSON interactif, Plotly, aperçu Vega statique avec vl-convert, média/PDF, widgets standard ipywidgets (sliders, texte, dropdown, checkbox, boutons, boîtes, onglets, progression, etc.). Les outputs sont bornés et persistés avec les snapshots ; les widgets historiques nécessitent une nouvelle exécution. Le protocole comm a été testé avec un vrai noyau. Le paquet ipywidgets et vl-convert n'étaient pas disponibles dans l'environnement de construction ; leur intégration complète reste à tester sur Mac. RC2 ajoute un hôte AFM AnyWidget et les sorties JavaScript/HTML scriptées. Le gestionnaire complet des extensions AMD/JupyterLab, les widgets composés via `host.getWidget`, les RPC expérimentales et la sémantique complète des modèles Jupyter ne sont pas implémentés. Les contrôles de widget sont envoyés lorsque le noyau est disponible.
- Frontend : HTML/CSS/JS + canvas SVG, sans build. React Flow/Perspective n'ont pas été adoptés car le registre npm n'était pas joignable. Le choix n'affecte pas le Core. Les tests navigateur sont inclus mais le navigateur de construction bloque localhost. Aucune validation visuelle Mac ou MPS n'a été effectuée.
- Les add-ons SSH, MCP, intégration Zeron, annotations dédiées, migration automatique depuis marimo et gestion générale des mutations/alias restent des chantiers séparés. Pas de garantie d'interruption individuelle d'un bloc arbitraire.

Voir `docs/ARCHITECTURE.md` et `docs/VALIDATION.md`. Cette version est destinée à l'évaluation fonctionnelle, pas à une migration immédiate de tes expériences de production.


## RC2 — JavaScript personnalisé

- `application/javascript` et `text/javascript` : exécution dans une vue isolée, avec `element` comme élément DOM natif. HTML avec balises script : bouton d'activation explicite.
- AnyWidget : `_esm`, `_css`, `initialize`, `render`, nettoyage de vue, signal d'abandon, `model.get/set/on/off/save_changes/send`, traits synchronisés, messages `msg:custom` et buffers binaires. L'initialisation est propre à chaque vue ; les vues synchronisent leur état via le même modèle Python.
- **Enable JS (offline)** : CSP sans import HTTPS ni requête réseau normale. **Enable JS + HTTPS** : autorise modules et requêtes HTTPS, avec confirmation. N'autoriser que du code de confiance ; la sandbox limite l'accès à Graphimo mais ne constitue pas un environnement d'exécution de code hostile. Le mode HTTPS peut transmettre les données du widget à des services externes. Le code Python du projet lui-même n'est pas sandboxé.
- Les widgets sont désactivés pendant l'exécution du graphe ; ils ne sont pas automatiquement rejoués dans les snapshots historiques. Limites de 8 Mio par état/message, 32 messages personnalisés conservés. Les mises à jour en arrière-plan sont relevées par le polling lorsque le noyau est libre.
- Les bundles ESM autonomes et les modules HTTPS sont pris en charge par le code de l'hôte. Les imports npm nus, les modules AMD/RequireJS classiques, les bibliothèques nécessitant les globals de JupyterLab, les inline event handlers HTML et les protocoles AFM avancés ne sont pas universellement pris en charge.
- Pour retrouver le nouveau showcase si tu as réutilisé le dossier RC1, crée un autre dossier : `python -m graphimo_core.showcase workspace-rc2` puis `./launch.command workspace-rc2/showcase.py`. Ne supprime pas ton ancien projet.

Tests : `python -m pytest -q tests/test_custom_widgets.py`. Le test AnyWidget réel exige `anywidget` et `ipywidgets` ; le test navigateur exige Playwright (`pip install -e '.[test]'`, `python -m playwright install chromium`).

### Agents Python

Avec `from graphimo_core.client import Canvas`, commencer par `c = Canvas("agent", port=8770)` puis `c.brief("mesures")`. Chercher dans `functions` et `library` avant de créer. Pour inspecter une seule fonction, appeler `c.brief(id_bloc, source=True)`. Dans `blocks`, une liaison est une paire [identifiant source, index de sortie]. Les expressions longues sont abrégées sans `source=True`.

- `c.reuse("mesures", role="source")` ajoute une instance locale. Pour importer un composant partagé, préciser `scope="Project · Travail", linked=True`. Sans lien, l’insertion depuis une bibliothèque crée une copie.
- `b = c.create("def total(x): return sum(x)")` refuse les noms existants. `c.connect(a, b, "x")` protège les entrées occupées. Vérifier la liaison avant de demander `replace=True`.
- `c.apply("run", id=b)` puis `c.wait(compact=True)` donnent les statuts. Ne transmettre au modèle que les lignes utiles. `c.publish("total", scope="Personal")` publie sur demande.
- `brief()` et `read()` adoptent la révision lue. Après un conflit HTTP 409, relire et réconcilier les changements avant toute nouvelle écriture.

#### Rôle visuel des blocs créés par un agent

À la création d’une instance Python, indiquer son rôle dans `canvas.apply("edit/add", function="mesures", role="source")` ou `edit/upsert_node`. Les valeurs de `canvas.read()["block_roles"]` sont `source`, `function` (par défaut), `table`, `chart` et `sink`. Pour une instance existante, utiliser `canvas.layout(id=ident, x=x, y=y, role="chart")`. Ce choix reste dans le canvas et ne modifie pas le programme Python.

### Développement local

`graphimo workspace --dev --addon-dir /chemin/extension` lit les ressources du frontend sur disque à chaque rafraîchissement. Le dossier de confiance contient un `manifest.json` tel que `{"id":"local","entrypoint":"./addon.py"}`. Le module `addon.py` expose le même `id`, les hooks et éventuellement `web_dir`. Les imports relatifs sont possibles. Pour fournir des blocs depuis la bibliothèque, définir `component_dir = Path(__file__).parent / "blocks"` dans l’addon. Chaque fichier `nom.py` de ce dossier en lecture seule contient une fonction autonome `nom` avec ses imports dans le corps. L’insertion copie le code dans le programme, qui reste utilisable après désactivation. Le hook facultatif `close_canvas(root)` libère les ressources serveur propres au dossier du canvas à sa fermeture, dans l’ordre inverse des dépendances. Une réinitialisation du kernel ne ferme pas le canvas. Les changements Python nécessitent un redémarrage. Même sans `--dev`, actualiser la page ou utiliser Addons → Reload interface recharge les fichiers visuels compatibles sans arrêter le kernel. Une modification incompatible du protocole nécessite une mise à jour du serveur.

Pour un ancien canvas contenant `from graphimo_web.controls import slider`, fermer le canvas puis lancer `python -m graphimo_core.migrate chemin/main.py`. La modification se fait dans l’historique d’édition du fichier principal et peut être annulée. Les modules importés séparément et les autres API des anciens addons demandent une vérification manuelle.
