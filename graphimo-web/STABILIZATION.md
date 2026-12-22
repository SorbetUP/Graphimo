# Graphimo · stabilisation

Agents · Canvas.brief, create, reuse, connect, publish et wait(compact=True). Sur 100 appels example reliés en chaîne sans historique, GET local, médiane de 5 lectures après une chauffe, JSON compact UTF-8. Complet 88 537 o / 8,14 ms, résumé 8 891 o / 2,48 ms, ID 00000063 302 o / 1,65 ms, suivi 105 o / 0,93 ms. Pas de mesure des tokens LLM. Test Chromium de réutilisation liée, collisions, conflit et exécution dans test_agent_feedback_fixes.py.

Interactions quotidiennes
- History → Runs → … · filiation, annotation, comparaison au parent et checkout avec résultats facultatifs. Canvas.lineage(), annotate(row, **fields), checkout(id) avec contrôle session/révision/base et journal agent. 11 tests ciblés réussis, dont conflit humain-agent, deux branches, rollback et sliders. 8770 vérifié en lecture seule sur trois runs. Aucun engagement de reprise intégrale des poids.
- Interface · Actualiser ou Addons → Reload interface recharge HTML/CSS/JS sans --dev. Incrémenter graphimo-api et API_MARKER ensemble pour une rupture du contrat HTTP. Chromium sans addons pendant calcul, PID et objet conservés, repli sur interface précédente si protocole incompatible. 8 tests ciblés réussis. Deux parcours test_canvas_navigation attendent encore Canvases, retiré en 6a05847.
- Chromium : câbles par clic et glisser dans les deux sens, undo, slider autonome interactif sans remplacer un autre bloc, renommage Python local, grille/thème et outils avancés dans Settings, gestion des addons flottante. Pas de renommage automatique dans les modules importés.
- Settings → Python par canvas, enregistré côté machine. Chromium sans addons : sys.executable Miniconda base avant/après redémarrage (1,60 / 1,03 s affichées). Nécessite ipykernel et cloudpickle. Pas d’activation de scripts Conda.
- Catalogue Qwen côté serveur, 156 entrées, 838 ms à froid puis 24/23 ms à chaud, hors rendu. Test des connexions par code, reconstruction manuelle complète non validée. Restent cadres sur canvas, chargement des aperçus préexistants, bibliothèque et DVC automatique.

Priorité régressions, optimisations suspendues (~52 ms/petit bloc, précédente mesure).
- 8770 exécutait encore graphimo_web. Chromium avant relance : 404 iframe byhand.pytorch et deux JS xterm. Après relance graphimo_core, Sequential ouvert, code visible. Anciennes pages encore en 401 à recharger.
- Huit imports slider dans deux canvas sauvegardés puis migrés. À l’ouverture serveur, sauvegarde source avant migration des imports directs. Chromium sur ancien canvas : Run puis clavier 1 → 2. Python -I -S testé. Autres formes d’import et restauration d’anciennes sources à auditer.
- Présentation via More → Presentation. Chromium : plein écran, navigation, Markdown, déplacement, sauvegarde et réouverture. Reste à vérifier images, formules, tous les pipelines, installation neuve et mise à jour complète.

Branche sb/graphimo-spec-v2, départ 14dafba. Tests sur projets temporaires.
Suite lancée au départ — 157 réussis en 255,46 s. Les serveurs enfants ont pu lire des changements pendant la suite.
Référence Chromium 1280 × 720 — canvas, bibliothèque et logs avant modification.

## Suivi depuis c151725 — cases ouvertes jusqu’à validation complète

- [ ] A · Mesures avant puis après chaque lot, M4 Max, temps, CPU, RSS, stockage. Python/Core/addons, fonctions courtes, graphes connectés 100/500/1000 avec pan/zoom/sélection, 130 canvas, volumes 3D, 100k mesures, entraînement avec/sans observation, repos et cycles.
- [ ] B après A · Séparer objets vivants, aperçus disque, périmés et absents. Tester reprise sans recalcul, PID, zoom, sélection, groupes, panneaux, éditeurs, curseurs, brouillons MetaBlock, conflit agent.
- [ ] C après A · Unifier stockage .components et couches apprises, migration, dossiers personnel/projet/canvas, CRUD, aperçu, lien par import et copie, versions historiques. Deux canvas BodyPart, couche/loss/prétraitement, Python seul et sans addons.
- [ ] D après B · URL courtes, retour/avance, navigation sans rechargement, cache borné, aperçu pendant calcul, 130 canvas sans fuite.
- [ ] E après C · Registre unique, hooks et nettoyage, gestion GUI des dossiers, paquets et configuration, erreurs et dépendances. Tester extension locale bloc/vue/composant et extension PyTorch.
- [ ] F après B–E · Optimiser vue, transfert, rendu/routage, mutations, sérialisation, historique et déduplication selon A.
- [ ] G après F · Historique Python, comparaisons, variantes, restauration, DVC, PyTorch, monitoring, présentation et interactions agent/humain. Suite finale sur commit figé, rapport et push.

