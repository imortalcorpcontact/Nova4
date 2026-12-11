# Nova4 — Imortal Corp

Assistant IA francophone basé sur Qwen2.5-1.5B-Instruct.

## Trois clients, un moteur

- Windows : application PySide6 compilée en Nova4.exe.
- Web : interface React/Vite.
- Android : application Capacitor compilée en APK.
- API commune : FastAPI et adaptateur PEFT facultatif.

Cette branche crée le socle technique et les workflows de compilation. Elle ne constitue pas encore une mise en production : un serveur d'inférence doit être hébergé et configuré, puis les binaires doivent réussir leurs tests.

## Démarrage API

Depuis app/backend :

1. Installer Python 3.11 ou supérieur.
2. Installer les dépendances avec pip install -r requirements.txt.
3. Lancer uvicorn nova_api.main:app --reload --host 127.0.0.1 --port 8000.

Sans poids chargés, /health reste disponible et /api/chat renvoie une erreur 503 explicite. Le modèle est chargé au premier message.
Variables : NOVA_MODEL_ID, NOVA_ADAPTER_PATH, NOVA_DEVICE (auto/cpu/cuda), NOVA_MAX_NEW_TOKENS, NOVA_CORS_ORIGINS.

Le modèle de base est téléchargé depuis Hugging Face au premier chargement. L'adaptateur par défaut pointe vers checkpoints/scientific_correction_v2/checkpoint-20, candidat expérimental à comparer avec les autres adaptateurs avant production.

## Déploiement API avec Docker

Depuis la racine du dépôt :

```bash
docker build -f app/backend/Dockerfile -t nova4-api .
docker run --rm -p 8000:8000 -e NOVA_DEVICE=cpu nova4-api
```

Le conteneur télécharge le modèle de base au premier chargement. Pour utiliser un adaptateur LoRA, monter le dossier qui le contient dans le conteneur puis définir `NOVA_ADAPTER_PATH` vers ce chemin. Prévoir plusieurs Go de RAM et un volume persistant pour le cache Hugging Face (`HF_HOME`). Pour une API publique, définir `NOVA_CORS_ORIGINS` avec les domaines exacts du frontend et ajouter une authentification/protection contre les abus au niveau du proxy.

## Web

Depuis website/frontend : npm install puis npm run dev.
L'adresse API peut être configurée avec VITE_NOVA_API_URL ou dans les réglages de l'interface (icône engrenage en haut à droite). La valeur est enregistrée automatiquement sur l'appareil. L'application Android Capacitor utilise les mêmes réglages que l'interface web : ouvre Réglages API, colle l'adresse HTTPS du tunnel ou du serveur, puis attends l'indicateur « API connectée ». Les conversations restent dans le stockage local du navigateur/appareil. Utiliser Exporter pour créer une sauvegarde JSON et Importer pour la restaurer.

## Windows

Depuis app/desktop : pip install -r requirements.txt puis python main.py.
Le client se connecte à l'API configurée, par défaut http://127.0.0.1:8000. Colle l'adresse HTTPS dans le champ en haut de la fenêtre puis appuie sur Entrée : elle est mémorisée pour les prochains lancements. L'historique est conservé dans %APPDATA%\\Nova4\\conversations.json. Chaque conversation peut être exportée en Markdown ou JSON, importée depuis une sauvegarde JSON et supprimée après confirmation. GitHub Actions construit le EXE sur Windows.

## Android

Le workflow GitHub Actions génère le projet natif Capacitor et construit un APK debug téléchargeable dans les artefacts du workflow.

## Important

GitHub Pages peut héberger le frontend, mais ne fait pas tourner le modèle IA. Un serveur backend accessible en HTTPS est indispensable pour les clients web et mobile. Pour une mise en production, restreindre CORS aux domaines autorisés, ajouter authentification et limitation de débit, et ne jamais placer de secret dans le frontend. Un Quick Tunnel Cloudflare est temporaire : son URL change à chaque redémarrage et toute personne qui la connaît peut appeler cette API tant qu'aucune authentification n'est activée. Ne pas publier cette URL.

## Entraîner Nova depuis le site

L'onglet **Paramètres → Entraînement** permet d'envoyer un dataset JSONL au backend et de lancer un fine-tuning LoRA de Qwen2.5-1.5B-Instruct. Le fichier est limité à 20 Mo et doit contenir une ligne JSON par exemple, avec un tableau `messages` contenant au moins un message `user` et un message `assistant`.

L'entraînement nécessite un serveur équipé d'un GPU NVIDIA compatible CUDA. Un GPU AMD Radeon ne fournit pas CUDA pour ce workflow ; une session Google Colab avec GPU T4 ou un serveur NVIDIA peut être utilisé. GitHub Pages ne fait qu'afficher le panneau : le calcul se déroule sur le serveur configuré dans **Paramètres → Connexion**.

