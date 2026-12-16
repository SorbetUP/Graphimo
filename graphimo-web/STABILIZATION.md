# Graphimo Web · stabilisation

Branche sb/graphimo-spec-v2, départ 14dafba. Tests sur projets temporaires.
Suite lancée au départ — 157 réussis en 255,46 s. Les serveurs enfants ont pu lire des changements pendant la suite.
Référence Chromium 1280 × 720 — canvas, bibliothèque et logs avant modification.

## Corrections et décisions

- a2789a6, bc0deb1 — deux presets PyTorch déplacés dans l’addon. GRAPHIMO_DISABLE_ADDONS=1 coupe la découverte, y compris les ressources du viewer. Aperçus de ports fondés sur le type Python.
- c3d9c9d, 150ee67, 18a766a — historique extrait de Project. Python, fichiers de groupes et positions vérifiés à la réouverture. 100 étapes, 300 événements d’agents. Ajout et déplacement groupé annulables en un geste.
- 225e9d0 — comparaison de la fonction ouverte à la sauvegarde. Révision du canvas pour les agents et déplacements, contrôle du fichier et des positions sur disque.
- fb7ba95, 7c51487 — publication après écriture du journal, récupération de la version précédente après panne. Les projections historiques et leurs descendants apparaissent périmés.
- 6f46c86 — fonctions locales par défaut. Copie volontaire par clic droit dans ~/.graphimo/library, refus des collisions. Les imports externes restent à la charge du projet.
- 381ad67, cb70aca — export du module autonome de sliders si nécessaire. CSV servi en HTTP local → transformation → régression → prédictions 11 et 13 → PNG, puis réexécution Python isolée. Logit exporté, 40 époques, perte 0,2553, précision 87 %.

## Vérification et limites

- Tests sans dossier PyTorch et avec découverte coupée. Quatre parcours Chromium sans addons réussis. Six PNG identiques octet pour octet au départ et à 7c51487 (clair 1280 × 720, sombre 896 × 822).
- Protection optimiste des éditions de fonctions, des gestes de déplacement et des commandes agent. 1023f26 et 5d1d3f2 — verrou local filelock partagé par les serveurs Graphimo du même dossier, fusion des résultats et rejet des historiques périmés. Un éditeur tiers peut ignorer le verrou. Historique des modifications internes d’un addon distinct de celui du canvas.
- 3786948 — cadrage immédiat lors du changement de panneau. Quatre parcours réussis sur Firefox et WebKit (copies temporaires des tests Playwright avec moteur natif). Matériel tactile non testé. Un avertissement de dépréciation Starlette TestClient.
- Suite sur 7c51487 — .venv/bin/python -m pytest -q --tb=short --durations=5, 173 réussis en 263,35 s, aucun ignoré. git diff --check propre.
- Comparaison Chromium sur 3786948 — cinq PNG identiques sur six. Bibliothèque sombre 896 × 822, 18 pixels différents sur les coins de deux cartes, trois fois de suite. Aucun déplacement de bloc observé.
- Suite sur 3786948 — 176 tests collectés, 176 réussis en trois lots disjoints (17 + 93 + 66) sur les 24 fichiers. Aucun ignoré. git diff --check propre.

## Suivi d'expériences — 2026-12-16

- Déjà couvert : états et sorties en direct, métriques/figures sur les blocs, historique d'artefacts par bloc, comparaison du dernier résultat avec le précédent, empreinte du code et versions des parents, restauration de snapshots, cache du noyau et journaux liés à un `run_id`.
- Manques réels : l'identifiant de pipeline n'était pas conservé dans les snapshots ; il n'existait donc pas de lien lisible entre résultats produits par le même lancement. Corrigé ici : `run_id` persisté sur chaque snapshot, exposé par `/api/state`, visible dans l'historique, le détail de comparaison et l'infobulle de la carte.
- Pas d'ajout de tracker global : Graphimo conserve la composition et l'historique locaux. Les mesures GPU, hooks d'activations, courbes spécialisées et reprises propres à un framework relèvent d'addons ; les snapshots et leurs `run_id` restent le contrat générique.
- Les captures Chromium du serveur actif à 1440 × 900 et 896 × 822 montrent 7 cartes, aucun débordement horizontal et aucune erreur JavaScript. Le `playwright-cli` n'a pas démarré (`playwright-cli: command not found`) ; les vérifications navigateur existantes utilisent Playwright Python.
- Reproduction avant correction : les nouveaux tests échouaient car les snapshots n'avaient pas de `run_id` et l'historique affichait l'ID d'artefact comme ID de run. Après correction : suite complète 176 réussis en 269,32 s, 1 avertissement Starlette ; test ciblé renforcé 4 réussis en 17,32 s. `node --check` et `git diff --check` réussis. `ruff check graphimo_web tests` signale 56 problèmes déjà présents dans plusieurs fichiers, hors périmètre de cette correction.