### Depuis 7bfe8e2
- E · component_dir fournit des fonctions autonomes en lecture seule. Chromium test_local_component_lifecycle 9,29 s, ajout dans Addons, redémarrage, insertion, résultat 42, modification JS et rechargement, désactivation, redémarrage, résultat 42, retrait et Python -I -S. Registre réutilisé par canvas et par processus kernel, fermeture inverse close_canvas(root) isolée et idempotente. 18 tests ciblés puis 4 contrôles après mutualisation des observateurs kernel. Reste la configuration par addon.
- A/F · bench_daily.py --short sur M4 Max, 100 appels indépendants sum(range(10)), cinq exécutions forcées, médiane des quatre chaudes avant/après réutilisation des dépendances. Python 0,02/0,02 ms, Core 5249/5246 ms, addons 5236/5372 ms. Aucun gain global établi. CPU parent cumulé Core 7,00/7,05 s, RSS parent 57/56,9 Mio et enfant 145,6/145,6 Mio, stockage 636229/636307 octets. Repos deux secondes sans navigateur 0–0,1 % CPU. Trois tests parallélisme et provenance réussis.

### Depuis 1be8f2d · M4 Max
- B–C · Agent réel face à un brouillon Chromium, import Python partagé ou copie depuis les bibliothèques parentes. Liens symboliques relatifs, duplication matérialisée, déplacement refusé si la cible changerait. Test BodyPart sans addons, source historique conservée, modification de même taille et date, Python -S. Reste la gestion unifiée et le partage par import des classes apprises.
- D · Correction du 409 pendant un retour navigateur, attente bornée 500 ms des requêtes en cours. Chromium 130 canvas, calcul, aperçu, PID, redémarrage, précédent/suivant et lien direct. Les transitions rechargent encore la page.
- A/F · bench_scale.py, un processus Core sans addons. 130 canvas issus d’une vraie exécution, deux tours après modification 1,776/1,740 s, RSS 96,5/96,8 Mio, zéro enfant en fin de tour. Avant indexation 1,792/1,746 s et 97/97,3 Mio. Journal JSONL synthétique 100k mesures 9,77 Mo, ouverture 193 → 210 ms, RSS 156,7 → 156,5 Mio. Première page du dernier run, médiane 31 lectures 6,632 → 0,009 ms. Chargement intégral encore présent. 18 tests progress.
- bench_scale.py --torch CPU 1 thread. 10 contrôles sur cubes float32 256³ avant/après NumPy 336/336 ms, PyTorch 14/24 µs (compteur de version), mutation détectée. MLP 200 pas Adam, médiane de 3 séries sans/avec observation tous les 10 pas, 37,77/45,44 → 37,87/44,77 ms, sorties identiques, RSS final 458 Mio. Hors stockage des échantillons, GPU non testé. Restent les autres charges A, gestion complète C/E et parcours G.

### Suite depuis bee7682 · M4 Max
- B · Brouillons MetaBlock en conflit retrouvables après plusieurs rechargements (Chromium, deux conflits simulés sans nouvelle exécution). Reste le parcours simultané humain/agent complet.
- C · Publication explicite depuis le sélecteur vers les dossiers communs, écriture exclusive atomique Python et addon, contrôle de révision. Chromium et tests de collision. Copies indépendantes uniquement, imports partagés et gestion graphique commune restent ouverts.
- E · Ajout/retrait de dossiers de confiance dans Addons, préférence utilisateur hors projet. Découverte au redémarrage, sans suppression des sources. 10 tests navigation/extensions. Reste le cycle complet d’un addon bloc/vue/composant.
- F · bench_canvas.py Chromium sans addons, un passage avant/après routage et sélection, deux dépendances précédentes si disponibles. Pour 100/500/1000 blocs, 197/997/1997 fils vérifiés. Chargement ms 462/6447/24436 → 237/868/2128, sélection totale ms 166/3111/12026 → 31/113/202. Pan sur 60 images ms/image 8,45/10,04/19,24 → 8,41/9,64/18,75. Zoom sur 30 images 8,11/9,98/20,89 → 8,30/11,09/21,08. RSS serveur Mio 71,5/76,4/88 → 69,8/76,5/88. Pas de gain établi sur le zoom. 5 tests interactions et géométrie.
- A · bench_daily.py, somme de 1M entiers, Python/Core/addons, médianes de 4 exécutions chaudes ms 7,03/51,01/50,67 → 7,02/47,68/47,42. RSS parent Mio 23/53,4/49,4 → 23,2/48,7/49,2. CPU parent s 0,08/0,238/0,219 → 0,08/0,202/0,216. Une série, hors CPU enfant. Restent les autres charges A, D et G.

