# simbrm

Un simulateur sur PC de la découpeuse laser CO₂ BRM Pro 1300, pour apprendre à utiliser la
vraie machine. Il reçoit les travaux de LightBurn comme le vrai contrôleur.

English version: [README.md](README.md).

## Ce qu'il fait

- Il imite un contrôleur Ruida en UDP sur `127.0.0.1` (ports 50200 et 50207). LightBurn le
  détecte comme un RDC6445G ; Envoyer, Démarrer et Cadrer marchent. Les codes de pause, de
  reprise et d'arrêt sont traités, mais pas encore confirmés sur une capture.
- Il lit les fichiers `.rd` enregistrés par LightBurn (ouverture ou glisser-déposer).
- Il montre le panneau de commande RD320-N de la machine : écran et touches, avec les textes
  anglais du vrai panneau.
- Il anime le plateau : tête à la vitesse réelle, traits, cadre, plaque posée.
- Il estime le résultat sur la plaque avec un modèle de matériau simple (traversé, pas
  traversé, brûlé, gravé) et contrôle les réglages et la procédure avant et pendant le
  travail.
- Il propose des missions notées, un examen, une formation guidée, des outils de calibration
  (grille de test matériau, peigne de kerf, rampe de focale) et un journal des séances.
- Interface en français ou en anglais (menu « Langue / Language »).

## Prérequis

- Windows et Python 3.12 (de python.org, avec le lanceur `py`). Les autres systèmes ne sont
  pas testés.
- LightBurn est facultatif : on peut ouvrir des fichiers `.rd` sans lui.

## Installer et lancer

Dans PowerShell, à la racine du dépôt :

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install .
.venv\Scripts\simbrm
```

`simbrm` est aussi dans le `PATH` une fois l'environnement activé
(`.venv\Scripts\Activate.ps1`).

Ou bien le script de lancement, qui crée `.venv` et installe les paquets la première fois :

```powershell
powershell -ExecutionPolicy Bypass -File tools/run_simulator.ps1
```

Ajouter `-DryRun` pour vérifier l'environnement sans ouvrir la fenêtre. `-ExecutionPolicy
Bypass` ne vaut que pour ce lancement.

Le journal, les réglages et le journal technique sont écrits dans `%LOCALAPPDATA%\simbrm`.

## Relier LightBurn

1. Dans le simulateur, cocher « Liaison › Recevoir de LightBurn (127.0.0.1) ».
2. Dans LightBurn, créer un appareil : Ruida, connexion Ethernet/UDP, adresse `127.0.0.1`.
3. Faire la prise de référence de la machine virtuelle (touche Reset, puis Enter), puis
   Envoyer ou Démarrer dans LightBurn.

Un seul programme peut écouter sur le port 50200. S'il est déjà pris, fermer l'autre
programme (souvent un second simulateur), puis cocher de nouveau le menu.

## Développement

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install ".[dev]"
.venv\Scripts\python -m ruff check src tests
$env:QT_QPA_PLATFORM = "offscreen"; .venv\Scripts\python -m pytest -q
```

Le script de vérification fait les deux étapes (style, puis tests sans écran) :

```powershell
powershell -ExecutionPolicy Bypass -File tools/check.ps1
```

Organisation du code et chemin des données : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
(en anglais). Notes sur le protocole Ruida : [docs/RUIDA_PROTOCOL.md](docs/RUIDA_PROTOCOL.md)
(en anglais). Contribuer : [CONTRIBUTING.md](CONTRIBUTING.md).

## Limites connues

- Beaucoup de valeurs de la machine sont supposées (marquées « assumed » dans le code et les
  fichiers de données) et restent à confirmer sur la vraie machine : accélérations, clé
  d'embrouillage de la vraie BRM, certains gestes du panneau, seuils des matériaux.
- Le modèle de matériau est simple et ne vaut pas mieux que les mesures qui le fondent.
- Les missions 7 et 8 demandent deux fichiers de projets réels de BRM qui ne sont pas fournis ;
  sans eux, ces missions sont retirées.
- Le simulateur ne remplace pas la formation pratique sur la vraie machine.
- Ce qui n'a pas marché, et quoi faire à la place : [docs/PITFALLS.fr.md](docs/PITFALLS.fr.md).
- Guide d'utilisation pas à pas, avec captures : [docs/GUIDE.md](docs/GUIDE.md) (anglais : [docs/en/GUIDE.md](docs/en/GUIDE.md)).

## Licence

Apache License 2.0 : voir [LICENSE](LICENSE). Éléments tiers (MeerK40t, MIT ; valeurs de la
bibliothèque de matériaux de BRM, CC BY-NC 4.0) et marques : voir [NOTICE](NOTICE).