## Expériences et canvas partagé

- 7100dfd — /api/run et /api/canvas renvoient le run_id. Le journal local rattache l’agent au bloc lancé et à l’exécution. Nom déclaratif, sans compte.
- 1943390 — avant correction, Chromium remplaçait le snapshot par les sorties actives et affichait « Run completed · Run failed ». Aperçu désormais fixe, interruption et échec distincts.
- eea6376, 70cef26 — recherche par exécution ou snapshot dans les 20 derniers résultats par bloc. Comparaison avec le dernier succès sauvegardé via les empreintes existantes. Pas de conclusion sur les valeurs non affichées ni de comparaison si les empreintes manquent.
- 8aabab9 — trois écritures périmées reproduites puis refusées. Contrôle de révision sur le source, la suppression multiple et undo/redo. Les clients directs doivent fournir la révision. Réconciliation manuelle des brouillons.
- Deux lancements agent réels puis inspection Chromium des quatre blocs, conflit pendant une édition humaine, brouillon et ajout préservés. Largeur requise/disponible de la ligne historique en sombre 896 × 822 passée de 297/288 à 288/288 px, clair 693 × 822 à 218/218 px. 25 tests ciblés réussis.
- Limites — les empreintes signalent les écarts sans diff ligne par ligne. Reprendre un entraînement nécessite de sauvegarder son état Python. Utiliser blocs et widgets pour les vues composées, addons pour les sondes matérielles et les représentations internes.
- Suite complète sur 8aabab9 — 180 réussis en 272,33 s, aucun ignoré, un avertissement Starlette TestClient. Syntaxe JS et git diff --check vérifiés.

## Étapes et sorties composées

- b9ee42a — édition de groupe vérifiée avec le même KernelManager et la nouvelle valeur. Éviction des modules du graphe, invalidation prudente des résultats. Le rechargement explicite depuis le disque reste un redémarrage.
- 4b8ae33, 45c0d53 — liste modifiée puis relancée sans accumulation. Détection des conteneurs Python, cycles et références partagées. L’addon PyTorch observe versions des tenseurs, paramètres, buffers et modes. Invalidation en fin de run. Limites sur objets opaques, écritures externes et mutations sans changement de compteur.
- dc1b90f, 8693caf — avec IPython, `display({"application/json": {"loss": loss}}, raw=True, metadata={"graphimo": {"step": epoch}}, display_id="training")`. Chaque affichage marqué est conservé séparément, limité à 4 Mio, sans valider le bloc. Tendances des mesures numériques sur la fenêtre des 20 derniers résultats. Journal local sans purge automatique. 500 écritures directes, 0,451 s, 163602 octets de journal, 500 étapes relues.
- `GraphimoClient.history(id, run_id)`, `snapshot(id, version)`, `compare(id, earlier, later)` et `restore(id, version)`. Comparaison et restauration des succès uniquement. Test Chromium avec interruption, reprise par paramètre epoch, comparaison et restauration sans recalcul, 26 entrées consultées. Sauvegarde des poids et de l’optimiseur à la charge du Python utilisateur.
- de92cae, 5c334e4 — clic droit sur plusieurs blocs pour composer les sorties, sur un bloc racine pour son historique. Curseur manipulé en vue commune, changement de valeur détecté dans les entrées directes. Panneau Artifacts testé dans un groupe. Quatre parcours sans addons réussis, dont pipeline et export Python autonome.
- Suite complète lancée sur 8693caf, 185 réussis en 277,67 s, aucun ignoré, avertissement Starlette TestClient. Correction 5c334e4 pendant la suite, 7 tests ciblés rejoués avec succès. node --check et git diff --check réussis.

