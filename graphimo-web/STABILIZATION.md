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
- Protection optimiste des éditions de fonctions, des gestes de déplacement et des commandes agent. Une course entre processus indépendants reste possible entre vérification et écriture. Historique des modifications internes d’un addon distinct de celui du canvas.
- Aucune validation sur matériel tactile, Firefox ou WebKit. Un avertissement de dépréciation Starlette TestClient.
- Suite finale sur 7c51487 — .venv/bin/python -m pytest -q --tb=short --durations=5, 173 réussis en 263,35 s, aucun ignoré. git diff --check propre.
