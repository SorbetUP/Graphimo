# Ordre de travail — interface Graphimo Web

Ce fichier est la seule source de vérité pour les agents qui travaillent sur
l'interface. Une tâche par commit, une vérification par itération, aucune
initiative hors périmètre.

## Où

- Dépôt : `/Users/sorbet/.zeron/worktrees/graphimo/spec-v2/graphimo-web`
- Branche : `sb/graphimo-spec-v2` (worktree de `/Users/sorbet/.zeron/worktrees/graphimo/spec-v2`)
- Interface : `graphimo_web/web/` (`index.html`, `style.css`, `app.js`, `renderers.js`, `outputs.css`)
- Moteur : `graphimo_web/*.py`

## Règles non négociables

1. **Une tâche = un commit**, message `iteration(<critère>): <ce qui change>`,
   avec la gate mesurée dans le corps et une ligne « not done » honnête.
2. **Gate** avant chaque commit :
   `.venv/bin/python -m pytest -q` doit rester à
   `119 passed, 6 skipped, 1 failed` (l'échec `test_capabilities_showcase_...`
   est pré-existant et hors périmètre). Une branche partie de `0be23b9`, avant
   `tests/test_run_phase.py`, voit `113 passed` : c'est normal, l'écart est ce
   fichier de test. Toute autre baisse est un échec de la tâche.
3. **Ne jamais éditer un notebook servi par le serveur** : `edit/binding` écrit
   dans le fichier source. Pour tester, copier le notebook dans `tmp/`.
4. **Périmètre fichier** : ne modifier que les fichiers listés par la tâche. Pas
   de reformatage, pas de renommage, pas de « nettoyage » opportuniste.
5. **Preuve rendue** : toute affirmation d'interface se vérifie par une capture
   Playwright ou une assertion DOM, pas par lecture de code. Le script de capture
   se met dans `tmp/`, pas dans le dépôt.
6. **Serveur de travail** : `launchctl remove com.graphimo.spec2` puis
   `launchctl submit -l com.graphimo.spec2 -- /bin/sh -c "cd <dépôt> && PYTHONPATH=. .venv/bin/python -m graphimo_web examples/demo.py --port 8770"`
   (ou `--port 8771` pour ne pas gêner le serveur de la personne).
7. **Tokens** : couleurs, rayons et ombres viennent de `style.css` (`--primary`,
   `--muted`, `--line`, `--surface`, `--bg`, `--shadow`, `--radius…`). Aucune
   valeur codée en dur qui ne soit pas un pas de 2 px.

## État au 10 décembre