## Expériences et canvas · 5d4d2bb

- 8770 — ancien serveur rejetait les positions multiples avec erreur id. Assets du canvas figés au démarrage (redémarrer après mise à jour). Chromium sur copie du projet live, déplacements Qwen4, groupe et bloc Python persistés après rechargement. Réglages graphite, images récentes (8, 2 Mio encodés chacune), étapes, stderr, RSS et temps CPU kernel. Vues multi-sorties nommées par canvas/groupe dans le navigateur.
- GraphimoClient.steps(id, run_id, follow=True), values(id, version), experiments(), experiment(run_id, source=True), compare_runs(a,b). Artifacts → Compare runs, manifestes locaux, export Python des sources capturées. Hors environnement, données externes, dépendances indirectes et état des addons. Pas de purge automatique. 100 000 étapes synthétiques en mémoire, 1 000 lectures de 64 entrées au curseur en 7,7 ms hors HTTP, 100 vues de quatre blocs en 12,6 ms.
- Régression import modifié reproduite (11 au lieu de 21), corrigée sans remplacer le kernel. Gradients PyTorch suivis. SGD CPU interrompu à 3, poids JSON repris sur second canvas aux étapes 4–6, même prédiction finale, changement Linear → MLP et restauration historique vérifiés. État optimiseur, RNG, données et partage entre projets restent explicites. Pas de télémétrie GPU.
- Suite démarrée sur f746c89, 188 réussis en 303,62 s, un avertissement Starlette. Évolutions pendant la suite rejouées par lots ciblés (3 comparaison/groupes, 3 interface, 4 UUID/sessions/interface), 3 sans addons dont pipeline et export. Service 8770 relancé sur 5d4d2bb, 7 blocs.

## Versions de calcul · f679df5

- Un manifeste par exécution, parent automatique, sources et canvas adressés par contenu. Restauration du Python géré, des groupes, des modules/états/layouts des addons capturés et des contrôles. Undo/redo des contrôles et branches, refus des conflits sur les fichiers annexes. Sauvegarde temporaire avant restauration, récupération au démarrage. Résultats de confiance sur demande, rapport des valeurs indisponibles. Imports externes divergents refusés. Mémoire, environnement et données externes non capturés.
- Compare runs — nom, note, groupe, recherche et filiation. Diff Python et sélection des blocs modifiés sur le canvas. Jusqu’à 5 séries, comparaison sur abscisses communes, métriques par étape, XY JSON croissant et Plotly scatter simple linéaire. Unités déclarées uniquement. Historique non paginé, dernière valeur par étape.
- GraphimoClient.query, annotate, series, variants(id, cases, group=…). Chaque variante repart des bindings initiaux du bloc, un callable reçoit le manifeste précédent. Dernière variante sur le canvas. Même kernel et fichiers externes. Le client pilote la séquence et s’arrête sur échec.
- Addon optionnel graphimo_web.addons.dvc — extra dvc, dépôt DVC existant. track(path, step=…) publie le pointeur, materialize(pointer, destination) utilise le cache local. CLI 3.67.1, récupération après échec et réouverture. Aucune gestion des remotes ni de la purge.
- CPU/RSS kernel via psutil si présent, jusqu’à 512 points par run. graphimo_web.addons.pytorch.diagnostics.observe(model, optimizer, every=10) publie les appels échantillonnés (16 couches, 256 valeurs par tenseur), formes, RMS, temps hôte et mémoire accélérateur. Glyphes ByHand dans les étapes archivées. MPS testé 3 pas, CUDA/ROCm non disponibles. CPU 300 pas SGD 32→64→8, médiane 7 essais, 28,52 ms sans sonde et 33,76 ms avec sonde hors affichage et disque.
- 100 manifestes synthétiques identiques sans calcul, 3 objets, 140,1 ms écriture et 4,1 ms liste. 4 tests sans addons dont pipeline et export. Tests Chromium avec interruption, sélection sur canvas, 3 courbes, variantes et diagnostic Linear.
- Régression Logit Lab corrigée. Les réglages initiaux du preset suivent son insertion dans undo/redo. Suite complète f679df5 avec DVC 3.67.1 et PyYAML temporaires, 202 réussis en 335,63 s, aucun ignoré, avertissement Starlette TestClient. Serveur utilisateur non redémarré.

