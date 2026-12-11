# Contribuer à Nova4

## Conventions de formatage

Le dépôt utilise les conventions suivantes :

- **Python** : formatage automatique avec Black, indentation de quatre espaces.
- **HTML, CSS, TypeScript et TSX** : formatage avec Prettier, indentation de deux espaces.
- **JSON, YAML et Markdown** : formatage avec Prettier.
- **Fins de ligne** : LF pour les fichiers texte, UTF-8 et espaces plutôt que tabulations.

## Lancer le formatage localement

Depuis la racine du dépôt :

```bash
npx --yes prettier@3.5.3 --write "**/*.{html,css,ts,tsx,json,yml,yaml,md}" --ignore-path .prettierignore
python -m pip install black==25.1.0
python -m black app model
git diff --check
```

Les répertoires `data/` et `checkpoints/` ainsi que les poids, tokenizers et autres artefacts d'entraînement sont exclus du formatage.