Avant de lancer l'API, configure un jeton administrateur long et aléatoire dans l'environnement du serveur :

```bash
export NOVA_TRAINING_TOKEN="remplace-par-un-secret-long-et-aleatoire"
export NOVA_TRAINING_OUTPUT="/chemin/persistant/checkpoints/web_training"
export NOVA_DEVICE="cuda"
```

Sous PowerShell :

```powershell
$env:NOVA_TRAINING_TOKEN = "remplace-par-un-secret-long-et-aleatoire"
$env:NOVA_TRAINING_OUTPUT = "checkpoints/web_training"
$env:NOVA_DEVICE = "cuda"
```

Installe aussi les dépendances actualisées avec `pip install -r app/backend/requirements.txt`, puis redémarre l'API. Le panneau affiche si le serveur a un GPU CUDA et si l'entraînement est activé. Le jeton est transmis dans l'en-tête Authorization et conservé uniquement dans la session du navigateur. Ne le mets jamais dans le code frontend ni dans Git.

Les adaptateurs entraînés sont sauvegardés dans `NOVA_TRAINING_OUTPUT` et le nouvel adaptateur est sélectionné automatiquement pour les prochaines réponses après la fin du fine-tuning. Pendant l'entraînement, les requêtes de chat sont temporairement suspendues. Prévois un volume persistant et sauvegarde les adaptateurs importants.

## Comptes, forfaits et priorité des requêtes

Le backend propose désormais :

- inscription et connexion par e-mail/mot de passe ;
- mots de passe hachés avec scrypt et sessions signées ;
- stockage SQLite persistant (monter un volume pour conserver les comptes) ;
- quotas quotidiens côté serveur : Découverte 30, Plus 300, Studio 1 000 requêtes (valeurs initiales à ajuster) ;
- file d'inférence unique pour le GPU : Studio est prioritaire sur Plus, puis Découverte. Les demandes déjà en cours ne sont pas interrompues ; la priorité s'applique aux requêtes en attente ;
- intégration Stripe Checkout facultative et webhook de confirmation d'abonnement.

### Configuration indispensable

Génère un secret aléatoire d'au moins 32 caractères et configure-le uniquement sur le serveur :

```bash
export NOVA_AUTH_SECRET="un-secret-aleatoire-long-et-unique"
export NOVA_ACCOUNTS_DB="/data/nova_accounts.sqlite3"
export NOVA_PUBLIC_URL="https://imortalcorpcontact.github.io/Nova4"
```

Pour activer les paiements, configure aussi `NOVA_STRIPE_SECRET_KEY`, `NOVA_STRIPE_WEBHOOK_SECRET`, `NOVA_STRIPE_PRICE_PLUS` et `NOVA_STRIPE_PRICE_STUDIO`. Crée un webhook Stripe pointant vers `/api/billing/webhook` et abonne-le à `checkout.session.completed` et `customer.subscription.deleted`. Les identifiants Stripe ne doivent jamais être placés dans le frontend ou dans GitHub.

Sans ces variables Stripe, les comptes et la file prioritaire fonctionnent, mais les paiements restent désactivés et les comptes restent en Découverte. Le forfait n'est élevé qu'après réception d'un événement Stripe signé. Les prix affichés sur le site sont des propositions et doivent être validés avant commercialisation.

La base SQLite doit être conservée sur un volume persistant. Pour plusieurs réplicas API, remplacer SQLite et la file en mémoire par une base et une file partagées (par exemple PostgreSQL + Redis) : la file actuelle est conçue pour un seul processus backend / un seul moteur GPU.

## Entraînement local sur le PC de l'utilisateur

Le panneau Paramètres → Entraînement contacte le compagnon local `app/backend/nova_local_training.py`, jamais le worker d'entraînement du serveur distant. Depuis la racine du dépôt, installe les dépendances puis lance sur le PC concerné :

```powershell
python -m pip install -r app/backend/requirements.txt
python -m uvicorn nova_local_training:app --app-dir app/backend --host 127.0.0.1 --port 8765
```

Le navigateur transmet les exemples uniquement à `http://127.0.0.1:8765`. Le compagnon exige un GPU NVIDIA CUDA compatible et écrit l'adaptateur sous `%USERPROFILE%\\.nova4\\adapters`. Sur un PC sans CUDA (notamment une configuration AMD Radeon intégrée), l'entraînement QLoRA échoue localement : aucune donnée n'est redirigée vers le serveur. Le consentement doit être donné dans Paramètres → Données puis confirmé une seconde fois au démarrage. Il peut être retiré à tout moment. L'adaptateur est personnel et n'altère pas le modèle partagé ; son activation dans le client d'inférence nécessite une intégration distincte.