## Python autonome et observation · 471a111

- Clic droit → Run variants (JSON, $previous.epoch reprend la dernière métrique epoch). Séquence pilotée par l’onglet, bindings initiaux à chaque cas, dépendances valides réutilisées. Kernel, fichiers et effets globaux partagés. Chromium vérifie 2 cas dépendants, 7 séries et leur téléchargement JSON. Superposition sans plafond fixe, sélection et chargement encore côté navigateur.
- Observe… par bloc, configuration observers.json enregistrée dans le manifeste, checkout et undo/redo. Extensions graphimo_web.observers, GRAPHIMO_DISABLED par identifiants séparés par des virgules. DVC optionnel sur chemins déclarés, cache local, contrôle stat des fichiers, dossiers recalculés. Données externes à matérialiser explicitement. Manifestes illisibles exclus de la liste.
- byhand.pytorch sur modèle passé en entrée, every pour les échantillons, checkpoint_every pour les .pt. Adam CPU interrompu à 2, reprise manuelle après réouverture, paramètres identiques au pas 3. Poids, optimiseur, RNG torch, sans scheduler ni chargeur de données. CUDA/ROCm non vérifiés. Deux scripts identiques exécutés avec et sans Graphimo (-IS), 3 tests Core sans addons.
- 3 000 manifestes synthétiques, 120 000 étapes, chargement 203 ms, liste 99 ms, lecture des 3 000 séries 122 ms hors HTTP. Index en mémoire, historique non paginé.
- Suite complète 471a111 avec DVC, 207 réussis en 374,04 s, aucun ignoré, avertissement de dépréciation Starlette TestClient.

## Dépendances facultatives · 2026-12-16

- Capture utilisateur : `load_lfw` échouait car le kernel partage l'interpréteur Graphimo et `scikit-learn` n'était pas installé. Le paquet n'était pas inclus dans les extras `science`/`full`. Ajouté à ces deux extras, sans l'ajouter aux dépendances Core.
- Test ciblé : 2 réussis en 12,23 s avec scikit-learn 1.10.0. Le même programme PCA + régression logistique s'exécute dans Graphimo sans addons puis en Python isolé avec un importeur qui refuse `graphimo_web`. Données synthétiques ; le téléchargement LFW n'a pas été lancé.
- Le serveur actif utilise cette `.venv`; le bloc doit être relancé pour reprendre après l'installation du paquet. Les autres dépendances externes des projets restent à installer dans l'environnement Python sélectionné.
- Régression visuelle reproduite avec un objet Python doté de `_repr_html_` : le rendu HTML scripté masquait sa représentation texte, puis ouvrait l'aperçu interactif dans la carte. Graphimo conserve maintenant le texte concis et replie l'HTML interactif derrière « Interactive HTML » ; les sorties historiques sans texte restent inspectables de la même façon.
- Vérification après correction : tests ciblés réels du kernel et Chromium, dont ouverture du panneau interactif. Suite complète sur un worktree propre au commit final : 208 réussis, 3 ignorés, 1 avertissement Starlette en 372,85 s. `node --check` et `git diff --check` réussis.
- L'état live de 8770 confirme `load_lfw`, PCA, le classifieur et l'évaluation `valid`; la sortie du classifieur enregistrée ne contenait que 53,7 Ko de `text/html`. Les sorties HTML scriptées sont maintenant repliées; quand le texte n'existe pas dans l'ancien résultat, une version texte bornée est dérivée du HTML sans scripts/styles. Test Chromium : 2 réussis en 3,53 s. Le rendu HTML reste dépliable explicitement.