### Lot partiel depuis c151725
- B · Aperçus sauvegardés chargés à la demande sans recréer les objets, brouillon et sélection de texte du modèle. Tests Chromium de reprise et navigation. Restent les conflits répétés et la validation combinée de tous les panneaux et vues.
- C · Dossiers communs, migration au premier accès des entrées apprises avec sauvegarde .bak, priorité au canvas puis aux ancêtres puis au personnel. Empreinte vérifiée à l’insertion. Restent gestion graphique unifiée, publication, imports et validation BodyPart.
- F · Project.view, M4 Max, médiane de 6 appels sur chaînes 100/500/1000 blocs (99/499/999 liens). Avant → après en ms 2,10 → 1,14 / 10,99 → 5,91 / 22,33 → 11,83. RSS Mio 60,9 → 65 / 66,2 → 68,3 / 75,7 → 75. Taille JSON inchangée. Hors rendu, graphes denses et charge kernel.
- Tests ciblés sur copie isolée, Core et navigation 37 réussis, bibliothèques et architecture 8 réussis. Changement de couche concurrent reproduit puis test réussi. A–G restent ouverts.

## Depuis b6e2287

- Distribution graphimo-core, commande graphimo, imports graphimo_core. Environnement dédié au canvas, le prototype parent possède ses propres modules. Migration explicite des imports directs de contrôles, lecture des anciens Slider. Fichiers et manifestes historiques inchangés.
- Registre graphimo.addons et manifestes pour actions, observateurs et métriques. --addon-dir charge du code local de confiance. --dev relit le frontend, le Python exige un redémarrage. URL par identifiants de canvas, groupes et modèle. Sélection, panneau, brouillon de fonction et caméra locaux. Lecture du Python d’un autre canvas pendant un run.
- Composants .components hérités par dossier, copie indépendante à l’insertion. Recherche commune palette et couches. Indexation des entrées au rendu. Polling au repos 1,95 s, onglet masqué 13 s, calcul actif 650 ms.
- Suite intermédiaire propre en trois lots 86 + 85 + 65 réussis, maximum 159 s, DVC local. Ensuite 7 tests navigateur de recherche et 7 de navigation/mini-carte, lots recouvrants. Migration, restauration, reprise et observateurs PyTorch 12 réussis en 59,89 s. Régression trackpad reproduite et corrigée. Chromium --dev, JS changé avec même PID du kernel, URL et sélection après redémarrage, résultat non valide. Slider intermittent au premier passage, réussi isolément puis en suite.
- bench_daily.py, somme de 1 million, 5 passages forcés. Python 7 ms à chaud, Core 50–53 ms, addons 49–52 ms. Premier passage Core 2,53 s, addons 2,59 s. RSS processus 53/49 Mio, enfant 145/147 Mio. bench_canvas.py, 1 000 blocs sans liens, 493 ms, 15,4 ms/image sur 60 événements synthétiques, tas JS 11,4 Mio, serveur 79,4 Mio. Mesures ponctuelles avant sauvegarde trackpad.
- Restent notamment les composants liés sans copie, l’édition de bibliothèque unifiée, le rechargement Python à chaud, les destinations spécifiques des actions. Aperçu inactif en lecture seule, positions enregistrées à demi-échelle ou rangement automatique, Python sauvegardé et résumés historiques textuels par bloc, sans chargement des objets. Chromium pendant un calcul réel, deux blocs et un lien sur le second canvas, PID initial conservé. Tests de navigation et collections, 6 réussis en 12,17 s, dont récupération et sélection du brouillon local en conflit sans remplacement du code. Pas de mesure de graphe dense ni de migration générale des imports tiers.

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
- Compare runs — nom, note, groupe, recherche et filiation. Diff Python et sélection des blocs modifiés sur le canvas. Comparaison sur abscisses communes, métriques par étape, XY JSON croissant et Plotly scatter simple linéaire. Unités déclarées uniquement. Historique non paginé, dernière valeur par étape.
- GraphimoClient.query, annotate, series, variants(id, cases, group=…). Chaque variante repart des bindings initiaux du bloc, un callable reçoit le manifeste précédent. Dernière variante sur le canvas. Même kernel et fichiers externes. Le client pilote la séquence et s’arrête sur échec.
- Addon optionnel graphimo_web.addons.dvc — extra dvc, dépôt DVC existant. track(path, step=…) publie le pointeur, materialize(pointer, destination) utilise le cache local. CLI 3.67.1, récupération après échec et réouverture. Pas de purge automatique.
- CPU/RSS kernel via psutil si présent, jusqu’à 512 points par run. graphimo_web.addons.pytorch.diagnostics.observe(model, optimizer, every=10) publie les appels échantillonnés (16 couches, 256 valeurs par tenseur), formes, RMS, temps hôte et mémoire accélérateur. Glyphes ByHand dans les étapes archivées. MPS testé 3 pas, CUDA/ROCm non disponibles. CPU 300 pas SGD 32→64→8, médiane 7 essais, 28,52 ms sans sonde et 33,76 ms avec sonde hors affichage et disque.
- 100 manifestes synthétiques identiques sans calcul, 3 objets, 140,1 ms écriture et 4,1 ms liste. 4 tests sans addons dont pipeline et export. Tests Chromium avec interruption, sélection sur canvas, 3 courbes, variantes et diagnostic Linear.
- Régression Logit Lab corrigée. Les réglages initiaux du preset suivent son insertion dans undo/redo. Suite complète f679df5 avec DVC 3.67.1 et PyYAML temporaires, 202 réussis en 335,63 s, aucun ignoré, avertissement Starlette TestClient. Serveur utilisateur non redémarré.