| Tâche | Commit | Ce qui est vérifié |
|---|---|---|
| T1 + T2 chrome du bas | `cbcd3f8` | flèches SVG sans texte, `bottom: 900` et rayon bas 0 sur dock / historique / Logs, `#more-menu` recalculé |
| tiroir droit | `888ec43` | `#logs` `bottom: 900`, rayon bas 0, hauteur 892 |
| T3 en-têtes | `32c917a` | onglet `Code` à (1105, 18.5) dans les deux modes, caméra identique |
| T4 + T5 bloc | `57720c4` | bande intérieure (0 px hors forme), 4 coins à 11 px, plus de glyphe de rôle, `running` animé, états en teinte |
| T4/T5 suite | `d57d93a` | le mot d'état est `sr-only`, le test lit la teinte |
| T6 Group Block | `f76faf5`, `74cadb9` | `group_inputs` relié au premier bloc, entrées/sorties réelles, un groupe rend ce que ses blocs produisent |
| T7 palette | `b9c51b5` | 15 cartes, 5 sections, filtre instantané, état vide, `Entrée` place, récents |
| T8 redimensionnement | `d84bde2` | poignée 12×12 visible, 0 intersection avec les ports, taille persistée après reload, flèches ±8/±32, Échap |
| run visible | `5733b30`, `501ae7e` | `phase` et `queued` servis par le moteur, dock « starting the Python kernel » à 43 ms, blocs `queued` puis `valid` |
| dialogs | `51c3195` | plus aucun `prompt()`/`confirm()` natif (nom de groupe, suppression, reset, MetaBlock) |
| ports | `844872b` | plus de `?` nu, plus d'expression Python brute sur une ligne de port |
| T9 MetaBlock PyTorch | `e2a659c` | rendu par 10 familles, formes sur nœuds et arêtes, blocs composés (`xN`, anneau, `Open`), diagnostics en clair, légende |
| dialogs `meta.js` | `afda516` | plus aucun `prompt()`/`confirm()` dans `meta.js` (`ask()` partagée dans `dom.js`) |
| export JSON | `df9a2ff` | bouton `Export graph JSON` dans `#more-menu`, téléchargement `<nom>-graph.json` |
| mini-carte + snapping | `2794885` | `#minimap` cliquable/draggable en bas à droite + aimantation 30 px quand `grid` actif |
| tests | `312a791` | `test_showcase_root_fit_keeps_three_incoming_wires_ordered` synchronisé sur rAF, garde `importorskip` sur `capabilities_showcase` |
| polish UI | `bd8eb9f` | flèches SVG dans le dock MetaBlock, icône `arrow` pour `.node-open`, `Skip to connections` masqué hors focus clavier |
| comparaison | `fc6f876` | clic sur `×n · durée · changed` déplie/replie le résultat du run précédent (`/api/snapshot`) |
| contrôles affichables | `ca63ca6` | `from graphimo_web.controls import slider` affiché dans les sorties du bloc, valeur lue en aval sans relancer le bloc déclarant |
| Torch Canvas + ByHand | `9957e84`, `505f505`, `7688fda`, `b8bc621` | workbench 3 volets avec code PyTorch en direct, nœuds typés compacts + `params` + `shapes OK`, couches & non-linéarités personnalisées (`custom_layer` / `custom_activation`), zoom sémantique ByHand (`overview`/`normal`/`detail`) & breadcrumbs |
| base graphique ByHand | `900af71` | en-tête et panneaux latéraux collés sans écarts, code PyTorch coloré syntaxiquement, nœuds pastel ByHand épurés (ports simples masqués), libellés palette lisibles |

Gate verte : `142 passed, 7 skipped, 0 failed`.

## Tâches, par ordre de priorité

### T1 — La barre d'historique : des flèches, pas des libellés

Aujourd'hui : `↶ Undo | Redo ↷` (glyphes + mots). Voulu : **deux flèches
classiques**, comme un navigateur, sans texte.

- glyphes de flèche nets (SVG inline ou `→`/`←` dans un `svg`, pas les `↶`
  courbes actuels) ;
- `aria-label` conservé (`Undo`/`Redo`), `title` avec le raccourci ;
- état désactivé lisible (opacité + couleur `--muted`), survol discret ;
- pilule de la taille du dock, alignée sur la même rangée.

Critère : capture de la pilule à vide et avec un undo disponible ; aucune
chaîne « Undo »/« Redo » visible à l'écran.

### T2 — Le bas de page est collé au bord

Le dock, la pilule d'historique, le bouton Logs et le tiroir de droite sont à
`bottom: 8px` (`--inset`) : ils flottent au-dessus du bord et laissent voir le
canvas en dessous. Mesuré sur la version actuelle, à 1440×900 : `bottom = 892`
pour les trois, alors que la personne qui utilise l'app demande qu'ils soient
« collés au bas de la page ».

- `bottom: 0` pour le dock, la pilule d'historique et le bouton Logs ;
- `bottom: 0` pour le tiroir de droite (`#inspector`, `#logs`, `#library`) ;
- les rayons du bas passent à 0 et la bordure basse disparaît : le panneau a
  l'air posé sur le bord, pas posé dessus ;
- `--inset` reste la marge gauche/droite et le haut ;
- les quatre éléments partagent la même ligne de base (900 exactement à
  1440×900) ;
- le menu `⋮` s'ancre à partir de la hauteur réelle du dock, plus à 56 px.

Critère : `getBoundingClientRect().bottom == innerHeight` pour chacun, rayon bas
calculé à `0px`, capture de la bande du bas.

### T3 — En-têtes « Code » et « Logs » : une seule interface

Dans le tiroir, l'en-tête du code et celui des logs n'ont ni la même structure
ni le même alignement (les onglets passent de gauche à centré).

