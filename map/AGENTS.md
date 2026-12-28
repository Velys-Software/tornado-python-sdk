# Carte des concepts — tornado-python-sdk

Une ligne par concept du SDK Python de l'API publique TornadoAPI. Tous les SDK partagent ces concepts ; seuls les fichiers changent. Petit dépôt : la carte tient en deux fichiers, sans dossier de
fiches. Le code reste la référence ; chaque ligne cite `chemin:ligne`. L'entrée du
dépôt reste [README.md](../README.md).

## Selon la question

| Question | Aller à |
|---|---|
| Qu'est-ce que X ? | la ligne ci-dessous, puis la source citée |
| Ce nom désigne deux choses ? Quel chemin est encore actif ? | [CONTEXT.md](CONTEXT.md) |
| Que touche un changement de X ? | la source citée et ses appelants ; si la question revient, écrire une fiche (voir Règles) |

## Concepts

Références du client revues lors de l’intégration de la politique des codes d’erreur. Univers : `live` actif, `leftover` résiduel, `ghost` non branché.

| Concept | Ce que c'est | Univers | Source |
|---|---|---|---|
| client | Point d'entrée : clé API, URL de base, délais | live | `tornado_sdk/client.py:310` |
| client-options | Options de construction (URL, délai, nouvelles tentatives) | live | `tornado_sdk/client.py:340` |
| create-job | Création d'un job et ses options (format, résolution, découpe, live, destination) | live | `tornado_sdk/client.py:532`, `:614`, `tornado_sdk/models.py:69` |
| job | Job renvoyé par l'API, avec son statut, ses fichiers et ses avis (`content_notice`, `reencoding_notice`) | live | `tornado_sdk/models.py:459`, `tornado_sdk/client.py:635` |
| job-status | Statuts d'un job et statuts terminaux ; un statut inconnu devient `UNKNOWN` et son texte reste dans `raw_status` | live | `tornado_sdk/models.py:28` |
| wait | Attente d'un job ou d'un lot jusqu'à un statut terminal ; un statut inconnu lève `UnknownStatusError` | live | `tornado_sdk/client.py:733`, `:897` |
| bulk | Création de plusieurs jobs en une requête | live | `tornado_sdk/client.py:769`, `tornado_sdk/models.py:227` |
| batch | Lot : lecture, renommage, démarrage | live | `tornado_sdk/client.py:851`, `:863`, `:883`, `tornado_sdk/models.py:663` |
| metadata | Métadonnées d'une URL | live | `tornado_sdk/client.py:930`, `tornado_sdk/models.py:728` |
| usage | Consommation du compte | live | `tornado_sdk/client.py:949`, `tornado_sdk/models.py:768` |
| storage | Destination de stockage portée par le job ou par le compte | live | `tornado_sdk/models.py:1005`, `tornado_sdk/client.py:962` |
| errors | Erreurs HTTP, code, champ, raison et conflit 409 | live | `tornado_sdk/exceptions.py:57`, `:153` |
| retry | Politique par code et suivi des tentatives. Une création incertaine garde sa clé d’idempotence. L’erreur expose `maybe_created` | live | `tornado_sdk/client.py:83`, `:123`, `:168` |
| sync-api | Variantes synchrones des méthodes | live | `tornado_sdk/client.py:1096` |
| webhook | Type du corps `job_completed` seulement : ce SDK ne reçoit ni ne vérifie les webhooks | live | `tornado_sdk/models.py` (`JobCompletedWebhook`) |

## Règles

- Quand un concept demande plus qu'une ligne, créer `objects/<slug>.md` à partir du
  modèle de TornadoAPI (`internal-docs/map/_templates/object.md`) et lier la ligne.
- Ce fichier est la source ; `AGENTS.md` en est la copie générée par
  `python3 ../TornadoAPI/scripts/sync_map_entry.py --map-dir map`
  (depuis la racine du dépôt). Ne jamais éditer `AGENTS.md` à la main.