## Python autonome et observation · 471a111

- Clic droit → Run variants (JSON, $previous.epoch reprend la dernière métrique epoch). Bindings initiaux à chaque cas, dépendances valides réutilisées par défaut. Chromium vérifie 2 cas dépendants, 7 séries et leur téléchargement JSON. Superposition sans plafond fixe, sélection et chargement encore côté navigateur.
- Observe… par bloc, configuration observers.json enregistrée dans le manifeste, checkout et undo/redo. Extensions graphimo_web.observers, GRAPHIMO_DISABLED par identifiants séparés par des virgules. DVC optionnel sur chemins déclarés, cache local, contrôle stat des fichiers, dossiers recalculés. Données externes à matérialiser explicitement. Manifestes illisibles exclus de la liste.
- byhand.pytorch sur modèle passé en entrée, every pour les échantillons, checkpoint_every pour les .pt. Adam CPU interrompu à 2, reprise manuelle après réouverture, paramètres identiques au pas 3. Poids, optimiseur, RNG torch, sans scheduler ni chargeur de données. CUDA/ROCm non vérifiés. Deux scripts identiques exécutés avec et sans Graphimo (-IS), 3 tests Core sans addons.
- 3 000 manifestes synthétiques, 120 000 étapes, chargement 203 ms, liste 99 ms, lecture des 3 000 séries 122 ms hors HTTP. Index en mémoire, historique non paginé.
- Suite complète 471a111 avec DVC, 207 réussis en 374,04 s, aucun ignoré, avertissement de dépréciation Starlette TestClient.

## Science et sorties riches

- scikit-learn optionnel dans science/full. PCA et régression logistique testées en Python isolé et Core sans addons. HTML scripté replié avec aperçu texte pour les anciens et nouveaux résultats. Chromium et kernel, 208 tests réussis, 3 ignorés à 7e4f05c.

## Exécution et réutilisation · 4ff2682