- un seul en-tête, mêmes positions, mêmes tailles, mêmes onglets ;
- les onglets `Code | Logs` au même endroit dans les deux modes ;
- aucun saut de mise en page en basculant.

Critère : deux captures (mode code, mode logs) et égalité des rectangles des
onglets et du titre.

### T4 — Le bloc : la bande de couleur fait partie du bloc

La bande de rôle est un `::before` posé **par-dessus** le bloc, avec un rayon qui
ne suit pas les coins : c'est le défaut le plus visible.

- la bande devient une bordure intérieure (ou un fond dégradé) qui respecte le
  rayon, sans dépasser, sans être peinte au-dessus du contenu ;
- coins cohérents : plus de mélange « carré à gauche, arrondi à droite » ;
- aucun pixel de la bande hors du bloc.

Critère : capture d'un bloc à zoom 200 % ; pas de bord irrégulier, rayon
identique aux quatre coins.

### T5 — L'état d'un bloc : teinte et animation, pas de badge

Le badge `● valid` / `state` avec sa pastille est jugé inutile et laid.

- l'état ordinaire ne s'affiche plus ; un bloc valide est silencieux ;
- `running` : pulsation douce de la bordure ou du fond du bloc ;
- `error` : bordure rouge persistante (déjà partiellement là) + le bloc reste
  lisible ;
- `stale` : teinte très légère, sans texte ;
- l'icône de rôle à gauche de chaque bloc est retirée : la couleur suffit.

Critère : captures `valid`, `running`, `error` ; le texte « valid » n'apparaît
nulle part dans le DOM.

### T6 — Group Block : les bords et l'entrée

`group_input` n'a aucune connexion interne et ne sert à rien ; le bloc groupe
n'affiche ni ses entrées ni ses sorties.

- `group_input` est relié au premier élément du groupe, ou supprimé si le
  groupe expose directement ses entrées ;
- un groupe ouvert montre ses entrées (celles de l'entrée) et ses sorties
  (celles de la sortie) ;
- aucun port orphelin.

Critère : capture d'un groupe fermé et ouvert ; chaque port affiché correspond à
une arête ou à une entrée/sortie réelle.

### T7 — Ajouter un bloc : une palette digne de ce nom

Aujourd'hui : une liste plate. Voulu : une palette de blocs par type, avec
recherche réelle, sections et blocs par défaut utiles.

- sections : `Source` (note Markdown, constante, lecture de fichier), `Calcul`,
  `Affichage` (figure, table, contrôle), `Groupe`, `MetaBlock` ;
- recherche par nom et par type, filtrage instantané, `Entrée` place le bloc
  sélectionné ;
- le bloc « note Markdown » existe vraiment et s'affiche sur la carte ;

Critère : capture de la palette filtrée par `mark` ; le clavier suffit à
sélectionner et placer.

### T8 — Redimensionnement des blocs

Le redimensionnement est bancal : poignée peu visible, sauts, taille non
persistée.

- poignée visible au survol, curseur correct, taille minimale, pas de saut ;
- la taille est persistée (`layout`) et revient au rechargement ;
- la hauteur automatique reste possible (contenu qui grandit).

Critère : enchaîner trois redimensionnements et recharger ; tailles identiques.

### T9 — MetaBlock PyTorch : des blocs de couches, façon torch-canvas

Le générateur et les shapes existent déjà (`graphimo_web/addons/pytorch/`).

- chaque couche devient un nœud lisible avec son nom, sa forme et son type, dans
  l'ordre du graphe ;
- couleurs par famille (linear, conv, norm, activation, attention…) prises dans
  les tokens ;
- arêtes annotées de la forme qui circule ;
- pas de refonte du moteur : uniquement le rendu.

Critère : capture d'un MetaBlock à trois couches ; chaque nœud affiche sa forme.

## Ce que personne ne fait sans accord

- Toucher au moteur (`source.py`, `kernel.py`, `project.py`) hors d'une tâche
  qui le nomme.
- Changer la structure de `state` ou des noms de champs exposés au front.
- Modifier `examples/demo.py` ou `workspace/`.
- Réécrire un fichier entier pour « améliorer » un détail.