- Run variants piloté par le serveur. Chromium fermé au premier cas, deuxième cas dépendant terminé, interruption testée séparément. Noyau neuf sur option, fichiers partagés. Pas de survie à l’arrêt du serveur. Les callbacks du client Python nécessitent encore ce client.
- Compare runs → Download experiments JSON. Sept expériences analysées avec Python -IS, sources regroupées par identifiant, séries et références aux résultats sans binaires. Les anciens programmes important directement graphimo_web restent dépendants de ce module.
- Observe → dvc avec inputs, outputs et remote facultatif. Fichier .dvc natif par étape, checkout testé, transfert de 1 Mio entre deux caches via remote sur disque. Réseau non testé. Empreinte stat des sorties, suppression détectée au prochain run et à la restauration. Dossiers recalculés.
- PyTorch CPU, 20 couches explicitement sélectionnées, entrées et proportion de zéros échantillonnées. states accepte les noms des arguments dotés de state_dict (scheduler testé). Capture après optimizer.step, avant un éventuel scheduler.step. Reprise manuelle. CUDA, MPS et ROCm non testés ici.
- Monitoring partagé entre logs et historique, threads si disponibles. Journal de 151 métriques relu avec noms longs. Les étapes restent bornées à 4 Mio.
- Mutations de buffers numériques, deux passages sur vue partagée sans accumulation. Médiane sur 7 lectures SHA-256, 33,4 ms pour 64 Mio contigus et 39,5 ms pour 32 Mio non contigus, deux lectures par appel. Objets opaques toujours partiellement observables.
- Validation 4ff2682 sur copie propre avec CLI DVC temporaire et PyYAML dans la venv. 218 tests réussis en trois lots parallèles (61 + 74 + 83) en 151,94 s, aucun ignoré, avertissement Starlette. Six tests ciblés sans addons à d4f40f3. Serveur 8770 non redémarré.

## Consolidation · fa3c9f2

- 224 tests réussis, aucun ignoré, copie propre en trois lots (87/62/75, maximum 151,50 s, avertissement Starlette). Chromium, DVC local, reprise Adam CPU, dépendances des addons, historique Python -IS et undo/redo. Wheel vérifiée, anciennes commandes conservées.
- 130 canvas sans addons, liste 6,4 ms, ouverture API 14,4 ms. Serveur au repos 67,7 Mio RSS, 0,1 % CPU sur une seconde, aucun enfant. Après automatisation 74,4 Mio + kernel 144,4 Mio. Résultat 49995000 identique sous Python -IS. Mesures ponctuelles.
- Checkpoint après optimizer.step, RNG Python et NumPy global si chargé, reprise manuelle.

## Collection et usages quotidiens · 95d5b55

- Copie propre, suite complète en trois lots parallèles 85 + 85 + 64, soit 234 tests réussis sans échec ni omission, maximum 153,58 s, avertissement Starlette. Inclus Logit Lab autonome et Graphimo, reprise après interruption, tests Chromium, cycle installation/mise à jour/désinstallation dans une venv jetable. Wheel construite et installée hors ligne.

- Collection par défaut, arborescence latérale, recherche, adoption d’un dossier avec historique ou copie d’un .py Graphimo. Une app active, assets réutilisés, onglets périmés refusés. Préférences par canvas à la réouverture, wheels locales approuvées et contraintes de versions. Addons de confiance dans le processus, sans sandbox.
- Stockage local conservé, liens physiques par empreinte dans la collection. Nettoyage testé sur deux magasins. PyTorch CPU, état Linear 4096² de 67 126 997 octets enregistré en 107 puis 77 ms, même inode et matérialisation privée vérifiée tenseur par tenseur. Les fichiers d’index peuvent subsister après suppression manuelle d’un dossier.
- 130 copies d’un canvas d’automatisation, 5 runs authentiques copiés et un fichier partagé de 32 Mio. 20 ouvertures API avec lecture de l’historique, médiane 26 ms. RSS serveur 67,4 Mio au départ, 75,3 après navigation, 0,1 % CPU sur une seconde et aucun enfant. Après calcul 82,5 Mio et kernel 142,9 Mio. Tas JS Chromium 4,65 Mio avec arbre ouvert, hors mémoire native. Mesures ponctuelles sur Mac arm64.
- Wheel Core vierge sans NumPy, torch ou DVC, extensions désactivées. Somme 49 995 000 identique sous Python -IS. Liste de 5 000 manifestes dérivés d’un run en 221 ms hors HTTP. Requête locale au lancement du bloc ou sélection figée, JSON vérifié au-delà de 32 Kio. Altération détectée au recalcul et à la restauration.
- Chromium, vues et légendes du projet après vidage du stockage navigateur, placement au clavier, Markdown, import et préférences. DVC natif, suivi, push, suppression du cache, fetch et restauration de 1 Mio via remote sur disque. Apple GPU système via ioreg en 23 ms, NVIDIA simulé, AMD et réseau non vérifiés. Échantillonnage asynchrone espacé de 5 s, runs courts potentiellement sans GPU.
- Limites — navigation latérale modale, déplacement du canvas actif après changement, pas de migration automatique des scripts arbitraires. Présentations liées au projet, vues et images limitées à 8 Mio par fichier, aucune exportation interactive indépendante. Gestion des paquets sans catalogue distant. Mesures sur disque local, sans garantie de reprise universelle.
